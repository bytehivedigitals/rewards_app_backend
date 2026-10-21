"""Async SQLAlchemy session management."""

import os
from typing import AsyncGenerator

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.config import settings


def _is_serverless() -> bool:
    """Detect Vercel/AWS Lambda so we keep a tiny per-instance connection pool."""
    return bool(
        os.getenv("VERCEL")
        or os.getenv("AWS_LAMBDA_FUNCTION_NAME")
        or os.getenv("AWS_EXECUTION_ENV")
    )


_SERVERLESS = _is_serverless()
_POOL_SIZE = 1 if _SERVERLESS else settings.DB_POOL_SIZE
_MAX_OVERFLOW = 0 if _SERVERLESS else settings.DB_MAX_OVERFLOW

engine = create_async_engine(
    settings.DATABASE_URL,
    echo=settings.DB_ECHO,
    pool_size=_POOL_SIZE,
    max_overflow=_MAX_OVERFLOW,
    pool_timeout=settings.DB_POOL_TIMEOUT,
    pool_recycle=settings.DB_POOL_RECYCLE,
    pool_pre_ping=True,
    pool_use_lifo=True,
    connect_args={
        "timeout": settings.DB_CONNECT_TIMEOUT,
        "command_timeout": settings.DB_COMMAND_TIMEOUT,
        # PgBouncer/Rivestack transaction pooling does not support prepared statements.
        "statement_cache_size": settings.DB_STATEMENT_CACHE_SIZE,
        "server_settings": {"application_name": settings.APP_NAME},
    },
)

async_session_factory = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


async def get_db(request: Request) -> AsyncGenerator[AsyncSession, None]:
    """Yield a request-scoped session.

    Only mutating HTTP methods are committed automatically; read-only requests
    close their transaction without issuing a needless COMMIT.
    """
    async with async_session_factory() as session:
        try:
            yield session
            if request.method not in ("GET", "HEAD", "OPTIONS"):
                await session.commit()
        except Exception:
            await session.rollback()
            raise
