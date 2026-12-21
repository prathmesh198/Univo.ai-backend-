"""
Dockerized Object Storage service for file uploads.
Uses MinIO (S3-compatible Docker container) when STORAGE_ENDPOINT is configured
and reachable, and cleanly falls back to local disk storage for local dev without Docker.
"""

import io
import os
from typing import Tuple

from minio import Minio

from config import (
    LOCAL_UPLOAD_DIR,
    STORAGE_ACCESS_KEY,
    STORAGE_BUCKET,
    STORAGE_ENDPOINT,
    STORAGE_SECRET_KEY,
    STORAGE_SECURE,
)


class StorageService:
    """Simple storage abstraction supporting Docker MinIO and local disk fallback."""

    def __init__(self):
        """Initialize MinIO client if configured, otherwise prepare local upload folder."""
        self.mode = "local"
        self.client = None
        os.makedirs(LOCAL_UPLOAD_DIR, exist_ok=True)
        self._connect_minio()

    def _connect_minio(self) -> bool:
        """Attempt to connect to MinIO and ensure the target upload bucket exists."""
        if not STORAGE_ENDPOINT:
            return False

        endpoint_host = STORAGE_ENDPOINT.replace("http://", "").replace("https://", "").rstrip("/")
        try:
            client = Minio(
                endpoint_host,
                access_key=STORAGE_ACCESS_KEY,
                secret_key=STORAGE_SECRET_KEY,
                secure=STORAGE_SECURE,
            )
            if not client.bucket_exists(STORAGE_BUCKET):
                client.make_bucket(STORAGE_BUCKET)
            self.client = client
            self.mode = "docker-minio"
            return True
        except Exception:
            self.client = None
            self.mode = "local"
            return False

    def save_bytes(self, object_key: str, data: bytes, content_type: str = "application/octet-stream") -> str:
        """Save raw bytes to MinIO (in Docker) or local uploads folder and return storage mode."""
        if self.client is None and STORAGE_ENDPOINT:
            self._connect_minio()

        if self.client is not None:
            try:
                self.client.put_object(
                    STORAGE_BUCKET,
                    object_key,
                    io.BytesIO(data),
                    length=len(data),
                    content_type=content_type,
                )
                return "docker-minio"
            except Exception:
                pass

        # Local disk fallback using the exact same object key structure
        local_path = self._local_path(object_key)
        os.makedirs(os.path.dirname(local_path), exist_ok=True)
        with open(local_path, "wb") as f:
            f.write(data)
        return "local"

    def read_bytes(self, object_key: str) -> bytes:
        """Read file bytes from MinIO or local uploads folder by object key."""
        if self.client is None and STORAGE_ENDPOINT:
            self._connect_minio()

        if self.client is not None:
            try:
                response = self.client.get_object(STORAGE_BUCKET, object_key)
                try:
                    return response.read()
                finally:
                    response.close()
                    response.release_conn()
            except Exception:
                pass

        local_path = self._local_path(object_key)
        if not os.path.exists(local_path):
            raise FileNotFoundError(f"Stored object not found: {object_key}")
        with open(local_path, "rb") as f:
            return f.read()

    def get_status(self) -> Tuple[str, str]:
        """Return active storage mode and bucket/directory target."""
        if self.client is None and STORAGE_ENDPOINT:
            self._connect_minio()
        target = STORAGE_BUCKET if self.mode == "docker-minio" else LOCAL_UPLOAD_DIR
        return self.mode, target

    def _local_path(self, object_key: str) -> str:
        """Convert an S3 object key safely into a normalized local filesystem path."""
        safe_key = object_key.lstrip("/").replace("..", "")
        return os.path.join(LOCAL_UPLOAD_DIR, *safe_key.split("/"))


# Shared storage instance used across upload and download endpoints
storage_service = StorageService()
