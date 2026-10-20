"""Pydantic schemas for admin operations."""

from pydantic import BaseModel, Field
from typing import Optional


class ApproveBillRequest(BaseModel):
    purchase_amount: Optional[float] = None


class RejectBillRequest(BaseModel):
    rejection_reason: str


class AdjustPointsRequest(BaseModel):
    points: int
    reason: str


class BanUserRequest(BaseModel):
    reason: str


class CreateProductRequest(BaseModel):
    name: str
    description: Optional[str] = None
    emoji: Optional[str] = None
    category_id: str
    points_price: int
    mrp: Optional[float] = None
    stock: int = 0


class UpdateProductRequest(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    emoji: Optional[str] = None
    category_id: Optional[str] = None
    points_price: Optional[int] = None
    mrp: Optional[float] = None
    stock: Optional[int] = None
    status: Optional[str] = None


class CreateCategoryRequest(BaseModel):
    name: str
    icon_url: Optional[str] = None
    display_order: int = 0


class CreateOfferRequest(BaseModel):
    product_id: str
    offer_name: str
    discount_type: str
    discount_value: int
    start_datetime: str
    end_datetime: str


class UpdateRedemptionStatusRequest(BaseModel):
    status: str
    tracking_number: Optional[str] = None
    courier_name: Optional[str] = None
    cancel_reason: Optional[str] = None


class CreatePointsRuleRequest(BaseModel):
    rule_name: str
    rule_type: str
    config: dict
    active_from: Optional[str] = None
    active_to: Optional[str] = None


class BroadcastNotificationRequest(BaseModel):
    title: str
    body: str
    type: str = "BROADCAST"
    segment: Optional[str] = None  # all, specific


class SendEmailRequest(BaseModel):
    """Admin composes an email to send to one or more recipients."""
    subject: str = Field(..., min_length=1, max_length=200)
    body: str = Field(..., min_length=1)  # plain text / simple HTML
    to: Optional[str] = None  # single email; defaults to ADMIN_NOTIFY_EMAIL
    to_user_id: Optional[str] = None  # alternatively target a registered user
    send_push: bool = False  # also deliver as an app push notification


class CreateAdminRequest(BaseModel):
    name: str
    email: str
    password: str
    role: str = "SUPPORT_STAFF"


class BulkImportResult(BaseModel):
    """Result summary for bulk user import."""
    total_rows: int
    created: int
    updated: int
    skipped: int
    errors: list[dict]
    imported_users: list[dict]


class CreateUserRequest(BaseModel):
    """Request schema for admin to create a single contractor user."""
    full_name: str
    email: str | None = None
    phone: str
    password: str = Field(..., min_length=6)
    points_balance: int = 0
    points_reason: str | None = None
    business_name: str | None = None


class ImportedUserInfo(BaseModel):
    email: str | None = None
    full_name: str
    phone: str | None = None
    points_balance: int
    status: str  # "created" | "updated" | "skipped"
    temp_password: str | None = None
