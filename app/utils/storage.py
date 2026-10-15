"""File storage utility — handles local uploads and Cloudinary integration.

In development, files are stored locally in the UPLOAD_DIR.
In production (Vercel serverless), files are uploaded to Cloudinary.
Cloudinary is used when CLOUDINARY_CLOUD_NAME is configured in .env.
"""

import uuid
import io
from pathlib import Path
from fastapi import UploadFile

from app.config import settings

ALLOWED_MIME_TYPES = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "application/pdf": ".pdf",
}

MAX_FILE_SIZE = settings.MAX_UPLOAD_SIZE  # default 10 MB

# ── Cloudinary lazy-init ──────────────────────────────────────────────
_cloudinary_configured = False

def _ensure_cloudinary():
    global _cloudinary_configured
    if _cloudinary_configured:
        return True
    if not (settings.CLOUDINARY_CLOUD_NAME and settings.CLOUDINARY_API_KEY and settings.CLOUDINARY_API_SECRET):
        return False
    import cloudinary
    cloudinary.config(
        cloud_name=settings.CLOUDINARY_CLOUD_NAME,
        api_key=settings.CLOUDINARY_API_KEY,
        api_secret=settings.CLOUDINARY_API_SECRET,
        secure=True,
    )
    _cloudinary_configured = True
    return True


def _is_cloudinary_configured() -> bool:
    """Check if Cloudinary credentials are present."""
    return bool(settings.CLOUDINARY_CLOUD_NAME
                and settings.CLOUDINARY_API_KEY
                and settings.CLOUDINARY_API_SECRET)


def get_extension(content_type: str) -> str:
    """Get file extension based on mime type."""
    return ALLOWED_MIME_TYPES.get(content_type, "")


def _readable_env_status() -> str:
    """Return status of Cloudinary configuration."""
    missing = []
    if not settings.CLOUDINARY_CLOUD_NAME: missing.append("CLOUDINARY_CLOUD_NAME")
    if not settings.CLOUDINARY_API_KEY: missing.append("CLOUDINARY_API_KEY")
    if not settings.CLOUDINARY_API_SECRET: missing.append("CLOUDINARY_API_SECRET")
    if missing:
        return f"Missing config: {', '.join(missing)}"
    return "Cloudinary configured"


def _init_cloudinary():
    """Ensure Cloudinary config is loaded."""
    _ensure_cloudinary()


async def save_upload(file: UploadFile, subdirectory: str) -> str:
    """Validate and save an uploaded file (to Cloudinary in prod, locally in dev)."""
    if file.content_type not in ALLOWED_MIME_TYPES:
        raise ValueError(
            f"Invalid file type: {file.content_type}. "
            f"Allowed: {', '.join(ALLOWED_MIME_TYPES.keys())}"
        )

    # ── Read file bytes ONCE (async) ──
    content = await file.read()

    if len(content) == 0:
        raise ValueError("Uploaded file is empty.")

    if len(content) > MAX_FILE_SIZE:
        raise ValueError(f"File too large. Max size: {MAX_FILE_SIZE // (1024 * 1024)} MB")

    # ── Upload to Cloudinary if credentials are available ──
    if _ensure_cloudinary():
        import cloudinary.uploader
        folder = f"upahaar/{subdirectory}"
        public_id = f"{folder}/{uuid.uuid4().hex}"
        result = cloudinary.uploader.upload(
            io.BytesIO(content),
            public_id=public_id,
            resource_type="image",
            overwrite=True,
            format=get_extension(file.content_type).lstrip("."),
        )
        return result["secure_url"]

    # Fall back to local storage for local development
    try:
        ext = get_extension(file.content_type)
        filename = f"{uuid.uuid4().hex}{ext}"

        upload_path = Path(settings.UPLOAD_DIR) / subdirectory
        upload_path.mkdir(parents=True, exist_ok=True)

        file_path = upload_path / filename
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
