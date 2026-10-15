"""Support ticket endpoints — create, list, reply."""

from fastapi import APIRouter, Depends
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.db.session import get_db
from app.dependencies import get_current_user
from app.models.support_ticket import SupportTicket, SupportTicketMessage
from app.modules.support.schemas import CreateTicketRequest, SendMessageRequest

router = APIRouter(prefix="/support", tags=["Support"])


@router.post("/tickets")
async def create_ticket(
    req: CreateTicketRequest,
    current_user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Raise a new support ticket."""
    from datetime import datetime, timezone

    ticket = SupportTicket(
        user_id=current_user["id"],
        category=req.category,
        subject=req.subject,
        description=req.description,
        bill_id=req.bill_id,
        redemption_id=req.redemption_id,
        status="OPEN",
    )
    db.add(ticket)
    await db.flush()

    # 🔔 Real-time audible push to all admin devices
    from app.utils.push import notify_admins
    await notify_admins(
        db,
        title="New support ticket",
        body=f"{req.subject} — {req.category}",
        notif_type="admin_ticket",
        data={"ticket_id": str(ticket.id)},
    )

    return {
        "id": str(ticket.id),
        "status": ticket.status,
        "message": "Ticket created successfully",
    }


@router.get("/tickets")
async def list_my_tickets(
    page: int = 1,
    limit: int = 20,
    current_user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """List the current user's support tickets."""
    query = (
        select(SupportTicket)
        .where(SupportTicket.user_id == current_user["id"])
        .order_by(SupportTicket.created_at.desc())
    )

    count_query = select(func.count()).select_from(query.subquery())
    total = (await db.execute(count_query)).scalar() or 0

    offset = (page - 1) * limit
    result = await db.execute(query.offset(offset).limit(limit))
    tickets = result.scalars().all()

    return {
        "items": [
            {
                "id": str(t.id),
                "category": t.category,
                "subject": t.subject,
                "status": t.status,
                "created_at": t.created_at.isoformat() if t.created_at else None,
            }
            for t in tickets
        ],
        "total": total,
        "page": page,
        "limit": limit,
    }


@router.get("/tickets/{ticket_id}")
async def get_ticket_detail(
    ticket_id: str,
    current_user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get a ticket's full details including messages."""
    result = await db.execute(
        select(SupportTicket).where(
            SupportTicket.id == ticket_id,
            SupportTicket.user_id == current_user["id"],
        )
    )
    ticket = result.scalar_one_or_none()
    if not ticket:
        raise NotFoundError("Ticket not found")

    return {
        "id": str(ticket.id),
        "category": ticket.category,
        "subject": ticket.subject,
        "description": ticket.description,
        "status": ticket.status,
        "bill_id": str(ticket.bill_id) if ticket.bill_id else None,
        "redemption_id": str(ticket.redemption_id) if ticket.redemption_id else None,
        "created_at": ticket.created_at.isoformat() if ticket.created_at else None,
        "messages": [
            {
                "id": str(m.id),
                "sender_type": m.sender_type,
                "message": m.message,
                "created_at": m.created_at.isoformat() if m.created_at else None,
            }
            for m in (ticket.messages or [])
        ],
    }


@router.post("/tickets/{ticket_id}/messages")
async def send_message(
    ticket_id: str,
    req: SendMessageRequest,
    current_user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Send a message on an existing ticket."""
    result = await db.execute(
        select(SupportTicket).where(
            SupportTicket.id == ticket_id,
            SupportTicket.user_id == current_user["id"],
        )
    )
    ticket = result.scalar_one_or_none()
    if not ticket:
        raise NotFoundError("Ticket not found")

    message = SupportTicketMessage(
        ticket_id=ticket.id,
        sender_type="USER",
        sender_id=str(current_user["id"]),
        message=req.message,
    )
    db.add(message)

    if ticket.status == "RESOLVED":
        ticket.status = "OPEN"

    await db.flush()

    # 🔔 User messaged → buzz every admin device with sound
    from app.utils.push import notify_admins
    preview = req.message[:120]
    await notify_admins(
        db,
        title=f"New message: {ticket.subject}",
        body=preview,
        notif_type="admin_ticket",
        data={"ticket_id": str(ticket.id)},
    )

    return {"message": "Message sent"}
