"""Points ledger model with proper indexes."""

import uuid
from datetime import date, datetime
from sqlalchemy import String, Integer, Text, Boolean, Date, ForeignKey, Index
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin


class PointsLedger(Base, TimestampMixin):
    __tablename__ = "points_ledger"

    __table_args__ = (
        Index("idx_ledger_user_id", "user_id"),
        Index("idx_ledger_expiry", "expiry_date", postgresql_where=(PointsLedger.is_expired == False) if False else None),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    bill_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("bills.id"), nullable=True)
    redemption_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("redemptions.id"), nullable=True)
    admin_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("admins.id"), nullable=True)
    points: Mapped[int] = mapped_column(Integer, nullable=False)
    type: Mapped[str] = mapped_column(String(10), nullable=False)  # CREDIT, DEBIT
    reason: Mapped[str] = mapped_column(Text, nullable=True)
    expiry_date: Mapped[date] = mapped_column(Date, nullable=True)
    is_expired: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    # Relationships
    user = relationship("User", back_populates="points_ledger")
    bill = relationship("Bill", backref="ledger_entries")
    redemption = relationship("Redemption", backref="ledger_entries")
