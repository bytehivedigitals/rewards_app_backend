"""Notification endpoints — list, mark as read, etc."""

from fastapi import APIRouter, Depends
from sqlalchemy import select, func, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.dependencies import get_current_user
from app.models.extra import Notification

router = APIRouter(prefix="/notifications", tags=["Notifications"])


@router.get("/")
async def list_notifications(
    page: int = 1,
    limit: int = 20,
    current_user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """List the current user's notifications."""
    query = (
        select(Notification)
        .where(Notification.recipient_id == current_user["id"])
        .order_by(Notification.sent_at.desc())
    )

    total = (await db.execute(select(func.count()).select_from(query.subquery()))).scalar() or 0
    offset = (page - 1) * limit
    result = await db.execute(query.offset(offset).limit(limit))
    notifs = result.scalars().all()

    return {
        "items": [
            {
                "id": str(n.id),
                "title": n.title,
                "body": n.body,
                "type": n.type,
                "is_read": n.is_read,
                "reference_id": n.reference_id,
                "sent_at": n.sent_at.isoformat() if n.sent_at else None,
            }
            for n in notifs
        ],
        "total": total,
        "page": page,
        "limit": limit,
        "unread_count": len([n for n in notifs if not n.is_read]),
    }


@router.patch("/{notification_id}/read")
async def mark_notification_read(
    notification_id: str,
    current_user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Mark a notification as read."""
    notif = await db.get(Notification, notification_id)
    if not notif or str(notif.recipient_id) != str(current_user["id"]):
        return {"message": "Notification not found"}
    notif.is_read = True
    return {"message": "Marked as read"}


@router.post("/mark-all-read")
async def mark_all_read(
    current_user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Mark all notifications as read."""
    stmt = (
        update(Notification)
        .where(Notification.recipient_id == current_user["id"], Notification.is_read == False)
        .values(is_read=True)
    )
    await db.execute(stmt)
    return {"message": "All notifications marked as read"}
