"""Catalog endpoints — categories, products, and offers."""

from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select, func, and_
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.db.session import get_db
from app.dependencies import get_optional_current_user
from app.models.product import Product, ProductCategory, Offer, ProductImage

router = APIRouter(prefix="/catalog", tags=["Catalog"])


def _product_to_dict(product: Product) -> dict:
    """Convert a Product ORM object to a response dict."""
    now = datetime.now(timezone.utc)

    # Find active offer
    active_offer = None
    for offer in product.offers or []:
        if (offer.status == "ACTIVE"
                and offer.start_datetime <= now
                and offer.end_datetime >= now):
            active_offer = {
                "id": str(offer.id),
                "offer_name": offer.offer_name,
                "discount_type": offer.discount_type,
                "discount_value": offer.discount_value,
                "end_datetime": offer.end_datetime.isoformat() if offer.end_datetime else None,
                "image_url": offer.image_url,
            }
            break

    # Apply offer to price
    effective_price = product.points_price
    if active_offer and active_offer["discount_type"] == "POINTS_REDUCTION":
        effective_price = product.points_price - active_offer["discount_value"]

    return {
        "id": str(product.id),
        "name": product.name,
        "description": product.description,
        "emoji": product.emoji,
        "category_id": str(product.category_id),
        "category_name": product.category.name if product.category else None,
        "points_price": product.points_price,
        "effective_points_price": max(effective_price, 0),
        "mrp": float(product.mrp) if product.mrp else None,
        "stock": product.stock,
        "status": product.status,
        "images": [
            {
                "id": str(img.id),
                "image_url": img.image_url,
                "is_primary": img.is_primary,
            }
            for img in (product.images or [])
        ],
        "active_offer": active_offer,
        "created_at": product.created_at.isoformat() if product.created_at else None,
    }


@router.get("/categories")
async def list_categories(db: AsyncSession = Depends(get_db)):
    """List all active product categories."""
    result = await db.execute(
        select(ProductCategory)
        .where(ProductCategory.status == "ACTIVE")
        .order_by(ProductCategory.display_order)
    )
    categories = result.scalars().all()
    return [
        {
            "id": str(c.id),
            "name": c.name,
            "icon_url": c.icon_url,
            "display_order": c.display_order,
            "status": c.status,
        }
        for c in categories
    ]


@router.get("/products")
async def list_products(
    category_id: UUID | None = Query(None),
    search: str | None = Query(None, max_length=100),
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
):
    """List products with optional filters."""
    query = select(Product).where(Product.status == "ACTIVE")

    if category_id:
        query = query.where(Product.category_id == category_id)

    if search:
        search_term = f"%{search}%"
        query = query.where(
            Product.name.ilike(search_term) | Product.description.ilike(search_term)
        )

    query = query.order_by(Product.created_at.desc())

    # Count
    count_query = select(func.count()).select_from(query.subquery())
    total_result = await db.execute(count_query)
    total = total_result.scalar() or 0

    offset = (page - 1) * limit
    result = await db.execute(query.offset(offset).limit(limit))
    products = result.scalars().all()

    return {
        "items": [_product_to_dict(p) for p in products],
        "total": total,
        "page": page,
        "limit": limit,
        "total_pages": (total + limit - 1) // limit if limit > 0 else 0,
    }



@router.get("/offers")
async def list_active_offers(
    db: AsyncSession = Depends(get_db),
):
    """List all active offers/deals. Each offer includes the related product info."""
    now = datetime.now(timezone.utc)
    result = await db.execute(
        select(Offer).where(
            and_(
                Offer.status == "ACTIVE",
                Offer.start_datetime <= now,
                Offer.end_datetime >= now,
            )
        ).order_by(Offer.created_at.desc())
    )
    offers = result.scalars().all()

    items = []
    for offer in offers:
        product = await db.get(Product, offer.product_id)
        if not product or product.status != "ACTIVE":
            continue
        items.append({
            "id": str(offer.id),
            "offer_name": offer.offer_name,
            "discount_type": offer.discount_type,
            "discount_value": offer.discount_value,
            "original_price": offer.original_price,
            "effective_price": max(offer.original_price - offer.discount_value, 0) if offer.discount_type == "POINTS_REDUCTION" else offer.original_price,
            "image_url": offer.image_url,
            "start_datetime": offer.start_datetime.isoformat() if offer.start_datetime else None,
            "end_datetime": offer.end_datetime.isoformat() if offer.end_datetime else None,
            "status": offer.status,
            "image_url": offer.image_url,
            "product": {
                "id": str(product.id),
                "name": product.name,
                "description": product.description,
                "emoji": product.emoji,
                "points_price": product.points_price,
                "category_name": product.category.name if product.category else None,
            },
        })

    return {
        "items": items,
        "total": len(items),
    }


@router.get("/offers/featured")
async def list_featured_offers(
    db: AsyncSession = Depends(get_db),
):
    """Return up to 4 featured/active offers for the home screen banner."""
    now = datetime.now(timezone.utc)
    result = await db.execute(
        select(Offer).where(
            and_(
                Offer.status == "ACTIVE",
                Offer.start_datetime <= now,
                Offer.end_datetime >= now,
            )
        ).order_by(Offer.created_at.desc()).limit(4)
    )
    offers = result.scalars().all()

    items = []
    for offer in offers:
        product = await db.get(Product, offer.product_id)
        if not product or product.status != "ACTIVE":
            continue
        items.append({
            "id": str(offer.id),
            "title": offer.offer_name,
            "subtitle": f"{offer.discount_value} pts off • {product.name}" if offer.discount_type == "POINTS_REDUCTION" else offer.offer_name,
            "emoji": product.emoji or "🎉",
            "image_url": offer.image_url,
            "valid_until": offer.end_datetime.strftime("%Y-%m-%d") if offer.end_datetime else None,
            "product_id": str(product.id),
            "image_url": offer.image_url,
        })

    return {"items": items, "total": len(items)}


@router.get("/products/{product_id}")
async def get_product(
    product_id: str,
    db: AsyncSession = Depends(get_db),
):
    """Get a single product's full details."""
    result = await db.execute(select(Product).where(Product.id == product_id))
    product = result.scalar_one_or_none()
    if not product:
        raise NotFoundError("Product not found")
    return _product_to_dict(product)
