"""Application configuration via Pydantic BaseSettings."""

from pydantic_settings import BaseSettings
from typing import Optional


class Settings(BaseSettings):
    # Database
    DATABASE_URL: str = "postgresql+asyncpg://localhost:5432/upahaarapp"
    DB_ECHO: bool = False
    DB_POOL_SIZE: int = 5
    DB_MAX_OVERFLOW: int = 10
    DB_POOL_TIMEOUT: int = 10
    DB_POOL_RECYCLE: int = 300
    DB_CONNECT_TIMEOUT: float = 10.0
    DB_COMMAND_TIMEOUT: float = 30.0
    DB_STATEMENT_CACHE_SIZE: int = 0
    DB_INIT_TIMEOUT_SECONDS: int = 20
    RUN_STARTUP_DB_INIT: bool = False

    # Catalog caching (seconds)
    CATALOG_CACHE_TTL_SECONDS: int = 60

    # JWT
    SECRET_KEY: str = "change-me-in-production"
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 15
    REFRESH_TOKEN_EXPIRE_DAYS: int = 30

    # App
    APP_NAME: str = "Smart Klub"
    DEBUG: bool = False
    API_PREFIX: str = "/api/v1"

    # CORS — frontend origins that can access the API (comma-separated)
    CORS_ORIGINS: str = "https://upharadmin-web.vercel.app,http://localhost:5173,http://localhost:3000"

    # File Upload (local fallback)
    UPLOAD_DIR: str = "./uploads"
    MAX_UPLOAD_SIZE: int = 10 * 1024 * 1024  # 10MB

    # Cloudinary (set these in Vercel env vars to enable cloud uploads)
    CLOUDINARY_CLOUD_NAME: Optional[str] = None
    CLOUDINARY_API_KEY: Optional[str] = None
    CLOUDINARY_API_SECRET: Optional[str] = None

    # Default Admin
    DEFAULT_ADMIN_EMAIL: str = "admin@upahaar.app"
    DEFAULT_ADMIN_PASSWORD: str = "Admin@123456"

    # Cloudinary (for image uploads)
    CLOUDINARY_CLOUD_NAME: str = ""
    CLOUDINARY_API_KEY: str = ""
    CLOUDINARY_API_SECRET: str = ""

    # Email (SMTP — Gmail)
    SMTP_HOST: str = "smtp.gmail.com"
    SMTP_PORT: int = 587
    SMTP_USER: str = "aspectenterrprises2019@gmail.com"
    SMTP_PASSWORD: str = ""  # Gmail App Password (16 chars, not the account password)
    EMAIL_FROM: str = "aspectenterrprises2019@gmail.com"
    EMAIL_FROM_NAME: str = "Upahaar Rewards"
    ADMIN_NOTIFY_EMAIL: str = "aspectenterrprises2019@gmail.com"
    EMAILS_ENABLED: bool = True

    # Push notifications — Expo Push API (no credentials needed;
    # the app registers ExponentPushToken[...] values)

    model_config = {"env_file": ".env", "case_sensitive": True}


settings = Settings()
