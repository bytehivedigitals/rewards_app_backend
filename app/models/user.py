"""User / Contractor model."""

import uuid
from datetime import datetime
from sqlalchemy import String, Integer, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin


class User(Base, TimestampMixin):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    full_name: Mapped[str] = mapped_column(String(100), nullable=False)
    email: Mapped[str] = mapped_column(String(150), unique=True, nullable=True)
    phone: Mapped[str] = mapped_column(String(15), unique=True, nullable=False)
    business_name: Mapped[str] = mapped_column(String(150), nullable=True)
    gstin: Mapped[str] = mapped_column(String(15), nullable=True)
    address_line1: Mapped[str] = mapped_column(Text, nullable=True)
    address_line2: Mapped[str] = mapped_column(Text, nullable=True)
    city: Mapped[str] = mapped_column(String(100), nullable=True)
    state: Mapped[str] = mapped_column(String(100), nullable=True)
    pincode: Mapped[str] = mapped_column(String(10), nullable=True)
    points_balance: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="ACTIVE", nullable=False)
    ban_reason: Mapped[str] = mapped_column(Text, nullable=True)
    fcm_token: Mapped[str] = mapped_column(String(300), nullable=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=True)
    referral_code: Mapped[str] = mapped_column(String(20), unique=True, nullable=True)

    # Relationships
    bills = relationship("Bill", back_populates="user", lazy="selectin")
    points_ledger = relationship("PointsLedger", back_populates="user", lazy="selectin")
    redemptions = relationship("Redemption", back_populates="user", lazy="selectin")
    support_tickets = relationship("SupportTicket", back_populates="user", lazy="selectin")
    notifications = relationship("Notification", back_populates="recipient", lazy="selectin")
