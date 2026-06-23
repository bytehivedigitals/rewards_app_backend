"""File storage utility — handles local uploads and S3 integration.

In development, files are stored locally in the UPLOAD_DIR.
In production, replace with AWS S3 or similar cloud storage.
"""

import os
import uuid
import shutil
from pathlib import Path
from typing import Optional
from fastapi import UploadFile

from app.config import settings

ALLOWED_MIME_TYPES = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "application/pdf": ".pdf",
}

MAX_FILE_SIZE = settings.MAX_UPLOAD_SIZE  # 10MB


def validate_file(file: UploadFile) -> None:
    """Validate file type and size."""
    if file.content_type not in ALLOWED_MIME_TYPES:
        raise ValueError(
            f"Invalid file type: {file.content_type}. "
            f"Allowed: {', '.join(ALLOWED_MIME_TYPES.keys())}"
        )

    # Check file size by reading first chunk
    chunk = file.file.read(MAX_FILE_SIZE + 1)
    if len(chunk) > MAX_FILE_SIZE:
        raise ValueError(f"File too large. Max size: {MAX_FILE_SIZE // (1024*1024)}MB")
    file.file.seek(0)


def get_extension(content_type: str) -> str:
    """Get file extension from MIME type."""
    return ALLOWED_MIME_TYPES.get(content_type, ".bin")


async def save_upload(file: UploadFile, subdirectory: str = "uploads") -> str:
    """Save an uploaded file and return the URL path.

    Returns a relative URL path that can be served or stored.
    In production, this would upload to S3 and return a signed URL.
    """
    validate_file(file)

    ext = get_extension(file.content_type)
    filename = f"{uuid.uuid4().hex}{ext}"

    upload_path = Path(settings.UPLOAD_DIR) / subdirectory
    upload_path.mkdir(parents=True, exist_ok=True)

    file_path = upload_path / filename
    content = await file.read()
    file_path.write_bytes(content)

    return f"/{subdirectory}/{filename}"


async def delete_file(file_url: str) -> bool:
    """Delete a file by its URL path."""
    file_path = Path(settings.UPLOAD_DIR) / file_url.lstrip("/")
    if file_path.exists():
        file_path.unlink()
        return True
    return False


def get_signed_url(file_url: str, expiry_seconds: int = 900) -> str:
    """Get a signed URL for a file (placeholder — implement with S3 in production).

    For local development, returns the direct path.
    """
    return file_url
