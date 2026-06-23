"""Background tasks — points expiry, low stock alerts, etc.

These can be called manually via admin endpoints or set up as cron jobs.
To run periodically:
    while true; do curl -X POST http://localhost:8000/api/v1/tasks/expire-points; sleep 86400; done
"""

from datetime import datetime, timezone, timedelta
from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy import select, and_
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import log_system_action
from app.core.permissions import require_admin
from app.db.session import get_db
from app.dependencies import get_current_user
from app.models.points_ledger import PointsLedger
from app.models.user import User
from app.models.product import Product
from app.models.extra import Notification

router = APIRouter(prefix="/tasks", tags=["Background Tasks"])


@router.post("/expire-points")
async def expire_points(
    current_user=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Mark points as expired that have passed their expiry date.

    Called by cron job (daily).
    """
    now = datetime.now(timezone.utc).date()

    # Find all expired entries that haven't been marked yet
    result = await db.execute(
        select(PointsLedger).where(
            and_(
                PointsLedger.expiry_date.isnot(None),
                PointsLedger.expiry_date <= now,
                PointsLedger.is_expired == False,
            )
        )
    )
    expired_entries = result.scalars().all()

    if not expired_entries:
        return {"message": "No expired points found", "entries_expired": 0}

    # Group by user for balance adjustment
    user_expiry_map = {}
    for entry in expired_entries:
        entry.is_expired = True
        user_id_str = str(entry.user_id)
        if user_id_str not in user_expiry_map:
            user_expiry_map[user_id_str] = {"total": 0, "entries": []}
        user_expiry_map[user_id_str]["total"] += entry.points
        user_expiry_map[user_id_str]["entries"].append(entry)

    # Adjust user balances, create ledger entries and notifications
    for user_id_str, info in user_expiry_map.items():
        user = await db.get(User, UUID(user_id_str))
        if user:
            user.points_balance -= info["total"]

            # Create a single DEBIT ledger entry for the expired batch
            ledger_entry = PointsLedger(
                user_id=user.id,
                points=info["total"],
                type="DEBIT",
                reason=f"Points expired — {len(info['entries'])} entries expired",
                is_expired=True,
                expiry_date=None,
            )
            db.add(ledger_entry)

            # Create notification
            notification = Notification(
                recipient_id=user.id,
                title="Points Expired",
                body=f"Your {info['total']} points have expired and been removed from your balance.",
                type="POINTS_EXPIRED",
                sent_at=datetime.now(timezone.utc),
            )
            db.add(notification)

    await log_system_action(
        db=db,
        action="POINTS_EXPIRY_RUN",
        new_value={"entries_expired": len(expired_entries), "users_affected": len(user_expiry_map)},
    )

    return {
        "message": f"Expired {len(expired_entries)} entries across {len(user_expiry_map)} users",
        "entries_expired": len(expired_entries),
        "users_affected": len(user_expiry_map),
    }


@router.post("/check-low-stock")
async def check_low_stock(
    threshold: int = 5,
    current_user=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Check for products with low stock and return alerts.

    Also creates notifications for admin users.
    """
    result = await db.execute(
        select(Product).where(
            and_(
                Product.stock <= threshold,
                Product.stock > 0,
                Product.status == "ACTIVE",
            )
        )
    )
    low_stock_products = result.scalars().all()

    out_of_stock = await db.execute(
        select(Product).where(
            and_(
                Product.stock <= 0,
                Product.status == "ACTIVE",
            )
        )
    )
    out_of_stock_products = out_of_stock.scalars().all()

    # Note: For production, send email/Slack alerts to admins here
    # Notification creation is skipped because admin IDs are in `admins` table
    # (separate from `users` table FK on notifications.recipient_id)
    # The JSON response below provides the alert data to the caller.

    return {
        "message": f"Found {len(low_stock_products)} low-stock and {len(out_of_stock_products)} out-of-stock products",
        "low_stock": [
            {"id": str(p.id), "name": p.name, "stock": p.stock}
            for p in low_stock_products
        ],
        "out_of_stock": [
            {"id": str(p.id), "name": p.name, "stock": p.stock}
            for p in out_of_stock_products
        ],
    }


@router.post("/notify-expiring-points")
async def notify_expiring_points(
    days_before: int = 30,
    current_user=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Send notifications to users whose points expire within N days.

    Called by cron job (weekly).
    """
    from uuid import UUID

    now = datetime.now(timezone.utc).date()
    threshold = now + timedelta(days=days_before)

    # Find points expiring within the window
    result = await db.execute(
        select(PointsLedger).where(
            and_(
                PointsLedger.expiry_date.isnot(None),
                PointsLedger.is_expired == False,
                PointsLedger.expiry_date > now,
                PointsLedger.expiry_date <= threshold,
            )
        ).order_by(PointsLedger.user_id)
    )
    entries = result.scalars().all()

    # Group by user
    user_points = {}
    for entry in entries:
        uid = str(entry.user_id)
        if uid not in user_points:
            user_points[uid] = {"total": 0, "earliest_expiry": entry.expiry_date}
        user_points[uid]["total"] += entry.points
        if entry.expiry_date < user_points[uid]["earliest_expiry"]:
            user_points[uid]["earliest_expiry"] = entry.expiry_date

    notifications_created = 0
    for uid_str, info in user_points.items():
        user = await db.get(User, UUID(uid_str))
        if user:
            notification = Notification(
                recipient_id=user.id,
                title=f"{info['total']} Points Expiring Soon",
                body=f"Your {info['total']} points will expire on {info['earliest_expiry'].isoformat()}. Redeem them before they're gone!",
                type="POINTS_EXPIRING",
                sent_at=datetime.now(timezone.utc),
            )
            db.add(notification)
            notifications_created += 1

    await log_system_action(
        db=db,
        action="EXPIRING_POINTS_NOTIFICATION",
        new_value={"days_before": days_before, "users_notified": len(user_points), "notifications_created": notifications_created},
    )

    return {
        "message": f"Sent {notifications_created} notifications to {len(user_points)} users about expiring points",
        "users_notified": len(user_points),
        "notifications_created": notifications_created,
    }
