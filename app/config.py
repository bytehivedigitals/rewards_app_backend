"""Application configuration via Pydantic BaseSettings."""

from pydantic_settings import BaseSettings
from typing import Optional


class Settings(BaseSettings):
    # Database
    DATABASE_URL: str = "postgresql+asyncpg://localhost:5432/upahaarapp"

    # JWT
    SECRET_KEY: str = "change-me-in-production"
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 15
    REFRESH_TOKEN_EXPIRE_DAYS: int = 30

    # App
    APP_NAME: str = "Upahaar Rewards"
    DEBUG: bool = True
    API_PREFIX: str = "/api/v1"

    # CORS — frontend origins that can access the API (comma-separated)
    CORS_ORIGINS: str = "https://upharadmin-web.vercel.app,http://localhost:5173,http://localhost:3000"

    # File Upload
    UPLOAD_DIR: str = "./uploads"
    MAX_UPLOAD_SIZE: int = 10 * 1024 * 1024  # 10MB

    # Default Admin
    DEFAULT_ADMIN_EMAIL: str = "admin@upahaar.app"
    DEFAULT_ADMIN_PASSWORD: str = "Admin@123456"

    # Cloudinary (for image uploads)
    CLOUDINARY_CLOUD_NAME: str = ""
    CLOUDINARY_API_KEY: str = ""
    CLOUDINARY_API_SECRET: str = ""

    model_config = {"env_file": ".env", "case_sensitive": True}


settings = Settings()
