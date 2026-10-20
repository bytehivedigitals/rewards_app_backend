"""Audit logging — auto-logs all admin actions to the audit_logs table."""

from datetime import datetime, timezone
from typing import Optional
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.models.extra import AuditLog


async def log_admin_action(
    db: AsyncSession,
    actor_id: str,
    action: str,
    target_type: Optional[str] = None,
    target_id: Optional[str] = None,
    old_value: Optional[dict] = None,
    new_value: Optional[dict] = None,
    ip_address: Optional[str] = None,
) -> AuditLog:
    """Create an audit log entry for an admin action.

    Usage in route handlers:
        await log_admin_action(
            db=db,
            actor_id=current_user["id"],
            action="BILL_APPROVED",
            target_type="bills",
            target_id=str(bill.id),
            old_value={"status": "PENDING"},
            new_value={"status": "APPROVED", "points_credited": 100},
        )
    """
    log_entry = AuditLog(
        actor_type="ADMIN",
        actor_id=str(actor_id),
        action=action,
        target_type=target_type,
        target_id=str(target_id) if target_id else None,
        old_value=old_value,
        new_value=new_value,
        ip_address=ip_address,
    )
    db.add(log_entry)
    return log_entry


async def log_system_action(
    db: AsyncSession,
    action: str,
    target_type: Optional[str] = None,
    target_id: Optional[str] = None,
    old_value: Optional[dict] = None,
    new_value: Optional[dict] = None,
) -> AuditLog:
    """Create an audit log entry for a system action (e.g., cron job)."""
    log_entry = AuditLog(
        actor_type="SYSTEM",
        actor_id="system",
        action=action,
        target_type=target_type,
        target_id=str(target_id) if target_id else None,
        old_value=old_value,
        new_value=new_value,
    )
    db.add(log_entry)
    return log_entry


# Standardized audit action names
class AuditActions:
    BILL_APPROVED = "BILL_APPROVED"
    BILL_REJECTED = "BILL_REJECTED"
    BILL_FLAGGED_DUPLICATE = "BILL_FLAGGED_DUPLICATE"
    USER_CREATED = "USER_CREATED"
    USER_BANNED = "USER_BANNED"
    USER_UNBANNED = "USER_UNBANNED"
    POINTS_ADJUSTED = "POINTS_ADJUSTED"
    PRODUCT_CREATED = "PRODUCT_CREATED"
    PRODUCT_UPDATED = "PRODUCT_UPDATED"
    PRODUCT_DELETED = "PRODUCT_DELETED"
    CATEGORY_CREATED = "CATEGORY_CREATED"
    CATEGORY_UPDATED = "CATEGORY_UPDATED"
    CATEGORY_DELETED = "CATEGORY_DELETED"
    OFFER_CREATED = "OFFER_CREATED"
    OFFER_UPDATED = "OFFER_UPDATED"
    OFFER_DELETED = "OFFER_DELETED"
    REDEMPTION_STATUS_UPDATED = "REDEMPTION_STATUS_UPDATED"
    TICKET_STATUS_UPDATED = "TICKET_STATUS_UPDATED"
    POINTS_RULE_CREATED = "POINTS_RULE_CREATED"
    POINTS_RULE_UPDATED = "POINTS_RULE_UPDATED"
    POINTS_RULE_DELETED = "POINTS_RULE_DELETED"
    NOTIFICATION_BROADCAST = "NOTIFICATION_BROADCAST"
    EMAIL_SENT = "EMAIL_SENT"
    ADMIN_CREATED = "ADMIN_CREATED"
    BULK_USER_IMPORT = "BULK_USER_IMPORT"
