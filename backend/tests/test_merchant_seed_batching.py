"""#426 — the first-run curated seed commits in batches, and a half-finished seed is detectable.

THE TRADE THE OWNER MADE. The curated list is ~1400 aliases and went in as ONE transaction, so
every fresh install held the single SQLite writer for 41-66 seconds while nothing else could
write. Batching turns a guaranteed stall into a rare partial state — and the partial state has a
recovery path (`resetcat` does the same thing deliberately), while the stall had none.

The condition on that trade is that a half-finished seed must not be silent. The curated list is
a file in the repo, so how many aliases SHOULD exist is knowable without a marker table or a
migration: the gap is a subtraction, and the seed itself is an upsert, so re-running closes it.
"""
from __future__ import annotations

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.category import Category
from app.models.merchant import MerchantAlias
from app.services.merchant_lookup import bulk_upsert_aliases
from app.services.merchant_seed import _curated_entries, curated_seed_gap, seed_curated_merchants

pytestmark = pytest.mark.asyncio


def _entries(n: int) -> list[tuple[str, str, str, str]]:
    return [(f"Shop {i}", "cat_groceries", f"shop {i}", "name") for i in range(n)]


async def _alias_count(db: AsyncSession) -> int:
    return int((await db.execute(select(func.count()).select_from(MerchantAlias))).scalar_one())


async def _categories_the_list_needs(db: AsyncSession) -> None:
    """The curated list points at leaf categories the reset fixture does not seed; without them
    the merchant rows fail their foreign key. Derived from the list so it cannot drift."""
    have = set(
        (await db.execute(select(Category.id))).scalars().all()
    )
    for cat_id in {cat for _n, cat, _ns, _t in _curated_entries()} - have:
        db.add(Category(id=cat_id, name=cat_id.removeprefix("cat_").replace("_", " ").title()))
    await db.flush()


async def test_batched_entries_survive_a_crash_after_the_batch(db_session: AsyncSession) -> None:
    """THE POINT OF BATCHING. Without it the caller's single commit is all-or-nothing, so the
    writer is held for the whole run. With it, work already committed is durable — which is what
    lets the lock be released between batches."""
    await bulk_upsert_aliases(db_session, _entries(10), source="curated", commit_every=4)

    # Whatever the caller does next, the committed batches are already on disk.
    await db_session.rollback()

    assert await _alias_count(db_session) >= 8, "two full batches of four must have been committed"


async def test_without_a_batch_size_the_caller_still_owns_the_commit(
    db_session: AsyncSession,
) -> None:
    """The seed scripts and the curated refresh pass no batch size and keep their all-or-nothing
    semantics — the refresh deletes before it re-seeds, and that pair must stay one unit unless a
    caller opts out deliberately."""
    await bulk_upsert_aliases(db_session, _entries(10), source="curated")

    await db_session.rollback()

    assert await _alias_count(db_session) == 0, "nothing may be committed behind the caller's back"


async def test_a_half_finished_seed_is_detectable(db_session: AsyncSession) -> None:
    """THE OWNER'S CONDITION. A crash between batches leaves aliases missing; the shipped list
    says how many, so the gap is a number rather than a suspicion."""
    assert await curated_seed_gap(db_session) > 0, "an empty database is a total gap"
    await _categories_the_list_needs(db_session)

    await seed_curated_merchants(db_session)
    await db_session.commit()

    assert await curated_seed_gap(db_session) == 0, "a completed seed leaves no gap"


async def test_re_running_the_seed_closes_the_gap(db_session: AsyncSession) -> None:
    """Self-healing is what makes the rare partial state acceptable: the seed is an upsert, so
    the recovery is to run it again rather than to repair rows by hand."""
    await _categories_the_list_needs(db_session)
    await seed_curated_merchants(db_session)
    await db_session.commit()
    await db_session.execute(
        MerchantAlias.__table__.delete().where(MerchantAlias.source == "curated")
    )
    await db_session.commit()
    assert await curated_seed_gap(db_session) > 0

    await seed_curated_merchants(db_session)
    await db_session.commit()

    assert await curated_seed_gap(db_session) == 0
