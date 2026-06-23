"""FAQ endpoints — public read + admin CRUD."""

from fastapi import APIRouter, Depends
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.core.permissions import require_admin
from app.db.session import get_db
from app.dependencies import get_current_user
from app.models.faq import FAQItem
from app.modules.faq.schemas import FAQItemCreate, FAQItemUpdate
from app.core.audit import log_admin_action

router = APIRouter(prefix="/faq", tags=["FAQ"])


# ── Public endpoints ────────────────────────────────────────────────

@router.get("/")
async def list_faqs(
    category: str = None,
    db: AsyncSession = Depends(get_db),
):
    """List all active FAQs, optionally filtered by category."""
    query = select(FAQItem).where(FAQItem.is_active == True)
    if category:
        query = query.where(FAQItem.category == category)
    query = query.order_by(FAQItem.display_order, FAQItem.created_at)

    result = await db.execute(query)
    items = result.scalars().all()

    return [
        {
            "id": str(item.id),
            "question": item.question,
            "answer": item.answer,
            "category": item.category,
            "display_order": item.display_order,
        }
        for item in items
    ]


@router.get("/categories")
async def list_faq_categories(
    db: AsyncSession = Depends(get_db),
):
    """List distinct FAQ categories with counts."""
    result = await db.execute(
        select(FAQItem.category, func.count(FAQItem.id).label("count"))
        .where(FAQItem.is_active == True)
        .group_by(FAQItem.category)
        .order_by(FAQItem.category)
    )
    rows = result.all()
    return [{"category": row[0], "count": row[1]} for row in rows]


# ── Admin endpoints ─────────────────────────────────────────────────

@router.get("/admin/all")
async def admin_list_all_faqs(
    page: int = 1,
    limit: int = 50,
    current_user=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """List all FAQs (including inactive) — admin only."""
    query = select(FAQItem).order_by(FAQItem.display_order, FAQItem.created_at)
    total = (await db.execute(select(func.count()).select_from(query.subquery()))).scalar() or 0
    offset = (page - 1) * limit
    result = await db.execute(query.offset(offset).limit(limit))
    items = result.scalars().all()

    return {
        "items": [
            {
                "id": str(item.id),
                "question": item.question,
                "answer": item.answer,
                "category": item.category,
                "display_order": item.display_order,
                "is_active": item.is_active,
                "created_at": item.created_at.isoformat() if item.created_at else None,
            }
            for item in items
        ],
        "total": total,
        "page": page,
        "limit": limit,
    }


@router.post("/admin/items")
async def admin_create_faq(
    req: FAQItemCreate,
    current_user=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Create a new FAQ item."""
    item = FAQItem(
        question=req.question,
        answer=req.answer,
        category=req.category,
        display_order=req.display_order,
    )
    db.add(item)
    await db.flush()

    await log_admin_action(
        db=db, actor_id=current_user["id"], action="FAQ_CREATED",
        target_type="faq_items", target_id=item.id,
        new_value={"question": item.question, "category": item.category},
    )

    return {"id": str(item.id), "message": "FAQ item created"}


@router.patch("/admin/items/{faq_id}")
async def admin_update_faq(
    faq_id: str,
    req: FAQItemUpdate,
    current_user=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Update a FAQ item."""
    item = await db.get(FAQItem, faq_id)
    if not item:
        raise NotFoundError("FAQ item not found")

    update_data = req.model_dump(exclude_none=True)
    for key, value in update_data.items():
        setattr(item, key, value)

    return {"message": "FAQ item updated"}


@router.delete("/admin/items/{faq_id}")
async def admin_delete_faq(
    faq_id: str,
    current_user=Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Delete a FAQ item."""
    item = await db.get(FAQItem, faq_id)
    if not item:
        raise NotFoundError("FAQ item not found")
    await db.delete(item)
    return {"message": "FAQ item deleted"}
