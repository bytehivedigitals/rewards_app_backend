"""Wallet and points ledger endpoints."""

from fastapi import APIRouter, Depends
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.db.session import get_db
from app.dependencies import get_current_user
from app.models.user import User
from app.models.points_ledger import PointsLedger

router = APIRouter(prefix="/wallet", tags=["Wallet"])


def _get_tier(lifetime_points: int) -> str:
    if lifetime_points >= 15000:
        return "Platinum"
    if lifetime_points >= 5000:
        return "Gold"
    if lifetime_points >= 1000:
        return "Silver"
    return "Bronze"


@router.get("/")
async def get_wallet(
    current_user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get current wallet state: balance, lifetime points, tier."""
    result = await db.execute(select(User).where(User.id == current_user["id"]))
    user = result.scalar_one_or_none()
    if not user:
        raise NotFoundError("User not found")

    # Calculate lifetime points
    credit_result = await db.execute(
        select(func.coalesce(func.sum(PointsLedger.points), 0)).where(
            PointsLedger.user_id == user.id,
            PointsLedger.type == "CREDIT",
        )
    )
    lifetime = credit_result.scalar() or 0

    return {
        "points_balance": user.points_balance,
        "lifetime_points": lifetime,
        "tier": _get_tier(lifetime),
        "monthly_earnings": [],  # TODO: implement monthly aggregation
        "health": {
            "active": user.points_balance,
            "pending": 0,
            "expiring_soon": 0,
            "expired": 0,
            "total": user.points_balance,
        },
    }


@router.get("/transactions")
async def get_transactions(
    page: int = 1,
    limit: int = 20,
    type: str = None,
    current_user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get paginated points ledger entries."""
    query = select(PointsLedger).where(PointsLedger.user_id == current_user["id"])
    if type:
        query = query.where(PointsLedger.type == type.upper())
    query = query.order_by(PointsLedger.created_at.desc())

    count_query = select(func.count()).select_from(query.subquery())
    total_result = await db.execute(count_query)
    total = total_result.scalar() or 0

    offset = (page - 1) * limit
    result = await db.execute(query.offset(offset).limit(limit))
    entries = result.scalars().all()

    return {
        "items": [
            {
                "id": str(e.id),
                "points": e.points,
                "type": e.type,
                "reason": e.reason,
                "bill_id": str(e.bill_id) if e.bill_id else None,
                "redemption_id": str(e.redemption_id) if e.redemption_id else None,
                "expiry_date": e.expiry_date.isoformat() if e.expiry_date else None,
                "is_expired": e.is_expired,
                "created_at": e.created_at.isoformat() if e.created_at else None,
            }
            for e in entries
        ],
        "total": total,
        "page": page,
        "limit": limit,
    }


@router.get("/expiring")
async def get_expiring_points(
    current_user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get points that are expiring soon (within 30 days)."""
    from datetime import datetime, timedelta, timezone
    from sqlalchemy import and_

    now = datetime.now(timezone.utc)
    thirty_days = now + timedelta(days=30)

    result = await db.execute(
        select(PointsLedger).where(
            and_(
                PointsLedger.user_id == current_user["id"],
                PointsLedger.expiry_date.isnot(None),
                PointsLedger.is_expired == False,
                PointsLedger.expiry_date <= thirty_days.date(),
                PointsLedger.expiry_date > now.date(),
            )
        ).order_by(PointsLedger.expiry_date)
    )
    entries = result.scalars().all()

    total_expiring = sum(e.points for e in entries)

    return {
        "total_expiring": total_expiring,
        "entries": [
            {
                "id": str(e.id),
                "points": e.points,
                "expiry_date": e.expiry_date.isoformat() if e.expiry_date else None,
                "reason": e.reason,
            }
            for e in entries
        ],
    }


@router.get("/stats")
async def get_wallet_stats(
    current_user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get wallet statistics."""
    result = await db.execute(select(User).where(User.id == current_user["id"]))
    user = result.scalar_one_or_none()
    if not user:
        raise NotFoundError("User not found")

    total_credited = await db.execute(
        select(func.coalesce(func.sum(PointsLedger.points), 0)).where(
            PointsLedger.user_id == user.id, PointsLedger.type == "CREDIT"
        )
    )
    total_redeemed = await db.execute(
        select(func.coalesce(func.sum(PointsLedger.points), 0)).where(
            PointsLedger.user_id == user.id, PointsLedger.type == "DEBIT"
        )
    )

    return {
        "balance": user.points_balance,
        "total_earned": total_credited.scalar() or 0,
        "total_redeemed": total_redeemed.scalar() or 0,
    }
