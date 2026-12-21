"""
Safe ZIP archive validation, extraction, and version diff service.
Protects against Zip-slip path traversal, excessive entries, and oversized extraction.
"""

import hashlib
import io
import json
import posixpath
import zipfile
from typing import Dict, List, Tuple

from fastapi import HTTPException

from config import MAX_EXTRACTED_SIZE_BYTES, MAX_ZIP_ENTRIES, MAX_ZIP_RATIO


def normalize_zip_path(raw_name: str) -> str:
    """Normalize a ZIP entry path and reject unsafe traversal or absolute paths."""
    cleaned = raw_name.replace("\\", "/").strip()
    if not cleaned or cleaned.startswith("/") or ":" in cleaned.split("/")[0]:
        raise HTTPException(status_code=400, detail=f"Unsafe absolute path in ZIP: {raw_name}")

    normalized = posixpath.normpath(cleaned)
    if normalized == "." or normalized.startswith("../") or "/../" in normalized or normalized == "..":
        raise HTTPException(status_code=400, detail=f"Unsafe path traversal in ZIP: {raw_name}")

    return normalized


def validate_and_read_zip(zip_bytes: bytes) -> List[Tuple[str, bytes, str]]:
    """
    Validate a ZIP archive for safety limits and return a list of
    (normalized_relative_path, file_bytes, sha256_hex) tuples.
    """
    try:
        zf = zipfile.ZipFile(io.BytesIO(zip_bytes))
    except zipfile.BadZipFile:
        raise HTTPException(status_code=400, detail="Invalid or corrupted ZIP archive")

    extracted_entries: List[Tuple[str, bytes, str]] = []
    total_uncompressed = 0

    with zf:
        infos = zf.infolist()
        if len(infos) > MAX_ZIP_ENTRIES:
            raise HTTPException(
                status_code=400,
                detail=f"ZIP contains too many entries (max {MAX_ZIP_ENTRIES})",
            )

        for info in infos:
            # Skip directory entries
            if info.is_dir():
                continue

            # Reject symlinks (Unix mode 0120000)
            unix_mode = (info.external_attr >> 16) & 0o170000
            if unix_mode == 0o120000:
                raise HTTPException(status_code=400, detail=f"Symlinks are not allowed in ZIP: {info.filename}")

            rel_path = normalize_zip_path(info.filename)
            total_uncompressed += info.file_size
            if total_uncompressed > MAX_EXTRACTED_SIZE_BYTES:
                raise HTTPException(status_code=400, detail="ZIP extracted size exceeds safety limit")

            if info.compress_size > 0 and (info.file_size / info.compress_size) > MAX_ZIP_RATIO:
                raise HTTPException(status_code=400, detail=f"Suspicious compression ratio for: {rel_path}")

            file_bytes = zf.read(info.filename)
            file_hash = hashlib.sha256(file_bytes).hexdigest()
            extracted_entries.append((rel_path, file_bytes, file_hash))

    return extracted_entries


def build_zip_manifest(
    current_entries: List[Tuple[str, bytes, str]],
    previous_hashes: Dict[str, str],
) -> Tuple[List[dict], bytes]:
    """
    Compare extracted entries against the previous archive version's path->sha256 map.
    Returns (entry_statuses, manifest_json_bytes) tracking added, changed, unchanged, removed.
    """
    current_map: Dict[str, str] = {}
    results: List[dict] = []

    for rel_path, file_bytes, file_hash in current_entries:
        current_map[rel_path] = file_hash
        if rel_path not in previous_hashes:
            status = "added"
        elif previous_hashes[rel_path] != file_hash:
            status = "changed"
        else:
            status = "unchanged"

        results.append(
            {
                "relative_path": rel_path,
                "size_bytes": len(file_bytes),
                "sha256": file_hash,
                "change_status": status,
            }
        )

    removed = [path for path in previous_hashes if path not in current_map]
    manifest = {
        "entries": results,
        "removed": removed,
    }
    manifest_bytes = json.dumps(manifest, indent=2).encode("utf-8")
    return results, manifest_bytes
