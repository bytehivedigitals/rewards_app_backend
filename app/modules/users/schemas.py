"""Pydantic schemas for user management."""

from pydantic import BaseModel, Field
from typing import Optional


class UpdateProfileRequest(BaseModel):
    full_name: Optional[str] = Field(None, min_length=2, max_length=100)
    email: Optional[str] = None
    business_name: Optional[str] = None
    address_line1: Optional[str] = None
    address_line2: Optional[str] = None
    city: Optional[str] = None
    state: Optional[str] = None
    pincode: Optional[str] = None
    gstin: Optional[str] = None


class FCMTokenRequest(BaseModel):
    fcm_token: str


class UserResponse(BaseModel):
    id: str
    full_name: str
    email: Optional[str] = None
    phone: str
    business_name: Optional[str] = None
    gstin: Optional[str] = None
    address_line1: Optional[str] = None
    address_line2: Optional[str] = None
    city: Optional[str] = None
    state: Optional[str] = None
    pincode: Optional[str] = None
    points_balance: int
    status: str
    referral_code: Optional[str] = None
    created_at: str

    class Config:
        from_attributes = True
