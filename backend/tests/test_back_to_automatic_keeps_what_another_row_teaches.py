""""Back to automatic" keeps the names another hand-filed row still teaches (#1554).

The reset forgets every `user` alias of the row's counterparty, and an alias does not say which row
taught it. Two rows of one shop were filed by hand under one category; sending one of them back to
automatic took the shop's name with it, and the shop's next branch waited as a question while the
other row still said where it belongs.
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

pytestmark = pytest.mark.asyncio

# A bank code the cut does not trust: beside it, only the reader's own teaching files a row.
_OUTSIDE = "SEPA IDEAL TRANSFERS"


def _row(id_: str, name: str, *, category: str | None = None, manual: bool = False) -> Transaction:
    return Transaction(
        id=id_, account_id=None, booking_date=date(2026, 5, 1), amount=-12.0, currency="EUR",
        counterparty_name=name, category_id=category, is_manual_override=manual, is_locked_by_user=manual,
        raw_payload={"bank_transaction_code": {"description": _OUTSIDE}},
    )


async def _patch(client: AsyncClient, tx_id: str, body: dict[str, object]) -> None:
    r = await client.patch(f"/api/v1/transactions/{tx_id}", json=body)
    assert r.status_code == 200, r.text


async def _learned(db: AsyncSession) -> dict[str, str]:
    """The reader's aliases: search string to category."""
    rows = await db.execute(select(MerchantAlias).where(MerchantAlias.source == "user"))
    return {alias.search_string: alias.category_id for alias in rows.scalars().all()}


async def test_the_other_rows_name_still_files_the_shops_next_branch(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    db_session.add_all([_row("shop_a", "TEST SHOP AMSTERDAM 12"), _row("shop_b", "TEST SHOP AMSTERDAM 12")])
    await db_session.commit()
    # Both filed by hand under one category: B's filing teaches "test shop" and moves A with it,
    # and the reader then files A as well.
    await _patch(client, "shop_b", {"category_id": "cat_dining"})
    await _patch(client, "shop_a", {"category_id": "cat_dining"})

    await _patch(client, "shop_a", {"reset_to_default": True})

    db_session.expire_all()
    reset = await db_session.get(Transaction, "shop_a")
    assert reset is not None and reset.is_manual_override is False
    assert (await _learned(db_session)).get("test shop") == "cat_dining"
    db_session.add(_row("shop_new", "TEST SHOP ROTTERDAM 7"))
    await db_session.flush()
    new = await db_session.get(Transaction, "shop_new")
    assert new is not None
    await apply_categorization(db_session, [new])
    assert (new.category_id, new.categorization_source) == ("cat_dining", "dictionary")


async def test_only_what_was_forgotten_comes_back_and_a_split_name_does_not(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """B gets back the names only it teaches. "test shop" is taught by B as dining and by the
    Utrecht branch as groceries: a split (R8) whose meaning is not in the rows, so it stays forgotten
    and the engine asks, and learning B's names again does not bring it back with them."""
    db_session.add_all([
        _row("split_a", "TEST SHOP AMSTERDAM 12"),
        _row("split_b", "TEST SHOP AMSTERDAM 12", category="cat_dining", manual=True),
        _row("split_c", "TEST SHOP UTRECHT 3", category="cat_groceries", manual=True),
    ])
    await db_session.commit()
    await _patch(client, "split_a", {"category_id": "cat_shopping"})
    assert set(await _learned(db_session)) == {"test shop amsterdam 12", "test shop", "test shop amsterdam"}

    await _patch(client, "split_a", {"reset_to_default": True})

    db_session.expire_all()
    assert await _learned(db_session) == {
        "test shop amsterdam 12": "cat_dining",
        "test shop amsterdam": "cat_dining",
    }
