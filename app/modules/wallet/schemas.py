"""Pydantic schemas for wallet and points."""

from pydantic import BaseModel
from typing import Optional


class WalletResponse(BaseModel):
    points_balance: int
    lifetime_points: int
    tier: str


class LedgerEntry(BaseModel):
    id: str
    points: int
    type: str  # CREDIT, DEBIT
    reason: Optional[str] = None
    bill_id: Optional[str] = None
    redemption_id: Optional[str] = None
    expiry_date: Optional[str] = None
    is_expired: bool
    created_at: str

    class Config:
        from_attributes = True
