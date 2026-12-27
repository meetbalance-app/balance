"""The curated seed heals (#1295): the start fires on the gap, not on an empty table.

A seed that died after three batches left 149 names on the review instance and never ran again,
because the start asked `COUNT(merchants) == 0`. It now asks whether the list has names the
database lacks — an upsert closes the gap, and a list that grew with an update is the same gap.
"""
from __future__ import annotations

import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.category import Category
from app.models.merchant import MerchantAlias
from app.services.merchant_lookup import bulk_upsert_aliases
from app.services.merchant_seed import (
    _curated_entries,
    curated_seed_needed,
    load_curated,
    seed_curated_merchants,
)


async def _categories_the_list_names(db: AsyncSession) -> None:
    present = set((await db.execute(select(Category.id))).scalars().all())
    for cid in load_curated():
        if cid not in present:
            db.add(Category(id=cid, name=cid, monthly_budget=0.0, is_system=True))
    await db.flush()


@pytest.mark.asyncio
async def test_a_seed_that_stopped_half_way_is_asked_for_again(db_session: AsyncSession) -> None:
    await _categories_the_list_names(db_session)
    entries = _curated_entries()
    assert len(entries) > 200
    assert await curated_seed_needed(db_session)                       # nothing there yet

    await bulk_upsert_aliases(db_session, entries[:149], source="curated")   # three batches, then a crash
    await db_session.commit()
    assert await curated_seed_needed(db_session)                       # 149 is not the list

    await seed_curated_merchants(db_session)
    await db_session.commit()
    assert not await curated_seed_needed(db_session)                   # and now it is


@pytest.mark.asyncio
async def test_a_category_the_database_lacks_skips_its_names_and_does_not_keep_asking(db_session: AsyncSession) -> None:
    """The review instance's tree (#1293): a seed that died on `2Switch → cat_shopping` at every
    start, nothing landing after it. The names whose category is missing are skipped, the rest
    land, and the gap reads zero afterwards — a seed asked for at every start and never finishing
    is the state this exists to end."""
    await _categories_the_list_names(db_session)
    await db_session.execute(delete(Category).where(Category.id == "cat_shopping"))
    await db_session.commit()
    entries = _curated_entries()
    shopping = [e for e in entries if e[1] == "cat_shopping"]
    assert shopping, "the list names cat_shopping, or this test measures nothing"

    added = await seed_curated_merchants(db_session)
    await db_session.commit()
    assert added == len(entries) - len(shopping)
    assert not await curated_seed_needed(db_session)


@pytest.mark.asyncio
async def test_a_name_filed_elsewhere_is_asked_for_again_unless_the_reader_filed_it(
    db_session: AsyncSession,
) -> None:
    """#1528: `init_db` seeds only when this says the seed would change something, so it must see
    a curated name the table files under another category — the list moved it, or a new places
    version retired the row the seed had re-filed and loaded it back under the fixture's category.
    The reader's own alias is the one row the seed never touches, so it is not asked for."""
    await _categories_the_list_names(db_session)
    await seed_curated_merchants(db_session)
    await db_session.commit()
    assert not await curated_seed_needed(db_session)

    _name, cat_id, ns, _type = _curated_entries()[0]
    other = next(cid for cid in load_curated() if cid != cat_id)
    alias = (
        await db_session.execute(
            select(MerchantAlias).where(
                MerchantAlias.search_string == ns, MerchantAlias.alias_type == "name"
            )
        )
    ).scalar_one()
    alias.category_id, alias.source = other, "places"
    await db_session.commit()
    assert await curated_seed_needed(db_session)                       # the seed would re-file it

    await seed_curated_merchants(db_session)
    await db_session.commit()
    assert not await curated_seed_needed(db_session)                   # and did

    alias.category_id, alias.source = other, "user"
    await db_session.commit()
    assert not await curated_seed_needed(db_session)                   # the reader's own stays theirs
