"""Catalog endpoints — categories, products, and offers."""

import time
from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import select, func, and_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.config import settings
from app.core.exceptions import NotFoundError
from app.db.session import get_db
from app.models.product import Product, ProductCategory, Offer

router = APIRouter(prefix="/catalog", tags=["Catalog"])

# Catalog data is read-heavy and changes rarely. A short per-instance TTL cache
# removes most database round trips on warm serverless instances.
_CACHE_MAX_ENTRIES = 256
_cache: dict[tuple, tuple[float, object]] = {}


def _cache_get(key: tuple):
    entry = _cache.get(key)
    if entry is None:
        return None
    if entry[0] <= time.monotonic():
        _cache.pop(key, None)
        return None
    return entry[1]


def _cache_set(key: tuple, value: object) -> None:
    if len(_cache) >= _CACHE_MAX_ENTRIES:
        now = time.monotonic()
        for stale_key in [k for k, v in _cache.items() if v[0] <= now]:
            _cache.pop(stale_key, None)
        while len(_cache) >= _CACHE_MAX_ENTRIES:
            _cache.pop(next(iter(_cache)))
    _cache[key] = (time.monotonic() + settings.CATALOG_CACHE_TTL_SECONDS, value)


def _set_cache_headers(response: Response) -> None:
    """Allow Vercel's edge cache (and clients) to serve catalog responses."""
    ttl = settings.CATALOG_CACHE_TTL_SECONDS
    response.headers["Cache-Control"] = (
        f"public, max-age={ttl}, s-maxage={ttl}, "
        f"stale-while-revalidate={ttl * 5}"
    )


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
async def list_categories(
    response: Response,
    db: AsyncSession = Depends(get_db),
):
    """List all active product categories."""
    _set_cache_headers(response)
    cache_key = ("categories",)
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached

    result = await db.execute(
        select(ProductCategory)
        .where(ProductCategory.status == "ACTIVE")
        .order_by(ProductCategory.display_order)
    )
    categories = result.scalars().all()
    items = [
        {
            "id": str(c.id),
            "name": c.name,
            "icon_url": c.icon_url,
            "display_order": c.display_order,
            "status": c.status,
        }
        for c in categories
    ]
    _cache_set(cache_key, items)
    return items


@router.get("/products")
async def list_products(
    response: Response,
    category_id: UUID | None = Query(None),
    search: str | None = Query(None, max_length=100),
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
):
    """List products with optional filters."""
    _set_cache_headers(response)
    cache_key = (
        "products",
        str(category_id) if category_id else None,
        search,
        page,
        limit,
    )
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached

    filters = [Product.status == "ACTIVE"]

    if category_id:
        filters.append(Product.category_id == category_id)

    if search:
        search_term = f"%{search}%"
        filters.append(
            Product.name.ilike(search_term) | Product.description.ilike(search_term)
        )

    query = (
        select(Product)
        .where(*filters)
        .options(
            joinedload(Product.category),
            joinedload(Product.images),
            joinedload(Product.offers),
        )
        .order_by(Product.created_at.desc())
    )

    offset = (page - 1) * limit
    # Fetch the page, its relations, and the total row count in one round trip.
    result = await db.execute(
        query.add_columns(
            func.count().over().label("total_count")
        )
        .offset(offset)
        .limit(limit)
    )
    rows = result.unique().all()
    products = [row[0] for row in rows]
    total = rows[0][1] if rows else 0

    # A page beyond the end has no rows to carry the window count.
    if not rows and page > 1:
        total = await db.scalar(
            select(func.count()).select_from(Product).where(*filters)
        ) or 0

    payload = {
        "items": [_product_to_dict(p) for p in products],
        "total": total,
        "page": page,
        "limit": limit,
        "total_pages": (total + limit - 1) // limit if limit > 0 else 0,
    }
    _cache_set(cache_key, payload)
    return payload



@router.get("/offers")
async def list_active_offers(
    response: Response,
    db: AsyncSession = Depends(get_db),
):
    """List all active offers/deals. Each offer includes the related product info."""
    _set_cache_headers(response)
    cache_key = ("offers",)
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached

    now = datetime.now(timezone.utc)
    result = await db.execute(
        select(Offer)
        .options(joinedload(Offer.product).joinedload(Product.category))
        .where(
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
        product = offer.product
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
            "product": {
                "id": str(product.id),
                "name": product.name,
                "description": product.description,
                "emoji": product.emoji,
                "points_price": product.points_price,
                "category_name": product.category.name if product.category else None,
            },
        })

    payload = {
        "items": items,
        "total": len(items),
    }
    _cache_set(cache_key, payload)
    return payload


@router.get("/offers/featured")
async def list_featured_offers(
    response: Response,
    db: AsyncSession = Depends(get_db),
):
    """Return up to 4 featured/active offers for the home screen banner."""
    _set_cache_headers(response)
    cache_key = ("offers", "featured")
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached

    now = datetime.now(timezone.utc)
    result = await db.execute(
        select(Offer)
        .options(joinedload(Offer.product))
        .where(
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
        product = offer.product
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
        })

    payload = {"items": items, "total": len(items)}
    _cache_set(cache_key, payload)
    return payload


@router.get("/products/{product_id}")
async def get_product(
    product_id: str,
    response: Response,
    db: AsyncSession = Depends(get_db),
):
    """Get a single product's full details."""
    _set_cache_headers(response)
    cache_key = ("product", product_id)
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached

    result = await db.execute(
        select(Product)
        .options(
            joinedload(Product.category),
            joinedload(Product.images),
            joinedload(Product.offers),
        )
        .where(Product.id == product_id)
    )
    product = result.unique().scalar_one_or_none()
    if not product:
        raise NotFoundError("Product not found")

    payload = _product_to_dict(product)
    _cache_set(cache_key, payload)
    return payload
