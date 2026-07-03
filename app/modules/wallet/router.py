"""Wallet and points ledger endpoints."""

from fastapi import APIRouter, Depends
from sqlalchemy import select, func, and_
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
    """Get current wallet state: balance, lifetime points, tier, streak, and health."""
    from datetime import datetime, timezone, timedelta
    from sqlalchemy import Date, cast

    result = await db.execute(select(User).where(User.id == current_user["id"]))
    user = result.scalar_one_or_none()
    if not user:
        raise NotFoundError("User not found")

    # Calculate lifetime points (total CREDIT)
    credit_result = await db.execute(
        select(func.coalesce(func.sum(PointsLedger.points), 0)).where(
            PointsLedger.user_id == user.id,
            PointsLedger.type == "CREDIT",
        )
    )
    lifetime = credit_result.scalar() or 0

    # ── Streak calculation ──
    # A streak is counted as consecutive days with credit transactions
    # We look at the last 30 days of CREDIT entries, group by date, and count consecutive
    now = datetime.now(timezone.utc)
    thirty_days_ago = now - timedelta(days=30)

    streak_entries = await db.execute(
        select(
            cast(PointsLedger.created_at, Date).label("entry_date"),
            func.count(PointsLedger.id).label("entry_count"),
        ).where(
            and_(
                PointsLedger.user_id == user.id,
                PointsLedger.type == "CREDIT",
                PointsLedger.created_at >= thirty_days_ago,
            )
        ).group_by(
            cast(PointsLedger.created_at, Date)
        ).order_by(
            cast(PointsLedger.created_at, Date).desc()
        )
    )
    active_dates = set(row[0] for row in streak_entries.all())

    # Count consecutive days going back from today
    streak_count = 0
    check_date = now.date()
    max_streak_days = 60
    for _ in range(max_streak_days):
        if check_date in active_dates:
            streak_count += 1
            check_date -= timedelta(days=1)
        else:
            break

    # ── Monthly earnings aggregation ──
    from sqlalchemy import extract
    monthly_result = await db.execute(
        select(
            extract("year", PointsLedger.created_at).label("yr"),
            extract("month", PointsLedger.created_at).label("mo"),
            func.coalesce(func.sum(PointsLedger.points), 0).label("total"),
        ).where(
            and_(
                PointsLedger.user_id == user.id,
                PointsLedger.type == "CREDIT",
                PointsLedger.created_at >= (now - timedelta(days=180)),
            )
        ).group_by(
            extract("year", PointsLedger.created_at),
            extract("month", PointsLedger.created_at),
        ).order_by(
            extract("year", PointsLedger.created_at),
            extract("month", PointsLedger.created_at),
        )
    )
    monthly_earnings = []
    month_names = ["", "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    for row in monthly_result.all():
        month_name = month_names[int(row.mo)] if 1 <= int(row.mo) <= 12 else str(row.mo)
        monthly_earnings.append({
            "month": month_name,
            "earned": row.total,
            "redeemed": 0,
        })

    # ── Points health breakdown ──
    now_date = now.date()
    # Count expiring soon (within 30 days) and expired
    expiring_result = await db.execute(
        select(
            func.coalesce(func.sum(PointsLedger.points), 0).label("total"),
        ).where(
            and_(
                PointsLedger.user_id == user.id,
                PointsLedger.expiry_date.isnot(None),
                PointsLedger.is_expired == False,
                PointsLedger.expiry_date <= (now_date + timedelta(days=30)),
                PointsLedger.expiry_date > now_date,
            )
        )
    )
    expiring_soon = expiring_result.scalar() or 0

    expired_result = await db.execute(
        select(
            func.coalesce(func.sum(PointsLedger.points), 0).label("total"),
        ).where(
            and_(
                PointsLedger.user_id == user.id,
                PointsLedger.is_expired == True,
            )
        )
    )
    expired_total = expired_result.scalar() or 0

    return {
        "points_balance": user.points_balance,
        "lifetime_points": lifetime,
        "tier": _get_tier(lifetime),
        "streak_count": streak_count,
        "monthly_earnings": monthly_earnings,
        "health": {
            "active": user.points_balance,
            "pending": 0,
            "expiring_soon": expiring_soon,
            "expired": expired_total,
            "total": user.points_balance + expiring_soon + expired_total,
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
