"""OTP generation, validation, and SMS dispatch service."""

import random
import time
from typing import Optional

# In-memory OTP store (replace with Redis in production)
_otp_store: dict[str, dict] = {}


def generate_otp(phone: str, length: int = 6, expiry_seconds: int = 300) -> str:
    """Generate and store an OTP for a phone number."""
    otp = "".join([str(random.randint(0, 9)) for _ in range(length)])

    # Track attempts and last send time for rate limiting
    now = time.time()
    existing = _otp_store.get(phone, {})
    send_count = existing.get("send_count", 0)

    # Rate limit: max 3 sends per hour
    if send_count >= 3 and now - existing.get("first_send_time", now) < 3600:
        raise ValueError("OTP rate limit exceeded. Max 3 sends per hour.")

    if send_count == 0:
        first_send_time = now
    else:
        first_send_time = existing.get("first_send_time", now)

    _otp_store[phone] = {
        "otp": otp,
        "expires_at": now + expiry_seconds,
        "attempts": 0,
        "max_attempts": 3,
        "send_count": send_count + 1,
        "first_send_time": first_send_time,
    }

    # In production, send via Twilio/MSG91 here
    print(f"[SMS] Sending OTP {otp} to {phone}")
    return otp


def verify_otp(phone: str, otp: str) -> bool:
    """Verify an OTP for a phone number."""
    stored = _otp_store.get(phone)
    if not stored:
        return False

    # Check expiry
    if time.time() > stored["expires_at"]:
        _otp_store.pop(phone, None)
        return False

    # Check attempts
    if stored["attempts"] >= stored["max_attempts"]:
        _otp_store.pop(phone, None)
        return False

    stored["attempts"] += 1

    if stored["otp"] == otp:
        _otp_store.pop(phone, None)
        return True

    return False


def get_otp_status(phone: str) -> Optional[dict]:
    """Get the current OTP status for a phone (for debugging)."""
    stored = _otp_store.get(phone)
    if not stored:
        return None
    remaining_attempts = stored["max_attempts"] - stored["attempts"]
    expires_in = max(0, int(stored["expires_at"] - time.time()))
    return {
        "remaining_attempts": remaining_attempts,
        "expires_in_seconds": expires_in,
    }
