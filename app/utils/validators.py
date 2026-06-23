"""Custom field validators for Pydantic schemas."""

import re
from typing import Optional


def validate_phone(phone: str) -> str:
    """Validate and normalize phone number."""
    cleaned = re.sub(r"[^\d+]", "", phone)
    if not cleaned.startswith("+"):
        cleaned = "+" + cleaned
    if len(cleaned) < 10 or len(cleaned) > 15:
        raise ValueError("Phone number must be between 10-15 digits")
    return cleaned


def validate_pincode(pincode: str) -> str:
    """Validate Indian PIN code."""
    cleaned = pincode.strip()
    if not re.match(r"^\d{6}$", cleaned):
        raise ValueError("PIN code must be exactly 6 digits")
    return cleaned


def validate_gstin(gstin: str) -> str:
    """Validate Indian GSTIN format."""
    cleaned = gstin.strip().upper()
    pattern = r"^\d{2}[A-Z]{5}\d{4}[A-Z]{1}\d[Z]{1}[A-Z\d]{1}$"
    if not re.match(pattern, cleaned):
        raise ValueError("Invalid GSTIN format")
    return cleaned


def validate_amount(amount: float) -> float:
    """Validate purchase amount."""
    if amount <= 0:
        raise ValueError("Amount must be positive")
    if amount > 9999999.99:
        raise ValueError("Amount too large")
    return round(amount, 2)


def sanitize_string(value: Optional[str], max_length: int = 500) -> Optional[str]:
    """Sanitize a string input — strip whitespace, limit length."""
    if value is None:
        return None
    cleaned = value.strip()
    if len(cleaned) > max_length:
        cleaned = cleaned[:max_length]
    return cleaned if cleaned else None
