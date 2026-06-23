"""Role-based access control helpers."""

from enum import Enum
from fastapi import Depends
from app.core.exceptions import ForbiddenError
from app.dependencies import get_current_user


class UserRole(str, Enum):
    CONTRACTOR = "CONTRACTOR"
    ADMIN = "ADMIN"
    SUPER_ADMIN = "SUPER_ADMIN"
    MANAGER = "MANAGER"
    SUPPORT_STAFF = "SUPPORT_STAFF"
    FULFILLMENT_STAFF = "FULFILLMENT_STAFF"


ADMIN_ROLES = {UserRole.ADMIN, UserRole.SUPER_ADMIN, UserRole.MANAGER}
MANAGER_OR_ABOVE = {UserRole.ADMIN, UserRole.SUPER_ADMIN, UserRole.MANAGER}


def require_role(*allowed_roles: UserRole):
    """FastAPI dependency factory — requires the current user to have one of the specified roles."""
    async def role_checker(current_user=Depends(get_current_user)):
        user_role = current_user.get("role", "CONTRACTOR")
        if user_role not in {r.value for r in allowed_roles}:
            raise ForbiddenError("You do not have permission to perform this action")
        return current_user
    return role_checker


require_admin = require_role(UserRole.ADMIN, UserRole.SUPER_ADMIN, UserRole.MANAGER)
require_super_admin = require_role(UserRole.SUPER_ADMIN)
