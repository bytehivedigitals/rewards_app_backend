"""Shared FastAPI dependencies."""

import uuid
from fastapi import Header, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import UnauthorizedError
from app.core.security import decode_token
from app.db.session import get_db
from app.models.user import User


async def get_current_user(
    authorization: str = Header(None),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Extract and validate the current user from the JWT token.

    Verifies the user exists in the database before returning.
    """
    if not authorization or not authorization.startswith("Bearer "):
        raise UnauthorizedError("Missing or invalid authorization header")

    token = authorization.split(" ")[1]
    try:
        payload = decode_token(token)
    except ValueError:
        raise UnauthorizedError("Invalid or expired token")

    user_id_raw = payload.get("sub")
    if not user_id_raw:
        raise UnauthorizedError("Invalid token payload")

    try:
        user_uuid = uuid.UUID(user_id_raw)
    except ValueError:
        raise UnauthorizedError("Invalid token payload")

    # Verify the user actually exists in the database
    result = await db.execute(select(User).where(User.id == user_uuid))
    user = result.scalar_one_or_none()
    if not user:
        raise UnauthorizedError("User not found or has been deactivated")

    return {
        "id": user_uuid,
        "role": payload.get("role", "CONTRACTOR"),
    }


async def get_optional_current_user(
    authorization: str = Header(None),
    db: AsyncSession = Depends(get_db),
) -> dict | None:
    """Try to extract the current user, but don't fail if no token.

    Also verifies the user exists in the database.
    """
    if not authorization or not authorization.startswith("Bearer "):
        return None
    token = authorization.split(" ")[1]
    try:
        payload = decode_token(token)
    except ValueError:
        return None

    user_id_raw = payload.get("sub")
    if not user_id_raw:
        return None

    try:
        user_uuid = uuid.UUID(user_id_raw)
    except ValueError:
        return None

    # Verify the user actually exists
    result = await db.execute(select(User).where(User.id == user_uuid))
    user = result.scalar_one_or_none()
    if not user:
        return None

    return {
        "id": user_uuid,
        "role": payload.get("role", "CONTRACTOR"),
    }
