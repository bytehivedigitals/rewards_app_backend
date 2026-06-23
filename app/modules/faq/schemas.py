"""Pydantic schemas for FAQ management."""

from pydantic import BaseModel
from typing import Optional


class FAQItemCreate(BaseModel):
    question: str
    answer: str
    category: str = "general"
    display_order: int = 0


class FAQItemUpdate(BaseModel):
    question: Optional[str] = None
    answer: Optional[str] = None
    category: Optional[str] = None
    display_order: Optional[int] = None
    is_active: Optional[bool] = None


class FAQItemResponse(BaseModel):
    id: str
    question: str
    answer: str
    category: str
    display_order: int
    is_active: bool
    created_at: str

    class Config:
        from_attributes = True
