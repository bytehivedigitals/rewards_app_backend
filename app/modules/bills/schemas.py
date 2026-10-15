"""Pydantic schemas for bill management."""

from pydantic import BaseModel, Field
from typing import Optional


class BillUploadRequest(BaseModel):
    invoice_number: str = Field(..., min_length=1, max_length=100)
    purchase_amount: float = Field(..., gt=0)
    vendor_name: Optional[str] = None
    purchase_date: str
    category: Optional[str] = None
    file_url: str
    file_type: str = "image"
    user_id: Optional[str] = None


class BillResponse(BaseModel):
    id: str
    user_id: str
    invoice_number: str
    purchase_amount: float
    vendor_name: Optional[str] = None
    purchase_date: str
    category: Optional[str] = None
    file_url: str
    file_type: str
    status: str
    rejection_reason: Optional[str] = None
    points_credited: Optional[int] = None
    created_at: str
    updated_at: str

    class Config:
        from_attributes = True


class DuplicateCheckResponse(BaseModel):
    is_duplicate: bool
    submitted_by_self: Optional[bool] = None
    submitted_at: Optional[str] = None
