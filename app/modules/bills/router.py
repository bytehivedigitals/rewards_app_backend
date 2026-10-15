"""Bill upload, duplicate detection, and tracking endpoints."""

import re
from fastapi import APIRouter, Depends, UploadFile, File
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import DuplicateError, NotFoundError
from app.db.session import get_db
from app.dependencies import get_current_user
from app.models.user import User
from app.models.bill import Bill
from app.models.points_ledger import PointsLedger
from app.modules.bills.schemas import BillUploadRequest, DuplicateCheckResponse

router = APIRouter(prefix="/bills", tags=["Bills"])


def normalize_invoice(invoice: str) -> str:
    """Normalize invoice number for duplicate detection."""
    normalized = invoice.strip().upper()
    normalized = re.sub(r"[-/#._\s]", "", normalized)
    return normalized


@router.get("/check-invoice/{invoice_number}")
async def check_invoice_duplicate(
    invoice_number: str,
    current_user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Pre-upload duplicate check for invoice number."""
    normalized = normalize_invoice(invoice_number)
    result = await db.execute(
        select(Bill).where(Bill.invoice_number_normalized == normalized)
    )
    existing = result.scalar_one_or_none()

    if existing:
        return DuplicateCheckResponse(
            is_duplicate=True,
            submitted_by_self=str(existing.user_id) == current_user["id"],
            submitted_at=existing.created_at.isoformat() if existing.created_at else None,
        )
    return DuplicateCheckResponse(is_duplicate=False)


@router.post("/upload-image")
async def upload_bill_image(
    file: UploadFile = File(...),
    current_user=Depends(get_current_user),
):
    """Upload a bill receipt image and get its URL."""
    from app.utils.storage import save_upload
    image_url = await save_upload(file, subdirectory="bills")
    return {"image_url": image_url}
@router.post("/upload")
async def upload_bill(
    req: BillUploadRequest,
    current_user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Upload a new bill."""
    # Verify the user exists in the database before inserting the bill
    user_result = await db.execute(select(User).where(User.id == current_user["id"]))
    if not user_result.scalar_one_or_none():
        raise NotFoundError("User account not found. Please contact support.")

    normalized = normalize_invoice(req.invoice_number)

    # Check duplicate
    result = await db.execute(
        select(Bill).where(Bill.invoice_number_normalized == normalized)
    )
    if result.scalar_one_or_none():
        raise DuplicateError("This invoice number has already been submitted")

    from datetime import date
    purchase_date = date.fromisoformat(req.purchase_date)

    user_id = current_user["id"]
    if current_user.get("role") in ("ADMIN", "SUPER_ADMIN", "MANAGER") and req.user_id:
        try:
            import uuid
            user_id = uuid.UUID(req.user_id)
            # Verify user exists
            user_exists = await db.execute(select(User).where(User.id == user_id))
            if not user_exists.scalar_one_or_none():
                raise NotFoundError("Contractor user not found")
        except ValueError:
            from fastapi import HTTPException
            raise HTTPException(status_code=400, detail="Invalid user_id format")

    bill = Bill(
        user_id=user_id,
        invoice_number=req.invoice_number,
        invoice_number_normalized=normalized,
        purchase_amount=req.purchase_amount,
        vendor_name=req.vendor_name,
        purchase_date=purchase_date,
        category=req.category,
        file_url=req.file_url,
        file_type=req.file_type,
        status="PENDING",
    )
    db.add(bill)
    await db.flush()

    # 🔔 New bill → buzz every admin device with sound
    from app.utils.push import notify_admins
    await notify_admins(
        db,
        title="New bill uploaded",
        body=f"Invoice {req.invoice_number} — ₹{req.purchase_amount}",
        notif_type="admin_bill",
        data={"bill_id": str(bill.id)},
    )

    return {
        "id": str(bill.id),
        "status": bill.status,
        "message": "Bill submitted! Your bill is under review. Points will be credited after admin approval.",
    }


@router.get("/")
async def list_my_bills(
    page: int = 1,
    limit: int = 20,
    status: str = None,
    current_user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """List the current user's bills with optional status filter and pagination."""
    query = select(Bill).where(Bill.user_id == current_user["id"])
    if status:
        query = query.where(Bill.status == status)
    query = query.order_by(Bill.created_at.desc())

    # Count total
    count_query = select(func.count()).select_from(query.subquery())
    total_result = await db.execute(count_query)
    total = total_result.scalar() or 0

    offset = (page - 1) * limit
    result = await db.execute(query.offset(offset).limit(limit))
    bills = result.scalars().all()

    return {
        "items": [
            {
                "id": str(b.id),
                "invoice_number": b.invoice_number,
                "purchase_amount": float(b.purchase_amount),
                "vendor_name": b.vendor_name,
                "purchase_date": b.purchase_date.isoformat() if b.purchase_date else None,
                "category": b.category,
                "file_url": b.file_url,
                "status": b.status,
                "rejection_reason": b.rejection_reason,
                "points_credited": b.points_credited,
                "created_at": b.created_at.isoformat() if b.created_at else None,
            }
            for b in bills
        ],
        "total": total,
        "page": page,
        "limit": limit,
        "total_pages": (total + limit - 1) // limit if limit > 0 else 0,
    }


@router.get("/{bill_id}")
async def get_bill_detail(
    bill_id: str,
    current_user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get a specific bill's details."""
    result = await db.execute(
        select(Bill).where(Bill.id == bill_id, Bill.user_id == current_user["id"])
    )
    bill = result.scalar_one_or_none()
    if not bill:
        raise NotFoundError("Bill not found")

    return {
        "id": str(bill.id),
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
        "updated_at": bill.updated_at.isoformat() if bill.updated_at else None,
    }
