"""Pydantic schemas for catalog."""

from pydantic import BaseModel
from typing import Optional


class CategoryResponse(BaseModel):
    id: str
    name: str
    icon_url: Optional[str] = None
    display_order: int
    status: str

    class Config:
        from_attributes = True


class ProductResponse(BaseModel):
    id: str
    name: str
    description: Optional[str] = None
    emoji: Optional[str] = None
    category_id: str
    category_name: Optional[str] = None
    points_price: int
    mrp: Optional[float] = None
    stock: int
    status: str
    images: list = []
    active_offer: Optional[dict] = None

    class Config:
        from_attributes = True
