"""Shared FastAPI dependencies."""

import uuid
from fastapi import Header

from app.core.exceptions import UnauthorizedError
from app.core.security import decode_token
from app.db.session import get_db


async def get_current_user(
    authorization: str = Header(None),
) -> dict:
    """Extract and validate the current user from the JWT token.

    Does NOT create a DB session — purely decodes the JWT.
    Routes needing the DB should use Depends(get_db) separately.
    """
    if not authorization or not authorization.startswith("Bearer "):
        raise UnauthorizedError("Missing or invalid authorization header")

    token = authorization.split(" ")[1]
    try:
        payload = decode_token(token)
    except ValueError:
        raise UnauthorizedError("Invalid or expired token")

    return {
        "id": uuid.UUID(payload.get("sub")),
        "role": payload.get("role", "CONTRACTOR"),
    }


async def get_optional_current_user(
    authorization: str = Header(None),
) -> dict | None:
    """Try to extract the current user, but don't fail if no token."""
    if not authorization or not authorization.startswith("Bearer "):
        return None
    token = authorization.split(" ")[1]
    try:
        payload = decode_token(token)
        return {
            "id": uuid.UUID(payload.get("sub")) if payload.get("sub") else None,
            "role": payload.get("role", "CONTRACTOR"),
        }
    except ValueError:
        return None
