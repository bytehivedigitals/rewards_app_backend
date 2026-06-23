"""Import all models so Alembic and SQLAlchemy can discover them."""

from app.models.user import User
from app.models.admin import Admin
from app.models.bill import Bill
from app.models.points_ledger import PointsLedger
from app.models.product import Product, ProductCategory, ProductImage, Offer
from app.models.redemption import Redemption
from app.models.support_ticket import SupportTicket, SupportTicketMessage
from app.models.extra import PointsRule, AuditLog, Notification, RefreshToken
from app.models.faq import FAQItem

__all__ = [
    "User",
    "Admin",
    "Bill",
    "PointsLedger",
    "Product",
    "ProductCategory",
    "ProductImage",
    "Offer",
    "Redemption",
    "SupportTicket",
    "SupportTicketMessage",
    "PointsRule",
    "AuditLog",
    "Notification",
    "RefreshToken",
    "FAQItem",
]
