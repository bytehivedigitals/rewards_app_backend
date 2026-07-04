"""Redemption model."""

import uuid
from datetime import datetime
from sqlalchemy import String, Integer, Text, ForeignKey
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin


class Redemption(Base, TimestampMixin):
    __tablename__ = "redemptions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    product_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("products.id"), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    points_used: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(30), default="PENDING", nullable=False)
    tracking_number: Mapped[str] = mapped_column(String(100), nullable=True)
    courier_name: Mapped[str] = mapped_column(String(100), nullable=True)
    cancel_reason: Mapped[str] = mapped_column(Text, nullable=True)
    delivery_address: Mapped[dict] = mapped_column(JSONB, nullable=False)
    updated_by_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("admins.id"), nullable=True)
    estimated_delivery: Mapped[str] = mapped_column(String(20), nullable=True)

    user = relationship("User", back_populates="redemptions")
    product = relationship("Product", backref="redemptions", lazy="selectin")
    updated_by = relationship("Admin", backref="updated_redemptions")
