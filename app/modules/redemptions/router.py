"""Redemption endpoints — create, list, track orders."""

from datetime import datetime, timezone, timedelta
from fastapi import APIRouter, BackgroundTasks, Depends
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import email as email_service
from app.core import notify as notify_service
from app.core.exceptions import NotFoundError, InsufficientPointsError, OutOfStockError
from app.db.session import get_db
from app.dependencies import get_current_user
from app.models.user import User
from app.models.product import Product
from app.models.redemption import Redemption
from app.models.points_ledger import PointsLedger
from app.modules.redemptions.schemas import CreateRedemptionRequest

router = APIRouter(prefix="/redemptions", tags=["Redemptions"])


def get_product_image_url(product: Product) -> str | None:
    """Extract the primary (or first) image URL from a product's images."""
    if product.images:
        primary = next((img for img in product.images if img.is_primary), None)
        return primary.image_url if primary else product.images[0].image_url
    return None


@router.post("/")
async def create_redemption(
    req: CreateRedemptionRequest,
    background_tasks: BackgroundTasks,
    current_user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Create a new redemption order with atomic points deduction."""
    # Fetch user and product
    user_result = await db.execute(select(User).where(User.id == current_user["id"]))
    user = user_result.scalar_one_or_none()
    if not user:
        raise NotFoundError("User not found")

    product_result = await db.execute(select(Product).where(Product.id == req.product_id))
    product = product_result.scalar_one_or_none()
    if not product:
        raise NotFoundError("Product not found")

    # Validate stock
    if product.stock < req.quantity:
        raise OutOfStockError(f"Only {product.stock} units available")

    total_points = product.points_price * req.quantity

    # Validate balance
    if user.points_balance < total_points:
        raise InsufficientPointsError(
            f"Insufficient points. You have {user.points_balance}, need {total_points}"
        )

    # Atomic points deduction
    user.points_balance -= total_points
    product.stock -= req.quantity

    # Create redemption order
    estimated = (datetime.now(timezone.utc) + timedelta(days=7)).strftime("%Y-%m-%d")
    redemption = Redemption(
        user_id=user.id,
        product_id=product.id,
        quantity=req.quantity,
        points_used=total_points,
        status="PENDING",
        delivery_address=req.delivery_address,
        estimated_delivery=estimated,
    )
    db.add(redemption)
    await db.flush()

    # Create ledger entry
    ledger = PointsLedger(
        user_id=user.id,
        redemption_id=redemption.id,
        points=total_points,
        type="DEBIT",
        reason=f"Redeemed: {product.name} x{req.quantity}",
    )
    db.add(ledger)

    await db.flush()

    # 🔔 New order → buzz every admin device with sound
    from app.utils.push import notify_admins
    await notify_admins(
        db,
        title="New redemption order",
        body=f"{product.name} x{req.quantity} — {total_points} pts",
        notif_type="admin_order",
        data={"redemption_id": str(redemption.id)},
    )

    # Notify user — in-app + email + push
    subject, html = email_service.redemption_email(
        user.full_name, product.name, req.quantity, total_points,
        user.points_balance, estimated,
    )
    await notify_service.notify_user(
        db, background_tasks, user,
        title=f"Redemption confirmed — {product.name}",
        body=f"Your order for {product.name} × {req.quantity} is confirmed. {total_points:,} points used. Estimated delivery: {estimated}.",
        ntype="REDEMPTION",
        reference_id=str(redemption.id),
        email_subject=subject,
        email_html=html,
    )

    # Admin alert — new redemption order
    await notify_service.notify_admin_email(
        background_tasks,
        subject=f"Redemption order — {product.name} ({total_points:,} pts)",
        html=email_service.render_email(
            "Redemption order",
            "New redemption placed 🎁",
            f"<p>A contractor has placed a new redemption order.</p>"
            f"<p style=\"background:#f3f4f6;padding:16px;border-radius:8px;\">"
            f"<strong>User:</strong> {user.full_name} ({user.phone})<br>"
            f"<strong>Product:</strong> {product.name} × {req.quantity}<br>"
            f"<strong>Points used:</strong> {total_points:,}<br>"
            f"<strong>Order ID:</strong> {redemption.id}</p>",
        ),
    )

    return {
        "id": str(redemption.id),
        "product_id": str(product.id),
        "product_name": product.name,
        "product_emoji": product.emoji,
        "product_image_url": get_product_image_url(product),
        "quantity": req.quantity,
        "points_used": total_points,
        "status": redemption.status,
        "delivery_address": req.delivery_address,
        "estimated_delivery": estimated,
        "created_at": redemption.created_at.isoformat() if redemption.created_at else None,
    }


@router.get("/")
async def list_my_redemptions(
    page: int = 1,
    limit: int = 20,
    status: str = None,
    current_user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """List the current user's redemption orders."""
    query = select(Redemption).where(Redemption.user_id == current_user["id"])
    if status:
        query = query.where(Redemption.status == status)
    query = query.order_by(Redemption.created_at.desc())

    count_query = select(func.count()).select_from(query.subquery())
    total_result = await db.execute(count_query)
    total = total_result.scalar() or 0

    offset = (page - 1) * limit
    result = await db.execute(query.offset(offset).limit(limit))
    redemptions = result.scalars().all()

    items = []
    for r in redemptions:
        product = await db.get(Product, r.product_id)
        items.append({
            "id": str(r.id),
            "product_id": str(r.product_id),
            "product_name": product.name if product else None,
            "product_emoji": product.emoji if product else None,
            "product_image_url": get_product_image_url(product) if product else None,
            "quantity": r.quantity,
            "points_used": r.points_used,
            "status": r.status,
            "tracking_number": r.tracking_number,
            "courier_name": r.courier_name,
            "estimated_delivery": r.estimated_delivery,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        })

    return {
        "items": items,
        "total": total,
        "page": page,
        "limit": limit,
        "total_pages": (total + limit - 1) // limit if limit > 0 else 0,
    }


@router.get("/{redemption_id}")
async def get_redemption_detail(
    redemption_id: str,
    current_user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get a specific redemption order."""
    result = await db.execute(
        select(Redemption).where(Redemption.id == redemption_id, Redemption.user_id == current_user["id"])
    )
    r = result.scalar_one_or_none()
    if not r:
        raise NotFoundError("Redemption not found")

    product = await db.get(Product, r.product_id)

    return {
        "id": str(r.id),
        "product_id": str(r.product_id),
        "product_name": product.name if product else None,
        "product_emoji": product.emoji if product else None,
        "product_image_url": get_product_image_url(product) if product else None,
        "quantity": r.quantity,
        "points_used": r.points_used,
        "status": r.status,
        "tracking_number": r.tracking_number,
        "courier_name": r.courier_name,
        "cancel_reason": r.cancel_reason,
        "delivery_address": r.delivery_address,
        "estimated_delivery": r.estimated_delivery,
        "created_at": r.created_at.isoformat() if r.created_at else None,
    }


@router.post("/{redemption_id}/cancel")
async def cancel_redemption(
    redemption_id: str,
    background_tasks: BackgroundTasks,
    current_user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Cancel a pending redemption (refunds points)."""
    result = await db.execute(
        select(Redemption).where(Redemption.id == redemption_id, Redemption.user_id == current_user["id"])
    )
    r = result.scalar_one_or_none()
    if not r:
        raise NotFoundError("Redemption not found")

    if r.status != "PENDING":
        raise ValueError("Only pending orders can be cancelled")

    r.status = "CANCELLED"
    r.cancel_reason = "Cancelled by user"

    # Refund points
    user_result = await db.execute(select(User).where(User.id == current_user["id"]))
    user = user_result.scalar_one_or_none()
    product = await db.get(Product, r.product_id)
    if user:
        user.points_balance += r.points_used

        ledger = PointsLedger(
            user_id=user.id,
            redemption_id=r.id,
            points=r.points_used,
            type="CREDIT",
            reason=f"Refund for cancelled redemption",
        )
        db.add(ledger)

        # Notify user of refund — in-app + email + push
        product_name = product.name if product else "your order"
        subject, html = email_service.redemption_cancelled_email(
            user.full_name, product_name, r.points_used,
        )
        await notify_service.notify_user(
            db, background_tasks, user,
            title="Order cancelled — points refunded",
            body=f"Your order for {product_name} was cancelled. {r.points_used:,} points have been refunded to your wallet.",
            ntype="REDEMPTION_CANCELLED",
            reference_id=str(r.id),
            email_subject=subject,
            email_html=html,
        )

    # Restore stock
    if product:
        product.stock += r.quantity

    return {"message": "Redemption cancelled", "points_refunded": r.points_used}
