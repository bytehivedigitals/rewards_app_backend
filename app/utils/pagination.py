"""Reusable pagination helpers."""

from math import ceil
from typing import Generic, TypeVar, Sequence

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

T = TypeVar("T")


class PaginationParams:
    """Pagination query parameters."""

    def __init__(self, page: int = 1, limit: int = 20):
        self.page = max(page, 1)
        self.limit = min(max(limit, 1), 100)

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.limit


class Page(BaseModel, Generic[T]):
    """Generic paginated response."""
    items: Sequence[T]
    total: int
    page: int
    limit: int
    total_pages: int

    class Config:
        from_attributes = True


async def paginate(
    session: AsyncSession,
    query,
    params: PaginationParams,
) -> Page:
    """Execute a paginated query and return a Page response."""
    # Count total
    count_q = select(func.count()).select_from(query.subquery())
    total_result = await session.execute(count_q)
    total = total_result.scalar() or 0

    # Fetch page
    result = await session.execute(
        query.offset(params.offset).limit(params.limit)
    )
    items = list(result.scalars().all())

    return Page(
        items=items,
        total=total,
        page=params.page,
        limit=params.limit,
        total_pages=ceil(total / params.limit) if params.limit > 0 else 0,
    )
