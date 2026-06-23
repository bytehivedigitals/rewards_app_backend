"""Pydantic schemas for support tickets."""

from pydantic import BaseModel
from typing import Optional


class CreateTicketRequest(BaseModel):
    category: str
    subject: str
    description: str
    bill_id: Optional[str] = None
    redemption_id: Optional[str] = None


class SendMessageRequest(BaseModel):
    message: str
