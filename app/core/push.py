"""Push notification service — Expo Push API.

The mobile app registers Expo push tokens (ExponentPushToken[...]) via
PATCH /users/me/fcm-token, which stores them on User.fcm_token. Expo's push
service relays messages to FCM/APNs under the hood, so no Firebase server
key is required on our side.

Endpoint: https://exp.host/--/api/v2/push/send
Docs: https://docs.expo.dev/push-notifications/sending-notifications/

When not configured or the token is not an Expo token, sends are logged and
skipped so the API never breaks.
"""

import asyncio
import logging
from typing import Optional

import httpx

from app.config import settings

logger = logging.getLogger("upahaar.push")

EXPO_PUSH_URL = "https://exp.host/--/api/v2/push/send"
EXPO_PUSH_CHUNK = 100  # Expo accepts up to 100 tickets per request


def is_expo_token(token: str) -> bool:
    """Expo push tokens look like ExponentPushToken[xxxxxx] or ExpoPushToken[xxxxxx]."""
    return token.startswith("ExponentPushToken[") or token.startswith("ExpoPushToken[")


def send_push(fcm_token: str, title: str, body: str,
              data: Optional[dict] = None) -> bool:
    """Send a push notification to a single Expo device token.

    Returns True on success. Never raises — safe for background tasks.
    """
    if not fcm_token:
        return False

    if not is_expo_token(fcm_token):
        logger.info("[PUSH] Not an Expo token (%s…) — skipped '%s'", fcm_token[:12], title)
        return False

    payload = {
        "to": fcm_token,
        "title": title,
        "body": body,
        "sound": "default",
        "priority": "high",
        "data": {k: str(v) for k, v in (data or {}).items()},
    }

    try:
        resp = httpx.post(
            EXPO_PUSH_URL,
            json=payload,
            headers={"Accept": "application/json", "Content-Type": "application/json"},
            timeout=15,
        )
        if resp.status_code != 200:
            logger.error("[PUSH] Expo HTTP %s: %s", resp.status_code, resp.text)
            return False

        # Expo returns a ticket: {status: "ok" | "error", details: {...}}
        # (a list of tickets when batch-sending)
        data = resp.json().get("data", {})
        results = data if isinstance(data, list) else [data]
        for result in results:
            status = result.get("status")
            if status == "ok":
                logger.info("[PUSH] Sent '%s' to device", title)
                return True
            details = result.get("details", {})
            error = details.get("error")
            if error == "DeviceNotRegistered":
                logger.warning("[PUSH] DeviceNotRegistered — stale token, should be cleared")
            else:
                logger.error("[PUSH] Expo error for '%s': %s — %s", title, error, result)
            return False
        return False
    except Exception as exc:
        logger.error("[PUSH] Failed to send '%s': %s", title, exc)
        return False


async def send_push_async(fcm_token: str, title: str, body: str,
                          data: Optional[dict] = None) -> bool:
    """Async wrapper — httpx is already async-friendly, but keep API uniform."""
    return await asyncio.to_thread(send_push, fcm_token, title, body, data)
