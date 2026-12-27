"""System merchant endpoints — stats, search, aliases."""
from __future__ import annotations

import logging
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db
from app.core.config import get_settings

logger = logging.getLogger(__name__)
router = APIRouter()


def _db_path() -> Path | None:
    """Return the SQLite database path from DATABASE_URL, or None for non-SQLite."""
    db_url = get_settings().DATABASE_URL or ""
    if db_url.startswith("sqlite"):
        return Path(db_url.split("///", 1)[-1])
    return None


@router.get(
    "/merchants/stats",
    response_model=dict[str, object],
    summary="Merchant database statistics",
    description="Returns counts of merchants and aliases per source and category.",
)
async def get_merchant_stats(db: AsyncSession = Depends(get_db)) -> dict[str, object]:
    """Return counts of merchants and aliases per source and category."""
    from sqlalchemy import func, select, text

    from app.models.merchant import Merchant, MerchantAlias  # noqa: F401

    total_m = (await db.execute(select(func.count()).select_from(Merchant))).scalar_one()
    total_a = (await db.execute(select(func.count()).select_from(MerchantAlias))).scalar_one()

    src_rows = (
        await db.execute(
            select(MerchantAlias.source, func.count().label("n"))
            .group_by(MerchantAlias.source)
            .order_by(text("n DESC"))
        )
    ).all()

    cat_rows = (
        await db.execute(
            select(MerchantAlias.category_id, func.count().label("n"))
            .group_by(MerchantAlias.category_id)
            .order_by(text("n DESC"))
        )
    ).all()

    db_path = _db_path()
    db_size = db_path.stat().st_size if db_path and db_path.exists() else 0

    return {
        "total_merchants": total_m,
        "total_aliases": total_a,
        "by_source": {r.source: r.n for r in src_rows},
        "by_category": {r.category_id: r.n for r in cat_rows},
        "db_size_bytes": db_size,
    }


@router.get(
    "/merchants/search",
    response_model=list[dict[str, object]],
    summary="Search merchant database",
    description=(
        "Searches by alias name or merchant name (partial match). "
        "Returns at most `limit` rows sorted by alias length."
    ),
)
async def search_merchants(
    q: str = "",
    limit: int = 50,
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, object]]:
    """Search merchants by alias name or merchant name (partial match)."""
    if not q.strip():
        return []
    if limit < 1 or limit > 200:
        limit = 50

    from sqlalchemy import func, select

    from app.api.v1.endpoints.transactions import _escape_ilike
    from app.core.sql_functions import unicode_fold
    from app.models.merchant import Merchant, MerchantAlias

    like_q = f"%{_escape_ilike(unicode_fold(q.strip()))}%"
    rows = (
        await db.execute(
            select(
                MerchantAlias.id,
                MerchantAlias.search_string,
                MerchantAlias.alias_type,
                MerchantAlias.source,
                MerchantAlias.category_id,
                MerchantAlias.merchant_id,
                Merchant.clean_name,
            )
            .join(Merchant, Merchant.id == MerchantAlias.merchant_id)
            .where(
                (func.unicode_lower(MerchantAlias.search_string).like(like_q, escape="\\"))
                | (func.unicode_lower(Merchant.clean_name).like(like_q, escape="\\"))
            )
            .order_by(func.length(MerchantAlias.search_string))
            .limit(limit)
        )
    ).all()

    return [
        {
            "alias_id": r.id,
            "search_string": r.search_string,
            "alias_type": r.alias_type,
            "source": r.source,
            "category_id": r.category_id,
            "merchant_id": r.merchant_id,
            "clean_name": r.clean_name,
        }
        for r in rows
    ]


@router.patch(
    "/merchants/aliases/{alias_id}",
    response_model=dict[str, object],
    summary="Update merchant alias category",
    description="Updates the category of a specific alias. The source is set to 'user' to prevent automatic updates from overwriting the change. An empty `category_id` leaves the alias without one; an unknown or archived category, `cat_uncategorized` and `cat_internal` are refused with a 422.",
    responses={
        404: {"description": "Alias not found"},
        422: {"description": "Not a category a shop name can be filed under"},
    },
)
async def patch_merchant_alias(
    alias_id: int,
    category_id: str,
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """Update the category of a specific merchant alias and mark it as user-set."""
    from sqlalchemy import select

    from app.core.constants import CAT_INTERNAL, CAT_UNCATEGORIZED
    from app.models.category import Category
    from app.models.merchant import MerchantAlias

    alias = (
        await db.execute(select(MerchantAlias).where(MerchantAlias.id == alias_id))
    ).scalar_one_or_none()
    if alias is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Alias not found.")

    if category_id:  # empty is the picker's "No category" (#1388)
        category = await db.get(Category, category_id)
        if (
            category is None
            or category.is_archived
            or category_id in (CAT_INTERNAL, CAT_UNCATEGORIZED)
        ):
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                f"Category {category_id!r} does not exist or is not one a shop name "
                "can be filed under.",
            )

    alias.category_id = category_id
    alias.source = "user"  # mark as manual → do not overwrite during seed
    await db.commit()
    return {
        "alias_id": alias.id,
        "search_string": alias.search_string,
        "alias_type": alias.alias_type,
        "source": alias.source,
        "category_id": alias.category_id,
        "merchant_id": alias.merchant_id,
    }


@router.delete(
    "/merchants/aliases/{alias_id}",
    summary="Delete merchant alias",
    description=(
        "Deletes a specific alias. If this is the last alias of a merchant, the merchant is also "
        "deleted. A deleted name is recorded, so no seed, reset or restore puts a shipped name back."
    ),
    status_code=status.HTTP_204_NO_CONTENT,
    responses={404: {"description": "Alias not found"}},
)
async def delete_merchant_alias(
    alias_id: int,
    db: AsyncSession = Depends(get_db),
) -> None:
    """Delete a merchant alias, removing the merchant too if it has no aliases left."""
    from sqlalchemy import func, select

    from app.models.merchant import Merchant, MerchantAlias
    from app.services import merchant_fixture
    from app.services.merchant_seed import record_deleted_name

    # The list's writers take turns: a seed that read the deleted names would write this one back (#2115).
    async with merchant_fixture.LIST_WRITER:
        alias = (
            await db.execute(select(MerchantAlias).where(MerchantAlias.id == alias_id))
        ).scalar_one_or_none()
        if alias is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Alias not found.")

        merchant_id = alias.merchant_id
        if alias.alias_type == "name":  # the seeds write names only (#1967)
            await record_deleted_name(db, alias.search_string)
        await db.delete(alias)
        await db.flush()

        remaining = (
            await db.execute(
                select(func.count()).select_from(MerchantAlias).where(MerchantAlias.merchant_id == merchant_id)
            )
        ).scalar_one()
        if remaining == 0:
            merchant = (
                await db.execute(select(Merchant).where(Merchant.id == merchant_id))
            ).scalar_one_or_none()
            if merchant is not None:
                await db.delete(merchant)

        await db.commit()
