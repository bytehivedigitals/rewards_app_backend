"""File storage utility — handles local uploads and Cloudinary integration.

In development, files are stored locally in the UPLOAD_DIR.
In production (Vercel serverless), files are uploaded to Cloudinary.
Cloudinary is used when CLOUDINARY_CLOUD_NAME is configured in .env.
"""

import os
import uuid
import io
from pathlib import Path
from typing import Optional
from fastapi import UploadFile

from app.config import settings

ALLOWED_MIME_TYPES = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "application/pdf": ".pdf",
}

MAX_FILE_SIZE = settings.MAX_UPLOAD_SIZE  # 10MB


def _is_cloudinary_configured() -> bool:
    """Check if Cloudinary credentials are present."""
    return bool(settings.CLOUDINARY_CLOUD_NAME
                and settings.CLOUDINARY_API_KEY
                and settings.CLOUDINARY_API_SECRET)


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


def _init_cloudinary() -> None:
    """Configure the Cloudinary SDK with settings from .env."""
    import cloudinary
    cloudinary.config(
        cloud_name=settings.CLOUDINARY_CLOUD_NAME,
        api_key=settings.CLOUDINARY_API_KEY,
        api_secret=settings.CLOUDINARY_API_SECRET,
        secure=True,
    )


async def _upload_to_cloudinary(file: UploadFile, subdirectory: str) -> str:
    """Upload a file to Cloudinary and return the full URL."""
    import cloudinary.uploader

    # Determine the public ID (filename without extension) including folder
    ext = get_extension(file.content_type)
    public_id = f"{subdirectory}/{uuid.uuid4().hex}"

    # Read file content and upload synchronously (cloudinary isn't async-native)
    content = await file.read()
    result = cloudinary.uploader.upload(
        content,
        public_id=public_id,
        resource_type="image",
        overwrite=True,
    )
    return result["secure_url"]


def _readable_env_status() -> str:
    """Return readable status of Cloudinary env vars for debugging."""
    parts = []
    if settings.CLOUDINARY_CLOUD_NAME:
        parts.append(f"cloud_name={settings.CLOUDINARY_CLOUD_NAME}")
    else:
        parts.append("cloud_name=MISSING")
    if settings.CLOUDINARY_API_KEY:
        parts.append(f"api_key={settings.CLOUDINARY_API_KEY[:4]}...")
    else:
        parts.append("api_key=MISSING")
    if settings.CLOUDINARY_API_SECRET:
        parts.append("api_secret=SET")
    else:
        parts.append("api_secret=MISSING")
    return ", ".join(parts)


async def save_upload(file: UploadFile, subdirectory: str = "uploads") -> str:
    """Save an uploaded file and return the URL.

    If Cloudinary is configured, uploads to Cloudinary and returns the
    full HTTPS URL. Otherwise, tries local disk (for local dev).
    If local disk is read-only (Vercel), raises a clear error.
    """
    validate_file(file)

    if _is_cloudinary_configured():
        _init_cloudinary()
        return await _upload_to_cloudinary(file, subdirectory)

    # Fall back to local storage for local development
    try:
        ext = get_extension(file.content_type)
        filename = f"{uuid.uuid4().hex}{ext}"

        upload_path = Path(settings.UPLOAD_DIR) / subdirectory
        upload_path.mkdir(parents=True, exist_ok=True)

        file_path = upload_path / filename
        content = await file.read()
        file_path.write_bytes(content)

        return f"/{subdirectory}/{filename}"
    except OSError as e:
        raise RuntimeError(
            f"Cannot save file locally ({e}). "
            f"Cloudinary is not configured. "
            f"Status: {_readable_env_status()}. "
            "Set CLOUDINARY_CLOUD_NAME, CLOUDINARY_API_KEY, and "
            "CLOUDINARY_API_SECRET in your environment variables "
            "(Vercel dashboard → Project Settings → Environment Variables) "
            "and redeploy."
        ) from e


async def delete_file(file_url: str) -> bool:
    """Delete a file by its URL.

    Supports both Cloudinary URLs and local paths.
    """
    # Cloudinary URL
    if file_url.startswith("http") and "cloudinary.com" in file_url:
        if _is_cloudinary_configured():
            _init_cloudinary()
            import cloudinary.api
            # Extract public_id from URL: .../image/upload/v123/{public_id}.jpg
            try:
                parts = file_url.split("/upload/")
                if len(parts) == 2:
                    public_id = parts[1].split("/", 1)[1] if "/" in parts[1] else parts[1]
                    public_id = public_id.rsplit(".", 1)[0]  # remove extension
                    cloudinary.api.delete_resources([public_id])
                    return True
            except Exception:
                pass
        return False

    # Local file
    file_path = Path(settings.UPLOAD_DIR) / file_url.lstrip("/")
    if file_path.exists():
        file_path.unlink()
        return True
    return False


def get_signed_url(file_url: str, expiry_seconds: int = 900) -> str:
    """Get a signed URL for a file.

    For Cloudinary URLs, returns the URL as-is (Cloudinary handles access).
    For local development, returns the direct path.
    """
    return file_url
