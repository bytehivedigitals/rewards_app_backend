"""Admin endpoints — full administrative control panel with audit logging."""

import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status, UploadFile, File
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings

from app.core import email as email_service
from app.core import notify as notify_service
from app.core.exceptions import NotFoundError, DuplicateError
from app.core.permissions import require_admin, require_super_admin
from app.core.security import hash_password
from app.core.audit import log_admin_action, log_system_action, AuditActions
from app.db.session import get_db
from app.dependencies import get_current_user
from app.models.user import User
from app.models.admin import Admin
from app.models.bill import Bill
from app.models.points_ledger import PointsLedger
from app.models.product import Product, ProductCategory, ProductImage, Offer
from app.models.redemption import Redemption
from app.models.support_ticket import SupportTicket, SupportTicketMessage
from app.models.extra import PointsRule, AuditLog, Notification
from app.utils.storage import save_upload
from app.modules.admin.schemas import (
    ApproveBillRequest, RejectBillRequest, AdjustPointsRequest, BanUserRequest,
    CreateProductRequest, UpdateProductRequest, CreateCategoryRequest,
    CreateOfferRequest, UpdateRedemptionStatusRequest, CreatePointsRuleRequest,
    BroadcastNotificationRequest, CreateAdminRequest, CreateUserRequest,
    SendEmailRequest,
)

router = APIRouter(prefix="/admin", tags=["Admin"])


def _serialize_for_audit(val: dict) -> dict:
    """Convert any UUID objects to strings for JSONB column serialization."""
    if isinstance(val, dict):
        return {k: str(v) if isinstance(v, uuid.UUID) else v for k, v in val.items()}
    return val


def get_product_image_url(product) -> str:
    """Helper to get the primary or first product image URL."""
    if not product or not getattr(product, "images", None):
        return None
    primary = next((img for img in product.images if img.is_primary), product.images[0])
    return primary.image_url


# ── Dashboard ────────────────────────────────────────────────────────

@router.get("/dashboard")
async def get_dashboard(
    current_user=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Get admin dashboard metrics."""
    total_users = (await db.execute(select(func.count(User.id)))).scalar() or 0
    pending_bills = (await db.execute(
        select(func.count(Bill.id)).where(Bill.status == "PENDING")
    )).scalar() or 0
    total_points_issued = (await db.execute(
        select(func.coalesce(func.sum(PointsLedger.points), 0)).where(PointsLedger.type == "CREDIT")
    )).scalar() or 0
    total_points_redeemed = (await db.execute(
        select(func.coalesce(func.sum(PointsLedger.points), 0)).where(PointsLedger.type == "DEBIT")
    )).scalar() or 0
    pending_redemptions = (await db.execute(
        select(func.count(Redemption.id)).where(Redemption.status == "PENDING")
    )).scalar() or 0
    open_tickets = (await db.execute(
        select(func.count(SupportTicket.id)).where(SupportTicket.status.in_(["OPEN", "IN_PROGRESS"]))
    )).scalar() or 0
    low_stock = (await db.execute(
        select(func.count(Product.id)).where(Product.stock <= 5, Product.status == "ACTIVE")
    )).scalar() or 0

    return {
        "total_users": total_users,
        "pending_bills": pending_bills,
        "total_points_issued": total_points_issued,
        "total_points_redeemed": total_points_redeemed,
        "pending_redemptions": pending_redemptions,
        "open_tickets": open_tickets,
        "low_stock_products": low_stock,
    }


# ── Bills Management ────────────────────────────────────────────────

@router.get("/bills")
async def admin_list_bills(
    status: str = None,
    page: int = 1,
    limit: int = 20,
    current_user=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """List all bills with optional status filter."""
    query = select(Bill)
    if status:
        query = query.where(Bill.status == status)
    query = query.order_by(Bill.created_at.desc())

    total = (await db.execute(select(func.count()).select_from(query.subquery()))).scalar() or 0
    offset = (page - 1) * limit
    result = await db.execute(query.offset(offset).limit(limit))
    bills = result.scalars().all()

    items = []
    for b in bills:
        user = await db.get(User, b.user_id)
        items.append({
            "id": str(b.id),
            "user_id": str(b.user_id),
            "user_name": user.full_name if user else None,
            "invoice_number": b.invoice_number,
            "purchase_amount": float(b.purchase_amount),
            "vendor_name": b.vendor_name,
            "category": b.category,
            "file_url": b.file_url,
            "status": b.status,
            "points_credited": b.points_credited,
            "created_at": b.created_at.isoformat() if b.created_at else None,
        })

    return {"items": items, "total": total, "page": page, "limit": limit}


@router.get("/bills/{bill_id}")
async def admin_get_bill(
    bill_id: str,
    current_user=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Get full bill detail for review."""
    result = await db.execute(select(Bill).where(Bill.id == bill_id))
    bill = result.scalar_one_or_none()
    if not bill:
        raise NotFoundError("Bill not found")
    user = await db.get(User, bill.user_id)
    return {
        "id": str(bill.id),
        "user_id": str(bill.user_id),
        "user_name": user.full_name if user else None,
        "user_phone": user.phone if user else None,
        "invoice_number": bill.invoice_number,
        "purchase_amount": float(bill.purchase_amount),
        "vendor_name": bill.vendor_name,
        "purchase_date": bill.purchase_date.isoformat() if bill.purchase_date else None,
        "category": bill.category,
        "file_url": bill.file_url,
        "file_type": bill.file_type,
        "status": bill.status,
        "rejection_reason": bill.rejection_reason,
        "points_credited": bill.points_credited,
        "created_at": bill.created_at.isoformat() if bill.created_at else None,
    }


def _calculate_points(amount: float) -> int:
    """Simple points calculation: 1 point per ₹100 (flat rate)."""
    import math
    return math.floor(amount / 100)


@router.patch("/bills/{bill_id}/approve")
async def admin_approve_bill(
    bill_id: str,
    background_tasks: BackgroundTasks,
    req: ApproveBillRequest = None,
    current_user=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Approve a bill and credit points to the contractor."""
    result = await db.execute(select(Bill).where(Bill.id == bill_id))
    bill = result.scalar_one_or_none()
    if not bill:
        raise NotFoundError("Bill not found")

    if bill.status != "PENDING":
        raise HTTPException(status_code=400, detail="Bill is not in PENDING status")

    old_status = bill.status
    amount = req.purchase_amount if req and req.purchase_amount else bill.purchase_amount
    points = _calculate_points(float(amount))

    bill.status = "APPROVED"
    bill.points_credited = points
    bill.reviewed_by_id = current_user["id"]
    bill.reviewed_at = datetime.now(timezone.utc)

    # Credit points to user
    user = await db.get(User, bill.user_id)
    if user:
        user.points_balance += points

    # Create ledger entry
    ledger = PointsLedger(
        user_id=bill.user_id,
        bill_id=bill.id,
        points=points,
        type="CREDIT",
        reason=f"Bill approved — {bill.invoice_number}",
    )
    db.add(ledger)

    # Audit log
    await log_admin_action(
        db=db,
        actor_id=current_user["id"],
        action=AuditActions.BILL_APPROVED,
        target_type="bills",
        target_id=bill.id,
        old_value={"status": old_status},
        new_value={"status": "APPROVED", "points_credited": points},
    )

    # Notify user — points credited (in-app + email + push)
    if user and points > 0:
        reason = f"Bill approved — {bill.invoice_number}"
        subject, html = email_service.points_credited_email(
            user.full_name, points, user.points_balance, reason,
        )
        await notify_service.notify_user(
            db, background_tasks, user,
            title=f"+{points} points credited 💰",
            body=f"{points} points from bill {bill.invoice_number} have been added to your wallet. New balance: {user.points_balance:,} points.",
            ntype="POINTS_CREDITED",
            reference_id=str(bill.id),
            email_subject=subject,
            email_html=html,
        )

    return {
        "message": "Bill approved",
        "points_credited": points,
        "new_balance": user.points_balance if user else 0,
    }


@router.patch("/bills/{bill_id}/reject")
async def admin_reject_bill(
    bill_id: str,
    req: RejectBillRequest,
    current_user=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Reject a bill with a mandatory reason."""
    result = await db.execute(select(Bill).where(Bill.id == bill_id))
    bill = result.scalar_one_or_none()
    if not bill:
        raise NotFoundError("Bill not found")

    old_status = bill.status
    bill.status = "REJECTED"
    bill.rejection_reason = req.rejection_reason
    bill.reviewed_by_id = current_user["id"]
    bill.reviewed_at = datetime.now(timezone.utc)

    await log_admin_action(
        db=db, actor_id=current_user["id"], action=AuditActions.BILL_REJECTED,
        target_type="bills", target_id=bill.id,
        old_value={"status": old_status}, new_value={"status": "REJECTED", "reason": req.rejection_reason},
    )

    # 🔔 Bill rejected → buzz the user with sound
    from app.utils.push import notify_user
    await notify_user(
        db, bill.user_id,
        title="Bill update",
        body=f"Bill {bill.invoice_number} was rejected: {req.rejection_reason}",
        notif_type="bill_update",
        data={"bill_id": str(bill.id)},
        reference_id=str(bill.id),
    )

    return {"message": "Bill rejected", "reason": req.rejection_reason}


@router.patch("/bills/{bill_id}/flag-duplicate")
async def admin_flag_duplicate(
    bill_id: str,
    current_user=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Flag a bill as duplicate."""
    result = await db.execute(select(Bill).where(Bill.id == bill_id))
    bill = result.scalar_one_or_none()
    if not bill:
        raise NotFoundError("Bill not found")

    old_status = bill.status
    bill.status = "DUPLICATE"
    bill.reviewed_by_id = current_user["id"]
    bill.reviewed_at = datetime.now(timezone.utc)

    await log_admin_action(
        db=db, actor_id=current_user["id"], action=AuditActions.BILL_FLAGGED_DUPLICATE,
        target_type="bills", target_id=bill.id,
        old_value={"status": old_status}, new_value={"status": "DUPLICATE"},
    )

    return {"message": "Bill flagged as duplicate"}


# ── User Management ─────────────────────────────────────────────────

@router.get("/users")
async def admin_list_users(
    page: int = 1,
    limit: int = 20,
    search: str = None,
    current_user=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """List all contractors."""
    query = select(User)
    if search:
        s = f"%{search}%"
        query = query.where(
            User.full_name.ilike(s) | User.email.ilike(s) | User.phone.ilike(s)
        )
    query = query.order_by(User.created_at.desc())

    total = (await db.execute(select(func.count()).select_from(query.subquery()))).scalar() or 0
    offset = (page - 1) * limit
    result = await db.execute(query.offset(offset).limit(limit))
    users = result.scalars().all()

    return {
        "items": [
            {
                "id": str(u.id),
                "full_name": u.full_name,
                "email": u.email,
                "phone": u.phone,
                "points_balance": u.points_balance,
                "status": u.status,
                "created_at": u.created_at.isoformat() if u.created_at else None,
            }
            for u in users
        ],
        "total": total,
        "page": page,
        "limit": limit,
    }


@router.get("/users/{user_id}")
async def admin_get_user(
    user_id: str,
    current_user=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Get full user profile with stats."""
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user:
        raise NotFoundError("User not found")

    return {
        "id": str(user.id),
        "full_name": user.full_name,
        "email": user.email,
        "phone": user.phone,
        "business_name": user.business_name,
        "points_balance": user.points_balance,
        "status": user.status,
        "ban_reason": user.ban_reason,
        "created_at": user.created_at.isoformat() if user.created_at else None,
    }


@router.post("/users/{user_id}/ban")
async def admin_ban_user(
    user_id: str,
    req: BanUserRequest,
    current_user=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Ban a contractor account."""
    user = await db.get(User, user_id)
    if not user:
        raise NotFoundError("User not found")
    old_status = user.status
    user.status = "BANNED"
    user.ban_reason = req.reason

    await log_admin_action(
        db=db, actor_id=current_user["id"], action=AuditActions.USER_BANNED,
        target_type="users", target_id=user.id,
        old_value={"status": old_status}, new_value={"status": "BANNED", "reason": req.reason},
    )

    return {"message": "User banned", "reason": req.reason}


@router.post("/users/{user_id}/unban")
async def admin_unban_user(
    user_id: str,
    current_user=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Unban a contractor account."""
    user = await db.get(User, user_id)
    if not user:
        raise NotFoundError("User not found")
    old_status = user.status
    user.status = "ACTIVE"
    user.ban_reason = None

    await log_admin_action(
        db=db, actor_id=current_user["id"], action=AuditActions.USER_UNBANNED,
        target_type="users", target_id=user.id,
        old_value={"status": old_status}, new_value={"status": "ACTIVE"},
    )

    return {"message": "User unbanned"}


@router.post("/users/{user_id}/adjust-points")
async def admin_adjust_points(
    user_id: str,
    req: AdjustPointsRequest,
    background_tasks: BackgroundTasks,
    current_user=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Manually adjust a user's points (positive to add, negative to deduct)."""
    user = await db.get(User, user_id)
    if not user:
        raise NotFoundError("User not found")

    old_balance = user.points_balance
    user.points_balance += req.points

    ledger_type = "CREDIT" if req.points > 0 else "DEBIT"
    ledger = PointsLedger(
        user_id=user.id,
        admin_id=current_user["id"],
        points=abs(req.points),
        type=ledger_type,
        reason=req.reason,
    )
    db.add(ledger)

    await log_admin_action(
        db=db, actor_id=current_user["id"], action=AuditActions.POINTS_ADJUSTED,
        target_type="users", target_id=user.id,
        old_value={"points_balance": old_balance}, new_value={"points_balance": user.points_balance, "adjustment": req.points, "reason": req.reason},
    )

    # Notify user for credits (in-app + email + push)
    if req.points > 0:
        subject, html = email_service.points_credited_email(
            user.full_name, req.points, user.points_balance, req.reason or "Manual adjustment",
        )
        await notify_service.notify_user(
            db, background_tasks, user,
            title=f"+{req.points} points credited 💰",
            body=f"{req.points} points have been added to your wallet. New balance: {user.points_balance:,} points.",
            ntype="POINTS_CREDITED",
            email_subject=subject,
            email_html=html,
        )

    return {
        "message": f"Points adjusted by {req.points}",
        "new_balance": user.points_balance,
    }


@router.post("/users", response_model=dict)
async def admin_create_user(
    req: CreateUserRequest,
    background_tasks: BackgroundTasks,
    current_user=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Admin creates a single contractor user with password and optional initial points.

    The user can use the provided password to log in to the app.
    If initial points (points_balance) are provided, a ledger entry is created
    and the points are reflected in the user's wallet immediately.
    """
    # Check if phone already exists
    existing = await db.execute(select(User).where(User.phone == req.phone))
    if existing.scalar_one_or_none():
        raise DuplicateError("Phone number already registered")

    # Check if email already exists
    if req.email:
        existing_email = await db.execute(select(User).where(User.email == req.email))
        if existing_email.scalar_one_or_none():
            raise DuplicateError("Email already registered")

    # Generate unique referral code
    referral_code = f"REF{uuid.uuid4().hex[:8].upper()}"

    # Create the user
    user = User(
        full_name=req.full_name,
        email=req.email,
        phone=req.phone,
        business_name=req.business_name,
        password_hash=hash_password(req.password),
        points_balance=req.points_balance,
        referral_code=referral_code,
        status="ACTIVE",
    )
    db.add(user)
    await db.flush()

    # Create ledger entry for initial points if any
    reason = req.points_reason or "Initial points — admin created"
    if req.points_balance > 0:
        ledger = PointsLedger(
            user_id=user.id,
            points=req.points_balance,
            type="CREDIT",
            reason=reason,
        )
        db.add(ledger)

    # Audit log
    await log_admin_action(
        db=db,
        actor_id=current_user["id"],
        action=AuditActions.USER_CREATED,
        target_type="users",
        target_id=user.id,
        new_value={
            "full_name": user.full_name,
            "email": user.email,
            "phone": user.phone,
            "points_balance": user.points_balance,
            "created_by": "admin",
        },
    )

    # Welcome notification — in-app + email
    subject, html = email_service.welcome_email(user.full_name, user.referral_code)
    await notify_service.notify_user(
        db, background_tasks, user,
        title=f"Welcome to {settings.APP_NAME}! 🎉",
        body=f"Hi {user.full_name}, your account is ready. Start uploading bills to earn points!",
        ntype="WELCOME",
        email_subject=subject,
        email_html=html,
        push=False,  # fresh account has no FCM token yet
    )

    # Initial points credited notification
    if req.points_balance > 0:
        subject, html = email_service.points_credited_email(
            user.full_name, req.points_balance, user.points_balance, reason,
        )
        await notify_service.notify_user(
            db, background_tasks, user,
            title=f"+{req.points_balance} points credited 💰",
            body=f"{req.points_balance} welcome points have been added to your wallet.",
            ntype="POINTS_CREDITED",
            email_subject=subject,
            email_html=html,
            push=False,
        )

    return {
        "message": "User created successfully",
        "user": {
            "id": str(user.id),
            "full_name": user.full_name,
            "email": user.email,
            "phone": user.phone,
            "points_balance": user.points_balance,
            "status": user.status,
        },
    }


# ── Bulk User Import ───────────────────────────────────────────────

ALLOWED_UPLOAD_EXTENSIONS = {".xlsx", ".xls", ".csv", ".tsv"}


def _parse_import_file(file: UploadFile) -> list[dict]:
    """Parse an uploaded file (xlsx, xls, csv, tsv) into a list of dicts."""
    import pandas as pd
    from io import BytesIO

    ext = os.path.splitext(file.filename or "")[1].lower()
    if ext not in ALLOWED_UPLOAD_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file format '{ext}'. Allowed: {', '.join(sorted(ALLOWED_UPLOAD_EXTENSIONS))}",
        )

    content = file.file.read()
    file.file.seek(0)

    try:
        if ext == ".csv":
            df = pd.read_csv(BytesIO(content), dtype=str, keep_default_na=False)
        elif ext == ".tsv":
            df = pd.read_csv(BytesIO(content), sep="\t", dtype=str, keep_default_na=False)
        elif ext == ".xls":
            df = pd.read_excel(BytesIO(content), engine="xlrd", dtype=str, keep_default_na=False)
        else:  # .xlsx
            df = pd.read_excel(BytesIO(content), engine="openpyxl", dtype=str, keep_default_na=False)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Failed to parse file: {str(e)}")

    # Normalise column names: lowercase, strip, replace spaces/special chars with underscores
    df.columns = [
        col.strip().lower()
        .replace(" ", "_").replace("-", "_").replace(".", "_")
        .replace("(", "").replace(")", "")
        for col in df.columns
    ]

    # Map common column name variants to canonical names
    column_map = {}
    for col in df.columns:
        if col in ("email", "e_mail", "mail", "email_address", "email_id"):
            column_map[col] = "email"
        elif col in ("phone", "mobile", "contact", "phone_number", "mobile_number", "contact_number", "telephone"):
            column_map[col] = "phone"
        elif col in ("name", "full_name", "fullname", "customer_name", "client_name", "user_name", "username"):
            column_map[col] = "full_name"
        elif col in ("points", "points_balance", "balance", "point", "loyalty_points", "reward_points", "total_points"):
            column_map[col] = "points_balance"
        elif col in ("business", "business_name", "company", "company_name", "organization"):
            column_map[col] = "business_name"
        elif col in ("city", "town"):
            column_map[col] = "city"
        elif col in ("state", "province", "region"):
            column_map[col] = "state"
        elif col in ("pincode", "pin", "zip", "zipcode", "postal_code"):
            column_map[col] = "pincode"

    df.rename(columns=column_map, inplace=True)

    # Keep only recognised columns
    recognised = {"email", "phone", "full_name", "points_balance", "business_name", "city", "state", "pincode"}
    for col in list(df.columns):
        if col not in recognised:
            df.drop(columns=[col], inplace=True)

    if df.empty:
        raise HTTPException(status_code=400, detail="File contains no data rows")

    records = df.to_dict(orient="records")
    # Strip whitespace from all string values
    for row in records:
        for k, v in row.items():
            if isinstance(v, str):
                row[k] = v.strip()
    return records


def _generate_temp_password() -> str:
    """Generate a random temporary password (12 chars, alphanumeric + special)."""
    import secrets
    import string
    alphabet = string.ascii_letters + string.digits + "!@#$%&*"
    return "".join(secrets.choice(alphabet) for _ in range(12))


@router.post("/users/bulk-import", response_model=dict)
async def admin_bulk_import_users(
    file: UploadFile = File(...),
    current_user=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Import users from an uploaded file (xlsx, xls, csv, tsv).

    Expected columns (case-insensitive, various name variants accepted):
      - email (required if phone missing) — used for login
      - phone (required if email missing) — unique identifier
      - full_name / name (required)
      - points_balance / points (optional, default 0)
      - business_name / company (optional)
      - city, state, pincode (optional)

    New users are created with a temporary password.
    Existing users (matched by email or phone) get their points updated.
    A points ledger entry is created for each balance set/adjustment.
    """
    from app.core.security import hash_password
    from app.modules.admin.schemas import BulkImportResult

    records = _parse_import_file(file)

    created = 0
    updated = 0
    skipped = 0
    errors: list[dict] = []
    imported_users: list[dict] = []

    for i, row in enumerate(records):
        row_num = i + 2  # 1-indexed + header row
        try:
            email = row.get("email") or None
            phone = row.get("phone") or None
            full_name = row.get("full_name") or None
            points_str = row.get("points_balance") or "0"
            business_name = row.get("business_name") or None
            city = row.get("city") or None
            state = row.get("state") or None
            pincode = row.get("pincode") or None

            # Validate required fields
            if not full_name:
                errors.append({"row": row_num, "error": "Missing required field: full_name"})
                skipped += 1
                continue

            if not email and not phone:
                errors.append({"row": row_num, "error": "At least one of email or phone is required"})
                skipped += 1
                continue

            # Parse points
            try:
                points = int(float(points_str.replace(",", "").replace("₹", "").replace("$", "")))
            except (ValueError, AttributeError):
                points = 0

            # Look up existing user by email or phone
            existing_user = None
            if email:
                result = await db.execute(select(User).where(User.email == email))
                existing_user = result.scalar_one_or_none()
            if not existing_user and phone:
                result = await db.execute(select(User).where(User.phone == phone))
                existing_user = result.scalar_one_or_none()

            if existing_user:
                # Update existing user
                old_balance = existing_user.points_balance
                existing_user.full_name = full_name
                existing_user.points_balance = points
                if email:
                    existing_user.email = email
                if phone:
                    existing_user.phone = phone
                if business_name:
                    existing_user.business_name = business_name
                if city:
                    existing_user.city = city
                if state:
                    existing_user.state = state
                if pincode:
                    existing_user.pincode = pincode

                # Create ledger entry for the adjustment
                diff = points - old_balance
                if diff != 0:
                    ledger = PointsLedger(
                        user_id=existing_user.id,
                        points=abs(diff),
                        type="CREDIT" if diff > 0 else "DEBIT",
                        reason=f"Bulk import adjustment — {file.filename}",
                    )
                    db.add(ledger)

                imported_users.append({
                    "email": existing_user.email,
                    "full_name": existing_user.full_name,
                    "phone": existing_user.phone,
                    "points_balance": existing_user.points_balance,
                    "status": "updated",
                    "temp_password": None,
                })
                updated += 1
            else:
                # Create new user
                temp_password = _generate_temp_password()
                password_hash = hash_password(temp_password)

                new_user = User(
                    full_name=full_name,
                    email=email,
                    phone=phone or f"i-{uuid.uuid4().hex[:12]}",
                    business_name=business_name,
                    city=city,
                    state=state,
                    pincode=pincode,
                    points_balance=points,
                    password_hash=password_hash,
                    status="ACTIVE",
                )
                db.add(new_user)
                await db.flush()

                # Create ledger entry for initial balance
                if points > 0:
                    ledger = PointsLedger(
                        user_id=new_user.id,
                        points=points,
                        type="CREDIT",
                        reason=f"Initial balance — bulk import ({file.filename})",
                    )
                    db.add(ledger)

                imported_users.append({
                    "email": new_user.email,
                    "full_name": new_user.full_name,
                    "phone": new_user.phone,
                    "points_balance": new_user.points_balance,
                    "status": "created",
                    "temp_password": temp_password,
                })
                created += 1

        except Exception as e:
            errors.append({"row": row_num, "error": str(e)})
            skipped += 1

    # Audit log
    await log_admin_action(
        db=db,
        actor_id=current_user["id"],
        action=AuditActions.BULK_USER_IMPORT,
        new_value=_serialize_for_audit({
            "filename": file.filename,
            "total_rows": len(records),
            "created": created,
            "updated": updated,
            "skipped": skipped,
            "errors": len(errors),
        }),
    )

    return {
        "total_rows": len(records),
        "created": created,
        "updated": updated,
        "skipped": skipped,
        "errors": errors,
        "imported_users": imported_users,
    }


@router.get("/users/{user_id}/ledger")
async def admin_get_user_ledger(
    user_id: str,
    page: int = 1,
    limit: int = 20,
    current_user=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """View a user's full points ledger."""
    query = select(PointsLedger).where(PointsLedger.user_id == user_id).order_by(PointsLedger.created_at.desc())
    total = (await db.execute(select(func.count()).select_from(query.subquery()))).scalar() or 0
    offset = (page - 1) * limit
    result = await db.execute(query.offset(offset).limit(limit))
    entries = result.scalars().all()

    return {
        "items": [
            {
                "id": str(e.id),
                "points": e.points,
                "type": e.type,
                "reason": e.reason,
                "bill_id": str(e.bill_id) if e.bill_id else None,
                "created_at": e.created_at.isoformat() if e.created_at else None,
            }
            for e in entries
        ],
        "total": total,
        "page": page,
        "limit": limit,
    }


# ── Category Management ─────────────────────────────────────────────

@router.get("/categories")
async def admin_list_categories(
    current_user=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """List all categories."""
    result = await db.execute(select(ProductCategory).order_by(ProductCategory.display_order))
    categories = result.scalars().all()
    return [
        {"id": str(c.id), "name": c.name, "icon_url": c.icon_url, "display_order": c.display_order, "status": c.status}
        for c in categories
    ]


@router.post("/categories")
async def admin_create_category(
    req: CreateCategoryRequest,
    current_user=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Create a new product category."""
    existing = await db.execute(select(ProductCategory).where(ProductCategory.name == req.name))
    if existing.scalar_one_or_none():
        raise DuplicateError("Category already exists")

    cat = ProductCategory(name=req.name, icon_url=req.icon_url, display_order=req.display_order)
    db.add(cat)
    await db.flush()

    await log_admin_action(
        db=db, actor_id=current_user["id"], action=AuditActions.CATEGORY_CREATED,
        target_type="product_categories", target_id=cat.id,
        new_value={"name": cat.name, "display_order": cat.display_order},
    )

    return {"id": str(cat.id), "name": cat.name, "message": "Category created"}


@router.patch("/categories/{category_id}")
async def admin_update_category(
    category_id: str,
    req: CreateCategoryRequest,
    current_user=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Update a category."""
    cat = await db.get(ProductCategory, category_id)
    if not cat:
        raise NotFoundError("Category not found")
    old = {"name": cat.name, "display_order": cat.display_order}
    cat.name = req.name
    cat.icon_url = req.icon_url
    cat.display_order = req.display_order

    await log_admin_action(
        db=db, actor_id=current_user["id"], action=AuditActions.CATEGORY_UPDATED,
        target_type="product_categories", target_id=cat.id,
        old_value=old, new_value={"name": cat.name, "display_order": cat.display_order},
    )

    return {"id": str(cat.id), "name": cat.name, "message": "Category updated"}


@router.delete("/categories/{category_id}")
async def admin_delete_category(
    category_id: str,
    current_user=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Delete a category."""
    cat = await db.get(ProductCategory, category_id)
    if not cat:
        raise NotFoundError("Category not found")
    await db.delete(cat)

    await log_admin_action(
        db=db, actor_id=current_user["id"], action=AuditActions.CATEGORY_DELETED,
        target_type="product_categories", target_id=category_id,
    )

    return {"message": "Category deleted"}


# ── Product Management ──────────────────────────────────────────────

@router.get("/products")
async def admin_list_products(
    page: int = 1,
    limit: int = 20,
    current_user=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """List all products (admin view)."""
    query = select(Product).order_by(Product.created_at.desc())
    total = (await db.execute(select(func.count()).select_from(query.subquery()))).scalar() or 0
    offset = (page - 1) * limit
    result = await db.execute(query.offset(offset).limit(limit))
    products = result.scalars().all()

    items = []
    for p in products:
        # Get the primary image URL (or first image if no primary set)
        image_url = None
        img_query = select(ProductImage).where(
            ProductImage.product_id == p.id
        ).order_by(ProductImage.is_primary.desc(), ProductImage.sort_order.asc()).limit(1)
        img_result = await db.execute(img_query)
        img = img_result.scalar_one_or_none()
        if img:
            image_url = img.image_url

        items.append({
            "id": str(p.id),
            "name": p.name,
            "category_id": str(p.category_id),
            "points_price": p.points_price,
            "mrp": float(p.mrp) if p.mrp else None,
            "emoji": p.emoji,
            "description": p.description,
            "stock": p.stock,
            "status": p.status,
            "image_url": image_url,
            "created_at": p.created_at.isoformat() if p.created_at else None,
        })

    return {
        "items": items,
        "total": total,
        "page": page,
        "limit": limit,
    }


@router.post("/products")
async def admin_create_product(
    req: CreateProductRequest,
    current_user=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Create a new product."""
    product = Product(
        name=req.name,
        description=req.description,
        emoji=req.emoji,
        category_id=req.category_id,
        points_price=req.points_price,
        mrp=req.mrp,
        stock=req.stock,
        created_by_id=current_user["id"],
    )
    db.add(product)
    await db.flush()

    await log_admin_action(
        db=db, actor_id=current_user["id"], action=AuditActions.PRODUCT_CREATED,
        target_type="products", target_id=product.id,
        new_value={"name": product.name, "points_price": product.points_price, "stock": product.stock},
    )

    return {"id": str(product.id), "name": product.name, "message": "Product created"}


@router.patch("/products/{product_id}")
async def admin_update_product(
    product_id: str,
    req: UpdateProductRequest,
    current_user=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Update a product."""
    product = await db.get(Product, product_id)
    if not product:
        raise NotFoundError("Product not found")

    update_data = req.model_dump(exclude_none=True)
    old_data = {k: getattr(product, k) for k in update_data.keys() if hasattr(product, k)}
    for key, value in update_data.items():
        setattr(product, key, value)

    await log_admin_action(
        db=db, actor_id=current_user["id"], action=AuditActions.PRODUCT_UPDATED,
        target_type="products", target_id=product.id,
        old_value=_serialize_for_audit(old_data),
        new_value=_serialize_for_audit(update_data),
    )

    return {"id": str(product.id), "message": "Product updated"}


@router.delete("/products/{product_id}")
async def admin_delete_product(
    product_id: str,
    current_user=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Delete a product."""
    product = await db.get(Product, product_id)
    if not product:
        raise NotFoundError("Product not found")
    await db.delete(product)

    await log_admin_action(
        db=db, actor_id=current_user["id"], action=AuditActions.PRODUCT_DELETED,
        target_type="products", target_id=product_id,
    )

    return {"message": "Product deleted"}


@router.post("/products/{product_id}/images")
async def admin_upload_product_image(
    product_id: str,
    file: UploadFile = File(...),
    is_primary: bool = False,
    current_user=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Upload a product image."""
    product = await db.get(Product, product_id)
    if not product:
        raise NotFoundError("Product not found")

    image_url = await save_upload(file, subdirectory="products")

    # If this is the primary image, unset other primaries
    if is_primary:
        existing = await db.execute(
            select(ProductImage).where(ProductImage.product_id == product_id, ProductImage.is_primary == True)
        )
        for img in existing.scalars().all():
            img.is_primary = False

    # Get max sort order
    max_order = await db.execute(
        select(func.coalesce(func.max(ProductImage.sort_order), -1)).where(ProductImage.product_id == product_id)
    )
    next_order = (max_order.scalar() or -1) + 1

    image = ProductImage(
        product_id=product_id,
        image_url=image_url,
        is_primary=is_primary,
        sort_order=next_order,
    )
    db.add(image)
    await db.flush()

    return {"id": str(image.id), "image_url": image_url, "is_primary": is_primary}


# ── Offer Management ────────────────────────────────────────────────

@router.get("/offers")
async def admin_list_offers(
    current_user=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """List all offers."""
    result = await db.execute(select(Offer).order_by(Offer.created_at.desc()))
    offers = result.scalars().all()
    items = []
    for o in offers:
        items.append({
            "id": str(o.id),
            "product_id": str(o.product_id),
            "product_name": o.product.name if o.product else None,
            "offer_name": o.offer_name,
            "discount_type": o.discount_type,
            "discount_value": o.discount_value,
            "start_datetime": o.start_datetime.isoformat() if o.start_datetime else None,
            "end_datetime": o.end_datetime.isoformat() if o.end_datetime else None,
            "status": o.status,
            "image_url": o.image_url,
        })
    return items


@router.post("/offers")
async def admin_create_offer(
    req: CreateOfferRequest,
    current_user=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Create a new offer on a product."""
    product = await db.get(Product, req.product_id)
    if not product:
        raise NotFoundError("Product not found")

    offer = Offer(
        product_id=req.product_id,
        offer_name=req.offer_name,
        discount_type=req.discount_type,
        discount_value=req.discount_value,
        original_price=product.points_price,
        start_datetime=datetime.fromisoformat(req.start_datetime),
        end_datetime=datetime.fromisoformat(req.end_datetime),
        created_by_id=current_user["id"],
    )
    db.add(offer)
    await db.flush()

    await log_admin_action(
        db=db, actor_id=current_user["id"], action=AuditActions.OFFER_CREATED,
        target_type="offers", target_id=offer.id,
        new_value={"offer_name": offer.offer_name, "discount_type": offer.discount_type, "discount_value": offer.discount_value},
    )

    return {"id": str(offer.id), "message": "Offer created"}


@router.patch("/offers/{offer_id}")
async def admin_update_offer(
    offer_id: str,
    req: CreateOfferRequest,
    current_user=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Update an offer."""
    offer = await db.get(Offer, offer_id)
    if not offer:
        raise NotFoundError("Offer not found")
    old = {"offer_name": offer.offer_name, "discount_value": offer.discount_value}
    offer.offer_name = req.offer_name
    offer.discount_type = req.discount_type
    offer.discount_value = req.discount_value
    offer.start_datetime = datetime.fromisoformat(req.start_datetime)
    offer.end_datetime = datetime.fromisoformat(req.end_datetime)

    await log_admin_action(
        db=db, actor_id=current_user["id"], action=AuditActions.OFFER_UPDATED,
        target_type="offers", target_id=offer.id,
        old_value=old, new_value={"offer_name": offer.offer_name, "discount_value": offer.discount_value},
    )

    return {"message": "Offer updated"}


@router.post("/offers/{offer_id}/image")
async def admin_upload_offer_image(
    offer_id: str,
    file: UploadFile = File(...),
    current_user=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Upload an image for an offer."""
    offer = await db.get(Offer, offer_id)
    if not offer:
        raise NotFoundError("Offer not found")

    image_url = await save_upload(file, subdirectory="offers")

    # Delete old image file if it exists and is a local upload
    if offer.image_url and not offer.image_url.startswith("http"):
        old_path = Path(settings.UPLOAD_DIR) / offer.image_url.lstrip("/")
        if old_path.exists():
            old_path.unlink()

    offer.image_url = image_url
    await db.flush()

    await log_admin_action(
        db=db, actor_id=current_user["id"], action=AuditActions.OFFER_UPDATED,
        target_type="offers", target_id=offer.id,
        new_value={"image_url": image_url},
    )

    return {"id": str(offer.id), "image_url": image_url, "message": "Offer image uploaded"}


@router.delete("/offers/{offer_id}")
async def admin_delete_offer(
    offer_id: str,
    current_user=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Delete an offer."""
    offer = await db.get(Offer, offer_id)
    if not offer:
        raise NotFoundError("Offer not found")
    await db.delete(offer)

    await log_admin_action(
        db=db, actor_id=current_user["id"], action=AuditActions.OFFER_DELETED,
        target_type="offers", target_id=offer_id,
    )

    return {"message": "Offer deleted"}


# ── Redemption Management ───────────────────────────────────────────

def _get_product_image_url(product: Product | None) -> str | None:
    """Extract the primary (or first) image URL from a product's images."""
    if product and product.images:
        primary = next((img for img in product.images if img.is_primary), None)
        return primary.image_url if primary else product.images[0].image_url
    return None


@router.get("/redemptions")
async def admin_list_redemptions(
    status: str = None,
    page: int = 1,
    limit: int = 20,
    current_user=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """List all redemption orders."""
    query = select(Redemption)
    if status:
        query = query.where(Redemption.status == status)
    query = query.order_by(Redemption.created_at.desc())

    total = (await db.execute(select(func.count()).select_from(query.subquery()))).scalar() or 0
    offset = (page - 1) * limit
    result = await db.execute(query.offset(offset).limit(limit))
    redemptions = result.scalars().all()

    items = []
    for r in redemptions:
        user = await db.get(User, r.user_id)
        product = await db.get(Product, r.product_id)
        items.append({
            "id": str(r.id),
            "user_id": str(r.user_id),
            "user_name": user.full_name if user else None,
            "user_phone": user.phone if user else None,
            "product_id": str(r.product_id),
            "product_name": product.name if product else None,
            "product_emoji": product.emoji if product else None,
            "product_image_url": _get_product_image_url(product),
            "quantity": r.quantity,
            "points_used": r.points_used,
            "status": r.status,
            "delivery_address": r.delivery_address,
            "tracking_number": r.tracking_number,
            "courier_name": r.courier_name,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        })

    return {"items": items, "total": total, "page": page, "limit": limit}


@router.get("/redemptions/{redemption_id}")
async def admin_get_redemption(
    redemption_id: str,
    current_user=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Get full redemption order details."""
    r = await db.get(Redemption, redemption_id)
    if not r:
        raise NotFoundError("Redemption not found")
    user = await db.get(User, r.user_id)
    product = await db.get(Product, r.product_id)
    return {
        "id": str(r.id),
        "user_id": str(r.user_id),
        "user_name": user.full_name if user else None,
        "user_phone": user.phone if user else None,
        "product_id": str(r.product_id),
        "product_name": product.name if product else None,
        "product_emoji": product.emoji if product else None,
        "product_image_url": _get_product_image_url(product),
        "points_used": r.points_used,
        "status": r.status,
        "tracking_number": r.tracking_number,
        "courier_name": r.courier_name,
        "cancel_reason": r.cancel_reason,
        "delivery_address": r.delivery_address,
        "estimated_delivery": r.estimated_delivery,
        "created_at": r.created_at.isoformat() if r.created_at else None,
    }


@router.patch("/redemptions/{redemption_id}/status")
async def admin_update_redemption_status(
    redemption_id: str,
    req: UpdateRedemptionStatusRequest,
    current_user=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Update redemption order status (confirm/ship/deliver/cancel)."""
    r = await db.get(Redemption, redemption_id)
    if not r:
        raise NotFoundError("Redemption not found")

    old_status = r.status
    new_status = req.status.upper()
    r.status = new_status
    r.tracking_number = req.tracking_number
    r.courier_name = req.courier_name
    r.cancel_reason = req.cancel_reason
    r.updated_by_id = current_user["id"]

    # If cancelled, refund points
    if new_status == "CANCELLED" and old_status in ("PENDING", "CONFIRMED"):
        user = await db.get(User, r.user_id)
        if user:
            user.points_balance += r.points_used
            ledger = PointsLedger(
                user_id=user.id,
                redemption_id=r.id,
                points=r.points_used,
                type="CREDIT",
                reason="Refund — redemption cancelled",
            )
            db.add(ledger)

    await log_admin_action(
        db=db, actor_id=current_user["id"], action=AuditActions.REDEMPTION_STATUS_UPDATED,
        target_type="redemptions", target_id=r.id,
        old_value={"status": old_status}, new_value={"status": new_status},
    )

    # 🔔 Status changed → buzz the user's device with sound
    from app.utils.push import notify_user
    _status_copy = {
        "CONFIRMED": ("Order confirmed ✅", "Your order is confirmed and being packed."),
        "SHIPPED": ("Order shipped 🚚", f"Your order is on its way{f' via {r.courier_name}' if r.courier_name else ''}{f' — tracking: {r.tracking_number}' if r.tracking_number else ''}."),
        "DELIVERED": ("Order delivered 🎉", "Your order has been delivered. Enjoy!"),
        "CANCELLED": ("Order cancelled", f"Your order was cancelled{f': {r.cancel_reason}' if r.cancel_reason else ''}. {r.points_used} pts refunded to your wallet."),
    }
    _title, _body = _status_copy.get(new_status, ("Order update", f"Your order status is now {new_status}."))
    await notify_user(
        db, r.user_id, title=_title, body=_body,
        notif_type="order_update",
        data={"redemption_id": str(r.id), "status": new_status},
        reference_id=str(r.id),
    )

    return {"message": f"Status updated to {req.status}"}


# ── Support Ticket Management ───────────────────────────────────────

@router.get("/support/tickets")
async def admin_list_tickets(
    status: str = None,
    page: int = 1,
    limit: int = 20,
    current_user=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """List all support tickets."""
    query = select(SupportTicket)
    if status:
        query = query.where(SupportTicket.status == status)
    query = query.order_by(SupportTicket.created_at.desc())

    total = (await db.execute(select(func.count()).select_from(query.subquery()))).scalar() or 0
    offset = (page - 1) * limit
    result = await db.execute(query.offset(offset).limit(limit))
    tickets = result.scalars().all()

    items = []
    for t in tickets:
        user = await db.get(User, t.user_id)
        from datetime import datetime, timezone
        sla_hours = 48
        hours_open = 0
        if t.created_at:
            hours_open = (datetime.now(timezone.utc) - t.created_at).total_seconds() / 3600
        items.append({
            "id": str(t.id),
            "user_id": str(t.user_id),
            "user_name": user.full_name if user else None,
            "category": t.category,
            "subject": t.subject,
            "status": t.status,
            "created_at": t.created_at.isoformat() if t.created_at else None,
            "sla_breached": hours_open > sla_hours,
            "hours_open": round(hours_open, 1),
        })

    return {"items": items, "total": total, "page": page, "limit": limit}


@router.get("/support/tickets/{ticket_id}")
async def admin_get_ticket(
    ticket_id: str,
    current_user=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Get full ticket detail with messages."""
    ticket = await db.get(SupportTicket, ticket_id)
    if not ticket:
        raise NotFoundError("Ticket not found")

    return {
        "id": str(ticket.id),
        "user_id": str(ticket.user_id),
        "category": ticket.category,
        "subject": ticket.subject,
        "description": ticket.description,
        "status": ticket.status,
        "created_at": ticket.created_at.isoformat() if ticket.created_at else None,
        "messages": [
            {"id": str(m.id), "sender_type": m.sender_type, "message": m.message,
             "created_at": m.created_at.isoformat() if m.created_at else None}
            for m in (ticket.messages or [])
        ],
    }


@router.post("/support/tickets/{ticket_id}/messages")
async def admin_reply_ticket(
    ticket_id: str,
    req: dict,
    current_user=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Admin replies to a support ticket."""
    ticket = await db.get(SupportTicket, ticket_id)
    if not ticket:
        raise NotFoundError("Ticket not found")

    message = SupportTicketMessage(
        ticket_id=ticket.id, sender_type="ADMIN",
        sender_id=str(current_user["id"]), message=req.get("message", ""),
    )
    db.add(message)
    ticket.status = "IN_PROGRESS"
    await db.flush()

    # 🔔 Admin replied → buzz the user's device with sound
    from app.utils.push import notify_user
    await notify_user(
        db,
        ticket.user_id,
        title=f"Support reply: {ticket.subject}",
        body=(req.get("message", "") or "")[:160],
        notif_type="support_message",
        data={"ticket_id": str(ticket.id)},
        reference_id=str(ticket.id),
    )
    return {"message": "Reply sent"}


@router.patch("/support/tickets/{ticket_id}/status")
async def admin_update_ticket_status(
    ticket_id: str,
    req: dict,
    current_user=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Update ticket status."""
    ticket = await db.get(SupportTicket, ticket_id)
    if not ticket:
        raise NotFoundError("Ticket not found")
    ticket.status = req.get("status", ticket.status)

    await log_admin_action(
        db=db, actor_id=current_user["id"], action=AuditActions.TICKET_STATUS_UPDATED,
        target_type="support_tickets", target_id=ticket.id,
        new_value={"status": ticket.status},
    )

    return {"message": f"Status updated to {ticket.status}"}


@router.patch("/support/tickets/{ticket_id}/assign")
async def admin_assign_ticket(
    ticket_id: str,
    req: dict,
    current_user=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Assign ticket to an admin."""
    ticket = await db.get(SupportTicket, ticket_id)
    if not ticket:
        raise NotFoundError("Ticket not found")
    ticket.assigned_to_id = req.get("admin_id")
    return {"message": "Ticket assigned"}


# ── Points Rules ─────────────────────────────────────────────────────

@router.get("/points-rules")
async def admin_list_points_rules(
    current_user=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """List all points rules."""
    result = await db.execute(select(PointsRule).order_by(PointsRule.created_at.desc()))
    rules = result.scalars().all()
    return [
        {"id": str(r.id), "rule_name": r.rule_name, "rule_type": r.rule_type,
         "config": r.config, "is_active": r.is_active,
         "active_from": r.active_from.isoformat() if r.active_from else None,
         "active_to": r.active_to.isoformat() if r.active_to else None}
        for r in rules
    ]


@router.post("/points-rules")
async def admin_create_points_rule(
    req: CreatePointsRuleRequest,
    current_user=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Create a points rule."""
    rule = PointsRule(
        rule_name=req.rule_name, rule_type=req.rule_type, config=req.config,
        active_from=datetime.fromisoformat(req.active_from) if req.active_from else None,
        active_to=datetime.fromisoformat(req.active_to) if req.active_to else None,
        created_by_id=current_user["id"],
    )
    db.add(rule)
    await db.flush()

    await log_admin_action(
        db=db, actor_id=current_user["id"], action=AuditActions.POINTS_RULE_CREATED,
        target_type="points_rules", target_id=rule.id,
        new_value={"rule_name": rule.rule_name, "rule_type": rule.rule_type},
    )

    return {"id": str(rule.id), "message": "Points rule created"}


@router.patch("/points-rules/{rule_id}")
async def admin_update_points_rule(
    rule_id: str,
    req: CreatePointsRuleRequest,
    current_user=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Update a points rule."""
    rule = await db.get(PointsRule, rule_id)
    if not rule:
        raise NotFoundError("Points rule not found")
    rule.rule_name = req.rule_name
    rule.rule_type = req.rule_type
    rule.config = req.config

    await log_admin_action(
        db=db, actor_id=current_user["id"], action=AuditActions.POINTS_RULE_UPDATED,
        target_type="points_rules", target_id=rule.id,
    )

    return {"message": "Points rule updated"}


@router.delete("/points-rules/{rule_id}")
async def admin_delete_points_rule(
    rule_id: str,
    current_user=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Delete a points rule."""
    rule = await db.get(PointsRule, rule_id)
    if not rule:
        raise NotFoundError("Points rule not found")
    await db.delete(rule)

    await log_admin_action(
        db=db, actor_id=current_user["id"], action=AuditActions.POINTS_RULE_DELETED,
        target_type="points_rules", target_id=rule_id,
    )

    return {"message": "Points rule deleted"}


# ── Notifications ────────────────────────────────────────────────────

@router.patch("/me/fcm-token")
async def admin_update_fcm_token(
    req: dict,
    current_user=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Register the admin device push token (for audible admin-side push)."""
    admin = await db.get(Admin, current_user["id"])
    if not admin:
        raise NotFoundError("Admin not found")
    token = (req.get("fcm_token") or "").strip()
    if not token:
        raise HTTPException(status_code=400, detail="fcm_token is required")
    admin.fcm_token = token[:300]
    return {"message": "Admin push token updated"}


@router.post("/notifications/broadcast")
async def admin_broadcast_notification(
    req: BroadcastNotificationRequest,
    background_tasks: BackgroundTasks,
    current_user=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Broadcast a notification to all users — in-app record + app push."""
    from datetime import datetime, timezone as tz
    from app.core import push as push_service

    if req.segment == "all" or not req.segment:
        result = await db.execute(select(User.id, User.fcm_token))
        rows = result.all()
    else:
        rows = []

    now = datetime.now(tz.utc)
    push_count = 0
    for uid, fcm_token in rows:
        db.add(Notification(recipient_id=uid, title=req.title, body=req.body, type=req.type, sent_at=now))
        if fcm_token:
            background_tasks.add_task(
                push_service.send_push_async, fcm_token, req.title, req.body,
                {"type": req.type},
            )
            push_count += 1

    if not rows:
        db.add(Notification(title=req.title, body=req.body, type=req.type, sent_at=now))

    await log_admin_action(
        db=db, actor_id=current_user["id"], action=AuditActions.NOTIFICATION_BROADCAST,
        new_value={"title": req.title, "type": req.type, "segment": req.segment,
                   "recipients": len(rows), "pushed": push_count},
    )

    return {"message": f"Notification sent to {len(rows)} users ({push_count} push devices)"}


@router.post("/notifications/send-email")
async def admin_send_email(
    req: SendEmailRequest,
    background_tasks: BackgroundTasks,
    current_user=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Compose and send an email (or push) from the admin panel.

    Recipient precedence: to_user_id (registered user) > to > ADMIN_NOTIFY_EMAIL.
    Plain-text bodies are wrapped in the branded email template.
    """
    from app.core import push as push_service

    recipient_email = req.to
    recipient_user = None

    if req.to_user_id:
        recipient_user = await db.get(User, req.to_user_id)
        if not recipient_user:
            raise NotFoundError("User not found")
        recipient_email = recipient_user.email or recipient_email

    if not recipient_email:
        recipient_email = settings.ADMIN_NOTIFY_EMAIL

    if req.body.strip().startswith("<"):
        html = email_service.render_email(req.subject, req.subject, req.body)
    else:
        safe = req.body.replace("\n", "<br>")
        html = email_service.render_email(req.subject, req.subject, f"<p>{safe}</p>")

    background_tasks.add_task(
        email_service.send_email_async, recipient_email, req.subject, html, req.body,
    )

    pushed = False
    if req.send_push and recipient_user and recipient_user.fcm_token:
        background_tasks.add_task(
            push_service.send_push_async, recipient_user.fcm_token, req.subject, req.body,
        )
        pushed = True

    await log_admin_action(
        db=db, actor_id=current_user["id"], action=AuditActions.EMAIL_SENT,
        target_type="users" if recipient_user else None,
        target_id=recipient_user.id if recipient_user else None,
        new_value={"subject": req.subject, "to": recipient_email, "pushed": pushed},
    )

    return {"message": f"Email queued for {recipient_email}", "to": recipient_email, "pushed": pushed}


@router.get("/notifications/logs")
async def admin_notification_logs(
    page: int = 1, limit: int = 20,
    current_user=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """View notification send history."""
    query = select(Notification).order_by(Notification.sent_at.desc())
    total = (await db.execute(select(func.count()).select_from(query.subquery()))).scalar() or 0
    offset = (page - 1) * limit
    result = await db.execute(query.offset(offset).limit(limit))
    notifs = result.scalars().all()
    return {
        "items": [{"id": str(n.id), "title": n.title, "body": n.body, "type": n.type, "is_read": n.is_read,
                    "sent_at": n.sent_at.isoformat() if n.sent_at else None} for n in notifs],
        "total": total, "page": page, "limit": limit,
    }


# ── Reports ──────────────────────────────────────────────────────────

@router.get("/reports/bills")
async def admin_bills_report(
    from_date: str = None, to_date: str = None,
    current_user=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Bills report with aggregation."""
    total = (await db.execute(select(func.count(Bill.id)))).scalar() or 0
    approved = (await db.execute(select(func.count(Bill.id)).where(Bill.status == "APPROVED"))).scalar() or 0
    rejected = (await db.execute(select(func.count(Bill.id)).where(Bill.status == "REJECTED"))).scalar() or 0
    pending = (await db.execute(select(func.count(Bill.id)).where(Bill.status == "PENDING"))).scalar() or 0
    duplicate = (await db.execute(select(func.count(Bill.id)).where(Bill.status == "DUPLICATE"))).scalar() or 0
    total_amount = (await db.execute(select(func.coalesce(func.sum(Bill.purchase_amount), 0)))).scalar() or 0
    return {
        "total_bills": total, "approved": approved, "rejected": rejected,
        "pending": pending, "duplicate": duplicate,
        "total_amount": float(total_amount),
        "approval_rate": round((approved / total * 100), 2) if total > 0 else 0,
    }


@router.get("/reports/points")
async def admin_points_report(
    current_user=Depends(require_admin), db: AsyncSession = Depends(get_db),
):
    """Points issued vs redeemed report."""
    issued = (await db.execute(select(func.coalesce(func.sum(PointsLedger.points), 0)).where(PointsLedger.type == "CREDIT"))).scalar() or 0
    redeemed = (await db.execute(select(func.coalesce(func.sum(PointsLedger.points), 0)).where(PointsLedger.type == "DEBIT"))).scalar() or 0
    return {"points_issued": issued, "points_redeemed": redeemed, "outstanding_liability": issued - redeemed}


@router.get("/reports/redemptions")
async def admin_redemptions_report(
    current_user=Depends(require_admin), db: AsyncSession = Depends(get_db),
):
    """Redemptions report."""
    total = (await db.execute(select(func.count(Redemption.id)))).scalar() or 0
    total_points = (await db.execute(select(func.coalesce(func.sum(Redemption.points_used), 0)))).scalar() or 0
    return {"total_redemptions": total, "total_points_redeemed": total_points}


@router.get("/reports/users")
async def admin_users_report(
    current_user=Depends(require_admin), db: AsyncSession = Depends(get_db),
):
    """User activity report."""
    total = (await db.execute(select(func.count(User.id)))).scalar() or 0
    active = (await db.execute(select(func.count(User.id)).where(User.status == "ACTIVE"))).scalar() or 0
    banned = (await db.execute(select(func.count(User.id)).where(User.status == "BANNED"))).scalar() or 0
    return {"total_users": total, "active_users": active, "banned_users": banned}


@router.get("/reports/export/{report_type}")
async def admin_export_report(
    report_type: str,
    current_user=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Export a report as CSV."""
    import csv, io

    output = io.StringIO()
    writer = csv.writer(output)

    if report_type == "bills":
        writer.writerow(["ID", "User", "Invoice", "Amount", "Vendor", "Status", "Created"])
        result = await db.execute(select(Bill).order_by(Bill.created_at.desc()).limit(1000))
        bills = result.scalars().all()
        for b in bills:
            user = await db.get(User, b.user_id)
            writer.writerow([b.id, user.full_name if user else "", b.invoice_number, float(b.purchase_amount), b.vendor_name or "", b.status, b.created_at.isoformat() if b.created_at else ""])
    elif report_type == "users":
        writer.writerow(["ID", "Name", "Email", "Phone", "Points", "Status", "Created"])
        result = await db.execute(select(User).order_by(User.created_at.desc()).limit(1000))
        users = result.scalars().all()
        for u in users:
            writer.writerow([u.id, u.full_name, u.email or "", u.phone, u.points_balance, u.status, u.created_at.isoformat() if u.created_at else ""])
    elif report_type == "points":
        writer.writerow(["ID", "User", "Points", "Type", "Reason", "Created"])
        result = await db.execute(select(PointsLedger).order_by(PointsLedger.created_at.desc()).limit(1000))
        entries = result.scalars().all()
        for e in entries:
            user = await db.get(User, e.user_id)
            writer.writerow([e.id, user.full_name if user else "", e.points, e.type, e.reason or "", e.created_at.isoformat() if e.created_at else ""])
    else:
        raise HTTPException(status_code=400, detail=f"Unknown report type: {report_type}. Supported: bills, users, points")

    from fastapi.responses import StreamingResponse
    output.seek(0)
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={report_type}_report.csv"},
    )


# ── Admin Account Management ────────────────────────────────────────

@router.get("/admins")
async def admin_list_admins(
    current_user=Depends(require_super_admin), db: AsyncSession = Depends(get_db),
):
    """List all admin accounts (super admin only)."""
    result = await db.execute(select(Admin).order_by(Admin.created_at.desc()))
    admins = result.scalars().all()
    return [{"id": str(a.id), "name": a.name, "email": a.email, "role": a.role, "status": a.status} for a in admins]


@router.post("/admins")
async def admin_create_admin(
    req: CreateAdminRequest,
    current_user=Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
):
    """Create a new admin account (super admin only)."""
    existing = await db.execute(select(Admin).where(Admin.email == req.email))
    if existing.scalar_one_or_none():
        raise DuplicateError("Admin with this email already exists")
    admin = Admin(name=req.name, email=req.email, password_hash=hash_password(req.password),
                  role=req.role.upper(), created_by_id=current_user["id"])
    db.add(admin)
    await db.flush()

    await log_admin_action(
        db=db, actor_id=current_user["id"], action=AuditActions.ADMIN_CREATED,
        target_type="admins", target_id=admin.id,
        new_value={"name": admin.name, "email": admin.email, "role": admin.role},
    )

    return {"id": str(admin.id), "message": "Admin created"}
