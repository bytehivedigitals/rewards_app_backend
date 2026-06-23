"""User profile endpoints."""

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.db.session import get_db
from app.dependencies import get_current_user
from app.models.user import User
from app.modules.users.schemas import UpdateProfileRequest, FCMTokenRequest, UserResponse

router = APIRouter(prefix="/users", tags=["Users"])


def _user_to_response(user: User) -> dict:
    return {
        "id": str(user.id),
        "full_name": user.full_name,
        "email": user.email,
        "phone": user.phone,
        "business_name": user.business_name,
        "gstin": user.gstin,
        "address_line1": user.address_line1,
        "address_line2": user.address_line2,
        "city": user.city,
        "state": user.state,
        "pincode": user.pincode,
        "points_balance": user.points_balance,
        "status": user.status,
        "referral_code": user.referral_code,
        "created_at": user.created_at.isoformat() if user.created_at else "",
    }


@router.get("/me")
async def get_my_profile(
    current_user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get the current user's profile."""
    result = await db.execute(select(User).where(User.id == current_user["id"]))
    user = result.scalar_one_or_none()
    if not user:
        raise NotFoundError("User not found")
    return _user_to_response(user)


@router.patch("/me")
async def update_my_profile(
    req: UpdateProfileRequest,
    current_user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Update the current user's profile."""
    result = await db.execute(select(User).where(User.id == current_user["id"]))
    user = result.scalar_one_or_none()
    if not user:
        raise NotFoundError("User not found")

    update_data = req.model_dump(exclude_none=True)
    for key, value in update_data.items():
        setattr(user, key, value)

    return _user_to_response(user)


@router.patch("/me/fcm-token")
async def update_fcm_token(
    req: FCMTokenRequest,
    current_user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Register push notification token."""
    result = await db.execute(select(User).where(User.id == current_user["id"]))
    user = result.scalar_one_or_none()
    if not user:
        raise NotFoundError("User not found")
    user.fcm_token = req.fcm_token
    return {"message": "FCM token updated"}
