"""The categories an installation's country adds to the shipped tree (#1798).

The tree every installation ships with is the one the migrations build
(`app/data/shipped_categories.SHIPPED_CATEGORIES`). An installation in the United States or Canada
gets the American set beside it (`REGIONAL_CATEGORIES["us"]`): credit-card payments as a transfer,
card interest and fees, a car payment, a student loan, the taxes and tips an American ledger
carries, retirement and health savings. No migration builds it, because a country is a setting the
reader chooses at the first start and may change later, so the rows are added here: at every start,
before the curated merchant seed that files names under them (`merchant_seed`), and when the
country is chosen (`PUT /region`).

ONLY ADDS. A row whose id is present is left exactly as the reader has it — renamed, re-parented,
budgeted — a row whose NAME a category of the reader's already carries is left out (the name is
unique), and a row the reader deleted for good is on record and stays out (#2002). A country changed
back keeps what was added; nothing here removes a category, and the merchant and word lists that
name a left-out category step aside for it (`categorization._category_absent`).
"""
from __future__ import annotations

import json
import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.region import categorisation_region
from app.data.shipped_categories import (
    REGIONAL_CATEGORIES,
    REGIONAL_EXCLUDED_FROM_CASHFLOW,
    REGIONAL_IDS,
)
from app.models.app_setting import AppSetting
from app.models.category import Category
from app.services.category_palette import color_for

logger = logging.getLogger(__name__)

Row = tuple[str, str, str | None, str, bool]

DELETED_KEY = "regional_categories.deleted"


def regional_rows(country: str | None = None) -> tuple[Row, ...]:
    """The rows the country adds to the shipped tree; none for a country without a variant."""
    region = categorisation_region(country)
    return REGIONAL_CATEGORIES.get(region, ()) if region else ()


async def missing_regional_categories(db: AsyncSession, country: str | None = None) -> list[Row]:
    """The country's rows this database lacks and can take: the id absent and not deleted, the name
    free, the parent present or added before it. Nothing read for a Dutch installation."""
    rows = regional_rows(country)
    if not rows:
        return []
    held = (await db.execute(select(Category.id, Category.name))).all()
    ids = {cid for cid, _name in held}
    names = {name for _cid, name in held}
    deleted = await deleted_regional_ids(db)
    missing: list[Row] = []
    for row in rows:
        cid, name, parent, _icon, _is_system = row
        if cid in ids or cid in deleted or name in names or (parent is not None and parent not in ids):
            continue
        missing.append(row)
        ids.add(cid)
        names.add(name)
    return missing


async def deleted_regional_ids(db: AsyncSession) -> frozenset[str]:
    """The ids the reader hard-deleted, never added back; none when the record cannot be read."""
    row = await db.get(AppSetting, DELETED_KEY)
    try:
        held = json.loads(row.value) if row is not None else []
    except ValueError:
        logger.warning("Regional categories: the deleted ids on record could not be read; none are assumed.")
        return frozenset()
    return frozenset(i for i in held if isinstance(i, str)) if isinstance(held, list) else frozenset()


async def record_deleted_regional(db: AsyncSession, category_id: str) -> None:
    """Write down for good that the reader deleted this regional row. The caller commits."""
    if not any(category_id in ids for ids in REGIONAL_IDS.values()):
        return
    held = await deleted_regional_ids(db)
    if category_id in held:
        return
    value = json.dumps(sorted(held | {category_id}))
    row = await db.get(AppSetting, DELETED_KEY)
    if row is None:
        db.add(AppSetting(key=DELETED_KEY, value=value))
    else:
        row.value = value
    await db.flush()


async def ensure_regional_categories(db: AsyncSession, country: str | None = None) -> list[str]:
    """Add the country's rows this database lacks; returns their ids. The caller commits."""
    missing = await missing_regional_categories(db, country)
    for cid, name, parent, icon, is_system in missing:
        db.add(Category(
            id=cid, name=name, parent_id=parent, icon=icon, is_system=is_system, color=color_for(cid),
            is_excluded_from_cashflow=cid in REGIONAL_EXCLUDED_FROM_CASHFLOW,
        ))
    if missing:
        await db.flush()
        logger.info("Regional categories added: %d.", len(missing))
    return [row[0] for row in missing]
