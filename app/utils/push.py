"""Real-time push delivery via Expo Push Service (audible, high priority).

All messages carry ``sound: "default"`` + ``priority: "high"`` + the
``default`` Android channel so devices chime even when the app is closed.

Direction:
- User acts  (new ticket / message / redemption / bill)  → notify_admins()
- Admin acts (reply / approve / ship / broadcast)         → notify_user()
"""

import logging
from datetime import datetime, timezone

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

EXPO_PUSH_URL = "https://exp.host/--/api/v2/push/send"
ANDROID_CHANNEL = "default"

# Roles that staff the admin app (admins table — see modules/auth/router.py).
ACTIVE_ADMIN = "ACTIVE"


def _is_expo_token(token: str | None) -> bool:
    return bool(token) and token.startswith("ExponentPushToken[")


async def send_push(
    tokens: list[str],
    title: str,
    body: str,
    data: dict | None = None,
) -> int:
    """Send audible push to Expo Push tokens. Returns delivered count.

    Never raises — push must not break the API response on failure.
    Non-Expo (raw FCM) tokens are skipped; the inbox row still notifies.
    """
    expo_tokens = [t for t in tokens if _is_expo_token(t)]
    skipped = len(tokens) - len(expo_tokens)
    if skipped:
        logger.info("Push: skipping %d non-Expo token(s)", skipped)
    if not expo_tokens:
        return 0

    sent = 0
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            # Expo accepts max 100 messages per request.
            for i in range(0, len(expo_tokens), 100):
                chunk = expo_tokens[i: i + 100]
                messages = [
                    {
                        "to": token,
                        "title": title,
                        "body": body,
                        "data": data or {},
                        "sound": "default",
                        "priority": "high",
                        "channelId": ANDROID_CHANNEL,
                    }
                    for token in chunk
                ]
                resp = await client.post(EXPO_PUSH_URL, json=messages)
                if resp.status_code != 200:
                    logger.warning("Push failed HTTP %s: %s", resp.status_code, resp.text[:300])
                    continue
                for ticket in resp.json().get("data", []):
                    if ticket.get("status") == "ok":
                        sent += 1
                    else:
                        logger.warning("Push ticket error: %s", ticket)
    except Exception as exc:  # network down, DNS, timeout — never break the request
        logger.warning("Push send failed: %s", exc)
    return sent


async def notify_user(
    db: AsyncSession,
    user_id,
    title: str,
    body: str,
    notif_type: str,
    data: dict | None = None,
    reference_id: str | None = None,
) -> int:
    """Inbox row + audible push to one user. Returns push-delivered count."""
    from app.models.user import User
    from app.models.extra import Notification

    user = await db.get(User, user_id)
    db.add(
        Notification(
            recipient_id=user_id,
            title=title,
            body=body,
            type=notif_type,
            reference_id=reference_id,
            sent_at=datetime.now(timezone.utc),
        )
    )
    await db.flush()
    token = getattr(user, "fcm_token", None)
    if not token:
        return 0
    payload = {"type": notif_type, **(data or {})}
    return await send_push([token], title, body, payload)


async def notify_admins(
    db: AsyncSession,
    title: str,
    body: str,
    notif_type: str,
    data: dict | None = None,
) -> int:
    """Audible push to every active admin with a registered device token.

    (Admins have no Notification-inbox rows — recipient_id FK points at
    users only; the push itself carries title/body/data.)
    """
    from app.models.admin import Admin

    result = await db.execute(
        select(Admin.fcm_token).where(
            Admin.status == ACTIVE_ADMIN,
            Admin.fcm_token.is_not(None),
        )
    )
    tokens = [t for t in result.scalars().all() if t]
    if not tokens:
        logger.info("Push: no admin devices registered")
        return 0
    payload = {"type": notif_type, **(data or {})}
    return await send_push(tokens, title, body, payload)
