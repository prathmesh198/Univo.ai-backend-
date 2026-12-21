"""
File upload, immutable version history, and safe ZIP archive routes for UNIVO.AI.
Stores objects in Docker MinIO (or local fallback) and emits Socket.IO progress/events.
"""

import hashlib
import os
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from sqlalchemy.orm import Session

from auth_utils import get_current_user
from config import MAX_FILE_SIZE_BYTES
from DB.database import get_db
from DB.models import FileVersion, ProjectFile, ProjectFolder, User, ZipArchive, ZipContent
from services.permissions import (
    check_folder_permission,
    get_user_name,
    log_activity,
    require_project_access,
    require_team_leader,
)
from services.storage import storage_service
from services.zip_service import build_zip_manifest, validate_and_read_zip
from socket_manager import emit_project_event, emit_upload_progress

router = APIRouter()


def detect_file_type(filename: str) -> str:
    """Classify a file into a human-friendly category based on its extension."""
    ext = os.path.splitext(filename)[1].lower()
    if ext in {".pdf"}:
        return "PDF"
    if ext in {".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp"}:
        return "Image"
    if ext in {".doc", ".docx", ".txt", ".md"}:
        return "Document"
    if ext in {".xls", ".xlsx", ".csv"}:
        return "Spreadsheet"
    if ext in {".py", ".ts", ".tsx", ".js", ".jsx", ".html", ".css", ".json", ".sql"}:
        return "Code"
    if ext in {".zip"}:
        return "Archive"
    return "Other"


def upsert_versioned_file(
    db: Session,
    project_id: int,
    folder_id: int,
    filename: str,
    file_bytes: bytes,
    user_id: int,
) -> tuple:
    """
    Create or add a new immutable FileVersion for a file inside a folder.
    Returns (ProjectFile, FileVersion, storage_mode).
    """
    sha256_hex = hashlib.sha256(file_bytes).hexdigest()
    existing_file = (
        db.query(ProjectFile)
        .filter(
            ProjectFile.project_id == project_id,
            ProjectFile.folder_id == folder_id,
            ProjectFile.filename == filename,
            ProjectFile.is_deleted == False,
        )
        .first()
    )

    if existing_file:
        next_version = existing_file.current_version + 1
        existing_file.current_version = next_version
        project_file = existing_file
    else:
        next_version = 1
        project_file = ProjectFile(
            project_id=project_id,
            folder_id=folder_id,
            filename=filename,
            file_type=detect_file_type(filename),
            current_version=1,
            created_by=user_id,
        )
        db.add(project_file)
        db.commit()
        db.refresh(project_file)

    # Create version row first to get its unique ID for the storage key layout
    version_row = FileVersion(
        file_id=project_file.id,
        version_number=next_version,
        storage_key="pending",
        size_bytes=len(file_bytes),
        sha256=sha256_hex,
        uploaded_by=user_id,
    )
    db.add(version_row)
    db.commit()
    db.refresh(version_row)

    object_key = f"projects/{project_id}/files/{project_file.id}/versions/{version_row.id}/{filename}"
    mode = storage_service.save_bytes(object_key, file_bytes)
    version_row.storage_key = object_key
    db.commit()
    db.refresh(version_row)

    return project_file, version_row, mode


@router.get("/api/storage/status")
def get_storage_status(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Return active Docker MinIO / local storage status and total bytes stored."""
    mode, target = storage_service.get_status()
    versions = db.query(FileVersion).all()
    total_bytes = sum(v.size_bytes or 0 for v in versions)
    return {
        "mode": mode,
        "target": target,
        "total_bytes": total_bytes,
        "total_files": db.query(ProjectFile).filter(ProjectFile.is_deleted == False).count(),
        "max_file_size_mb": MAX_FILE_SIZE_BYTES // (1024 * 1024),
    }


@router.get("/api/folders/{folder_id}/files")
def list_folder_files(
    folder_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """List non-deleted files inside a folder after verifying 'view' permission."""
    folder = check_folder_permission(db, folder_id, current_user.id, "view")
    files = (
        db.query(ProjectFile)
        .filter(ProjectFile.folder_id == folder.id, ProjectFile.is_deleted == False)
        .order_by(ProjectFile.updated_at.desc())
        .all()
    )

    output = []
    for f in files:
        latest = (
            db.query(FileVersion)
            .filter(FileVersion.file_id == f.id, FileVersion.version_number == f.current_version)
            .first()
        )
        output.append(
            {
                "id": f.id,
                "project_id": f.project_id,
                "folder_id": f.folder_id,
                "filename": f.filename,
                "file_type": f.file_type,
                "current_version": f.current_version,
                "size_bytes": latest.size_bytes if latest else 0,
                "sha256": latest.sha256 if latest else "",
                "uploaded_by": get_user_name(db, latest.uploaded_by) if latest else "",
                "updated_at": f.updated_at.isoformat() if f.updated_at else "",
            }
        )
    return output


@router.post("/api/uploads/upload")
async def upload_file(
    folder_id: int = Form(...),
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Upload a file into a project folder (up to 100 MB), store as a new immutable version,
    and emit Socket.IO progress + file_uploaded notifications.
    """
    folder = check_folder_permission(db, folder_id, current_user.id, "upload")
    clean_name = os.path.basename(file.filename or "untitled").strip()
    if not clean_name:
        raise HTTPException(status_code=400, detail="Invalid filename")

    await emit_upload_progress(folder.project_id, clean_name, 25, current_user.name)

    file_bytes = await file.read()
    if len(file_bytes) > MAX_FILE_SIZE_BYTES:
        raise HTTPException(status_code=413, detail="File exceeds 100 MB upload limit")

    await emit_upload_progress(folder.project_id, clean_name, 75, current_user.name)

    project_file, version_row, storage_mode = upsert_versioned_file(
        db=db,
        project_id=folder.project_id,
        folder_id=folder.id,
        filename=clean_name,
        file_bytes=file_bytes,
        user_id=current_user.id,
    )

    log_activity(
        db,
        current_user.id,
        "Uploaded file",
        f"{clean_name} (v{version_row.version_number}) in '{folder.name}' [{storage_mode}]",
        folder.project_id,
    )

    await emit_upload_progress(folder.project_id, clean_name, 100, current_user.name)
    await emit_project_event(
        folder.project_id,
        "file_uploaded",
        {
            "file_id": project_file.id,
            "folder_id": folder.id,
            "filename": clean_name,
            "version": version_row.version_number,
            "uploaded_by": current_user.name,
            "storage_mode": storage_mode,
        },
    )

    return {
        "message": "File uploaded successfully",
        "file_id": project_file.id,
        "filename": project_file.filename,
        "version_number": version_row.version_number,
        "size_bytes": version_row.size_bytes,
        "sha256": version_row.sha256,
        "storage_mode": storage_mode,
    }


@router.get("/api/files/{file_id}/versions")
def get_file_versions(
    file_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Return full version history for a file after verifying folder 'view' permission."""
    project_file = db.query(ProjectFile).filter(ProjectFile.id == file_id).first()
    if not project_file:
        raise HTTPException(status_code=404, detail="File not found")

    check_folder_permission(db, project_file.folder_id, current_user.id, "view")
    versions = (
        db.query(FileVersion)
        .filter(FileVersion.file_id == file_id)
        .order_by(FileVersion.version_number.desc())
        .all()
    )

    return [
        {
            "id": v.id,
            "version_number": v.version_number,
            "size_bytes": v.size_bytes,
            "sha256": v.sha256,
            "uploaded_by": get_user_name(db, v.uploaded_by),
            "created_at": v.created_at.isoformat(),
            "is_current": v.version_number == project_file.current_version,
        }
        for v in versions
    ]


@router.get("/api/files/{file_id}/download")
def download_file(
    file_id: int,
    version: Optional[int] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Download the active or requested historical version of a file."""
    project_file = db.query(ProjectFile).filter(ProjectFile.id == file_id, ProjectFile.is_deleted == False).first()
    if not project_file:
        raise HTTPException(status_code=404, detail="File not found")

    check_folder_permission(db, project_file.folder_id, current_user.id, "view")
    target_version = version or project_file.current_version

    version_row = (
        db.query(FileVersion)
        .filter(FileVersion.file_id == file_id, FileVersion.version_number == target_version)
        .first()
    )
    if not version_row:
        raise HTTPException(status_code=404, detail="Requested file version not found")

    content = storage_service.read_bytes(version_row.storage_key)
    headers = {"Content-Disposition": f'attachment; filename="{project_file.filename}"'}
    return Response(content=content, media_type="application/octet-stream", headers=headers)


@router.post("/api/files/{file_id}/restore/{version_number}")
def restore_file_version(
    file_id: int,
    version_number: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Restore an earlier file version by creating a new latest version from its stored bytes."""
    project_file = db.query(ProjectFile).filter(ProjectFile.id == file_id, ProjectFile.is_deleted == False).first()
    if not project_file:
        raise HTTPException(status_code=404, detail="File not found")

    check_folder_permission(db, project_file.folder_id, current_user.id, "edit")
    old_version = (
        db.query(FileVersion)
        .filter(FileVersion.file_id == file_id, FileVersion.version_number == version_number)
        .first()
    )
    if not old_version:
        raise HTTPException(status_code=404, detail="Version not found")

    data = storage_service.read_bytes(old_version.storage_key)
    _, new_ver, _ = upsert_versioned_file(
        db=db,
        project_id=project_file.project_id,
        folder_id=project_file.folder_id,
        filename=project_file.filename,
        file_bytes=data,
        user_id=current_user.id,
    )
    log_activity(
        db,
        current_user.id,
        "Restored file version",
        f"Restored {project_file.filename} from v{version_number} -> v{new_ver.version_number}",
        project_file.project_id,
    )
    return {"message": f"Restored to v{new_ver.version_number}", "current_version": new_ver.version_number}


@router.delete("/api/files/{file_id}")
def delete_file(
    file_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Soft-delete a file while keeping historical versions intact (requires 'delete' permission)."""
    project_file = db.query(ProjectFile).filter(ProjectFile.id == file_id, ProjectFile.is_deleted == False).first()
    if not project_file:
        raise HTTPException(status_code=404, detail="File not found")

    check_folder_permission(db, project_file.folder_id, current_user.id, "delete")
    project_file.is_deleted = True
    db.commit()
    log_activity(db, current_user.id, "Deleted file", project_file.filename, project_file.project_id)
    return {"message": "File moved to trash"}


@router.post("/api/archives/upload")
async def upload_zip_archive(
    folder_id: int = Form(...),
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Upload a ZIP archive, validate Zip-slip & safety limits, store the original ZIP
    and diff manifest as a versioned archive, and extract entries into the assigned folder.
    """
    folder = check_folder_permission(db, folder_id, current_user.id, "upload")
    archive_name = os.path.basename(file.filename or "archive.zip").strip()
    if not archive_name.lower().endswith(".zip"):
        raise HTTPException(status_code=400, detail="Only .zip archives are supported here")

    zip_bytes = await file.read()
    if len(zip_bytes) > MAX_FILE_SIZE_BYTES:
        raise HTTPException(status_code=413, detail="ZIP archive exceeds 100 MB limit")

    # Validate Zip-slip, entry limits, extracted size, and compression ratio
    entries = validate_and_read_zip(zip_bytes)

    # Find previous version of this archive name in the same folder for diff comparison
    prev_archive = (
        db.query(ZipArchive)
        .filter(
            ZipArchive.project_id == folder.project_id,
            ZipArchive.folder_id == folder.id,
            ZipArchive.archive_name == archive_name,
        )
        .order_by(ZipArchive.version_number.desc())
        .first()
    )
    next_version = (prev_archive.version_number + 1) if prev_archive else 1
    previous_hashes = {c.relative_path: c.sha256 for c in prev_archive.contents} if prev_archive else {}

    entry_statuses, manifest_bytes = build_zip_manifest(entries, previous_hashes)
    zip_sha256 = hashlib.sha256(zip_bytes).hexdigest()

    archive_row = ZipArchive(
        project_id=folder.project_id,
        folder_id=folder.id,
        archive_name=archive_name,
        version_number=next_version,
        storage_key="pending",
        manifest_key="pending",
        size_bytes=len(zip_bytes),
        sha256=zip_sha256,
        entry_count=len(entries),
        uploaded_by=current_user.id,
    )
    db.add(archive_row)
    db.commit()
    db.refresh(archive_row)

    base_prefix = f"projects/{folder.project_id}/archives/{archive_row.id}/versions/{next_version}"
    archive_key = f"{base_prefix}/archive.zip"
    manifest_key = f"{base_prefix}/manifest.json"
    storage_service.save_bytes(archive_key, zip_bytes, "application/zip")
    storage_service.save_bytes(manifest_key, manifest_bytes, "application/json")
    archive_row.storage_key = archive_key
    archive_row.manifest_key = manifest_key

    # Save each extracted entry and add/update versioned ProjectFile inside the folder
    for (rel_path, entry_bytes, entry_hash), status_info in zip(entries, entry_statuses):
        extracted_key = f"{base_prefix}/extracted/{rel_path}"
        storage_service.save_bytes(extracted_key, entry_bytes)
        db.add(
            ZipContent(
                archive_id=archive_row.id,
                relative_path=rel_path,
                size_bytes=len(entry_bytes),
                sha256=entry_hash,
                change_status=status_info["change_status"],
                storage_key=extracted_key,
            )
        )
        # Flatten nested relative path safely with '__' or basename in folder so it is accessible in workspace
        display_name = rel_path.replace("/", "__")
        upsert_versioned_file(
            db=db,
            project_id=folder.project_id,
            folder_id=folder.id,
            filename=display_name,
            file_bytes=entry_bytes,
            user_id=current_user.id,
        )

    db.commit()
    log_activity(
        db,
        current_user.id,
        "Uploaded ZIP archive",
        f"{archive_name} v{next_version} ({len(entries)} files extracted to '{folder.name}')",
        folder.project_id,
    )

    await emit_project_event(
        folder.project_id,
        "zip_processed",
        {
            "archive_id": archive_row.id,
            "archive_name": archive_name,
            "version_number": next_version,
            "entry_count": len(entries),
            "uploaded_by": current_user.name,
        },
    )

    return {
        "message": "ZIP archive validated, stored, and extracted",
        "archive_id": archive_row.id,
        "version_number": next_version,
        "entry_count": len(entries),
        "entries": entry_statuses,
    }


@router.get("/api/projects/{project_id}/archives")
def list_project_archives(
    project_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """List all uploaded ZIP archive versions for a project."""
    require_project_access(db, project_id, current_user.id)
    archives = (
        db.query(ZipArchive)
        .filter(ZipArchive.project_id == project_id)
        .order_by(ZipArchive.created_at.desc())
        .all()
    )
    return [
        {
            "id": a.id,
            "folder_id": a.folder_id,
            "archive_name": a.archive_name,
            "version_number": a.version_number,
            "size_bytes": a.size_bytes,
            "sha256": a.sha256,
            "entry_count": a.entry_count,
            "uploaded_by": get_user_name(db, a.uploaded_by),
            "created_at": a.created_at.isoformat(),
        }
        for a in archives
    ]


@router.get("/api/archives/{archive_id}/versions")
def get_archive_contents(
    archive_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Return extracted entries and change diff statuses for a ZIP archive version."""
    archive = db.query(ZipArchive).filter(ZipArchive.id == archive_id).first()
    if not archive:
        raise HTTPException(status_code=404, detail="Archive not found")
    require_project_access(db, archive.project_id, current_user.id)

    return {
        "id": archive.id,
        "archive_name": archive.archive_name,
        "version_number": archive.version_number,
        "contents": [
            {
                "id": c.id,
                "relative_path": c.relative_path,
                "size_bytes": c.size_bytes,
                "sha256": c.sha256,
                "change_status": c.change_status,
            }
            for c in archive.contents
        ],
    }


@router.post("/api/archives/{archive_id}/restore")
def restore_zip_archive(
    archive_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Allow the Team Leader to restore all extracted files from a selected ZIP archive version."""
    archive = db.query(ZipArchive).filter(ZipArchive.id == archive_id).first()
    if not archive:
        raise HTTPException(status_code=404, detail="Archive not found")

    require_team_leader(db, archive.project_id, current_user.id)
    restored_count = 0
    for item in archive.contents:
        data = storage_service.read_bytes(item.storage_key)
        display_name = item.relative_path.replace("/", "__")
        upsert_versioned_file(
            db=db,
            project_id=archive.project_id,
            folder_id=archive.folder_id,
            filename=display_name,
            file_bytes=data,
            user_id=current_user.id,
        )
        restored_count += 1

    log_activity(
        db,
        current_user.id,
        "Restored ZIP archive",
        f"Restored {restored_count} files from {archive.archive_name} v{archive.version_number}",
        archive.project_id,
    )
    return {"message": f"Restored {restored_count} files from {archive.archive_name} v{archive.version_number}"}
