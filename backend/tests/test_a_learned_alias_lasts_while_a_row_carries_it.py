"""A learned alias lasts while a hand-filed transaction carries it (#1354).

A `user` alias is the reader's own teaching, and the 98 % cut never holds back what it files. Before
#1421 "Back to automatic" wrote one for the old default of the row it reset, so a guess from before
the cut was filed ever since as if the reader had taught it. The owner's decision of 24 September
2026: an alias no hand-filed row carries any more goes, and what it filed is sorted again. What the
reader re-pointed on the Shops screen is the reader's too, and stays.
"""
from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.merchant import MerchantAlias
from app.models.transaction import Transaction
from app.services.categorization import apply_categorization
from app.services.merchant_lookup import (
    bulk_upsert_aliases,
    learn_merchant_alias,
    prune_unsupported_user_aliases,
)

pytestmark = pytest.mark.asyncio

# A bank code the cut does not trust: once the alias is gone, the engine's guess beside it waits.
_OUTSIDE = "SEPA IDEAL TRANSFERS"
_WAITING = "cat_uncategorized"


def _row(
    id_: str, name: str, *, category: str | None = None, manual: bool = False, declined: bool = False
) -> Transaction:
    return Transaction(
        id=id_, account_id=None, booking_date=date(2026, 5, 1), amount=-12.0, currency="EUR",
        counterparty_name=name, category_id=category, is_manual_override=manual,
        is_locked_by_user=manual, memory_declined=declined,
        raw_payload={"bank_transaction_code": {"description": _OUTSIDE}},
    )


async def _filed_through_an_alias(db: AsyncSession, id_: str, name: str, category: str) -> None:
    """A `user` alias for the counterparty and a row the engine filed through it, as a reset
    before #1421 left them."""
    db.add(_row(id_, name))
    await db.flush()
    await learn_merchant_alias(db, name, None, category)
    row = await db.get(Transaction, id_)
    assert row is not None
    await apply_categorization(db, [row])
    assert (row.category_id, row.categorization_source) == (category, "dictionary")


async def _learned(db: AsyncSession) -> set[str]:
    rows = await db.execute(select(MerchantAlias.search_string).where(MerchantAlias.source == "user"))
    return set(rows.scalars().all())


async def test_an_alias_no_hand_filed_row_carries_goes_and_what_it_filed_is_named(
    db_session: AsyncSession,
) -> None:
    # Nobody filed a row of this counterparty by hand: what a reset before #1421 left behind.
    await _filed_through_an_alias(db_session, "stale", "Grelvo Punt", "cat_dining")
    # Carried: the reader filed a row of this counterparty by hand, under the alias's category.
    await _filed_through_an_alias(db_session, "carried", "Mirabel Oost", "cat_groceries")
    db_session.add(_row("hand", "Mirabel Oost", category="cat_groceries", manual=True))
    # Not carried: the one hand-filed row of this counterparty was filed with "don't remember".
    await _filed_through_an_alias(db_session, "declined_sibling", "Pontus Vree", "cat_shopping")
    db_session.add(_row("declined", "Pontus Vree", category="cat_shopping", manual=True, declined=True))
    await db_session.commit()

    assert await prune_unsupported_user_aliases(db_session) == {"stale", "declined_sibling"}
    await db_session.commit()
    assert await _learned(db_session) == {"mirabel oost"}
    # Subtractive: a second pass finds nothing left to drop.
    assert await prune_unsupported_user_aliases(db_session) == set()


async def test_what_the_reader_re_pointed_on_the_shops_screen_stays(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The Shops screen marks an alias `user` when the reader re-points it, and no row carries that
    choice. It sets the alias's category and never its merchant's, where a correction gives both the
    same source and category: that is what keeps the reader's edit out of the prune."""
    await bulk_upsert_aliases(
        db_session, [("Harlo Brood", "cat_groceries", "harlo brood", "name")], source="curated"
    )
    await learn_merchant_alias(db_session, "Quibble Vaart", None, "cat_groceries")
    await db_session.commit()
    ids = {a.search_string: a.id for a in (await db_session.execute(select(MerchantAlias))).scalars().all()}
    for search in ("harlo brood", "quibble vaart"):
        resp = await client.patch(
            f"/api/v1/system/merchants/aliases/{ids[search]}", params={"category_id": "cat_dining"}
        )
        assert resp.status_code == 200, resp.text

    assert await prune_unsupported_user_aliases(db_session) == set()
    assert await _learned(db_session) == {"harlo brood", "quibble vaart"}


async def test_a_shipped_name_a_correction_took_over_comes_back_as_curated(
    db_session: AsyncSession,
) -> None:
    """A correction takes a curated alias over in place, so a name the prune drops may be one the
    shipped list carries. It comes back as curated in the same pass, and the rows sorted again after
    it keep the shipped answer instead of waiting for the next start's seed."""
    await _filed_through_an_alias(db_session, "shop", "Albert Heijn", "cat_dining")
    await db_session.commit()

    assert await prune_unsupported_user_aliases(db_session) == {"shop"}
    aliases = (await db_session.execute(
        select(MerchantAlias).where(MerchantAlias.search_string == "albert heijn")
    )).scalars().all()
    assert [(a.source, a.category_id) for a in aliases] == [("curated", "cat_groceries")]


async def test_the_start_up_re_sort_drops_it_and_asks_about_what_it_filed(
    db_session: AsyncSession, own_session: None
) -> None:
    """The start-up selector reads a filing through a `user` alias as the reader's own and leaves it
    filed, so without the prune in front of it the row kept its old guess for good."""
    from app.main import _scheduled_resort_filings_outside_the_cut

    await _filed_through_an_alias(db_session, "job_stale", "Grelvo Punt", "cat_dining")
    await db_session.commit()

    await _scheduled_resort_filings_outside_the_cut()

    db_session.expire_all()
    assert await _learned(db_session) == set()
    row = await db_session.get(Transaction, "job_stale")
    assert row is not None and row.category_id == _WAITING


async def test_re_sort_drops_it_and_asks_about_what_it_filed(
    db_session: AsyncSession, own_session: None
) -> None:
    """Re-sort's full walk filed the row through the alias again, as the reader's own teaching."""
    from app.api.v1.endpoints.tasks import _recategorize
    from app.services.task_queue import Task

    await _filed_through_an_alias(db_session, "task_stale", "Grelvo Punt", "cat_dining")
    await db_session.commit()

    await _recategorize(Task(kind="recategorize"))

    db_session.expire_all()
    assert await _learned(db_session) == set()
    row = await db_session.get(Transaction, "task_stale")
    assert row is not None and row.category_id == _WAITING
