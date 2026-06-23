"""Pydantic schemas for redemptions."""

from pydantic import BaseModel
from typing import Optional


class CreateRedemptionRequest(BaseModel):
    product_id: str
    quantity: int = 1
    address_id: Optional[str] = None
    delivery_address: dict


class RedemptionResponse(BaseModel):
    id: str
    product_id: str
    product_name: Optional[str] = None
    product_emoji: Optional[str] = None
    quantity: int
    points_used: int
    status: str
    tracking_number: Optional[str] = None
    courier_name: Optional[str] = None
    delivery_address: dict
    estimated_delivery: Optional[str] = None
    created_at: str

    class Config:
        from_attributes = True
