"""Unified notification dispatcher — one call fans out to in-app + email + push.

In-app messages are written to the `notifications` table (read by the mobile
app via GET /notifications). Email and push are queued onto FastAPI
BackgroundTasks so the HTTP response is never blocked by SMTP/FCM latency.

Usage inside a route handler:
    background_tasks: BackgroundTasks   # add as a dependency param
    ...
    await notify_user(
        db, background_tasks, user,
        title="...", body="...", ntype="POINTS_CREDITED",
        email_subject="...", email_html="...",   # optional email
        push=True,                                # optional push
    )
"""

import logging
from datetime import datetime, timezone
from typing import Optional

from fastapi import BackgroundTasks
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import email as email_service
from app.core import push as push_service
from app.models.extra import Notification
from app.models.user import User

logger = logging.getLogger("upahaar.notify")


def _queue_email(background_tasks: BackgroundTasks, to: Optional[str],
                 subject: str, html: str) -> None:
    if not to:
        logger.info("[NOTIFY] No email on file — skipped '%s'", subject)
        return
    background_tasks.add_task(email_service.send_email_async, to, subject, html)


def _queue_push(background_tasks: BackgroundTasks, fcm_token: Optional[str],
                title: str, body: str, data: Optional[dict] = None) -> None:
    if not fcm_token:
        return
    background_tasks.add_task(push_service.send_push_async, fcm_token, title, body, data)


async def notify_user(
    db: AsyncSession,
    background_tasks: BackgroundTasks,
    user: User,
    *,
    title: str,
    body: str,
    ntype: str,
    reference_id: Optional[str] = None,
    email_subject: Optional[str] = None,
    email_html: Optional[str] = None,
    push: bool = True,
) -> None:
    """Fan out a user-facing notification across in-app, email, and push.

    All outbound delivery is deferred to background tasks; only the in-app row
    participates in the request transaction.
    """
    db.add(Notification(
        recipient_id=user.id,
        title=title,
        body=body,
        type=ntype,
        reference_id=str(reference_id) if reference_id else None,
        sent_at=datetime.now(timezone.utc),
    ))

    if email_subject and email_html:
        _queue_email(background_tasks, user.email, email_subject, email_html)

    if push:
        _queue_push(background_tasks, user.fcm_token, title, body,
                    data={"type": ntype, "reference_id": str(reference_id) if reference_id else ""})


async def notify_admin_email(
    background_tasks: BackgroundTasks,
    subject: str,
    html: str,
) -> None:
    """Queue an informational email to the configured admin address."""
    background_tasks.add_task(email_service.send_admin_email_async, subject, html)
