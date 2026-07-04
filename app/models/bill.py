"""Bill model with unique constraint on normalized invoice and proper indexes."""

import uuid
from datetime import date, datetime
from sqlalchemy import String, Integer, Numeric, Text, Date, DateTime, ForeignKey, UniqueConstraint, Index
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin


class Bill(Base, TimestampMixin):
    __tablename__ = "bills"

    __table_args__ = (
        UniqueConstraint("invoice_number_normalized", name="uq_bills_invoice_normalized"),
        Index("idx_bills_user_id", "user_id"),
        Index("idx_bills_status", "status"),
        Index("idx_bills_invoice_number", "invoice_number"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    invoice_number: Mapped[str] = mapped_column(String(100), nullable=False)
    invoice_number_normalized: Mapped[str] = mapped_column(String(100), nullable=False, index=False)
    purchase_amount: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    vendor_name: Mapped[str] = mapped_column(String(150), nullable=True)
    purchase_date: Mapped[date] = mapped_column(Date, nullable=False)
    category: Mapped[str] = mapped_column(String(100), nullable=True)
    file_url: Mapped[str] = mapped_column(Text, nullable=False)
    file_type: Mapped[str] = mapped_column(String(10), nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="PENDING", nullable=False)
    rejection_reason: Mapped[str] = mapped_column(Text, nullable=True)
    reviewed_by_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("admins.id"), nullable=True)
    reviewed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=True)
    points_credited: Mapped[int] = mapped_column(Integer, nullable=True)

    # Relationships
    user = relationship("User", back_populates="bills")
    reviewer = relationship("Admin", backref="reviewed_bills")
