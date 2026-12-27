"""Audit 13 (functional): a category's drilldown lists the split part the dashboard counts in it.

A supermarket row of 50.00 filed under Groceries and split 40.00 Groceries + 10.00 Household: the
dashboard's category card counts Household 10.00 (split-aware since #1707). Clicking that slice opens
the transaction list filtered on Household (`category_ids`), and the list filters on the row's own
`category_id` only: the reader clicks "Household 10.00" and gets an empty list. Filtering on
Groceries lists the row at its whole 50.00 beside a card that says 40.00.
"""
from __future__ import annotations

from datetime import date

import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction

GROC, HOUSE = "cat_groc_a13", "cat_house_a13"
OCTOBER = {"from_date": "2026-10-01", "to_date": "2026-10-31"}


async def _split_row(db: AsyncSession) -> None:
    db.add(Account(id="acc_a13", iban="NL00SPLT0000000013", name="Current", balance=0.0, currency="EUR",
                   is_active=True, is_manual=False, is_own_account=True))
    db.add(Category(id=GROC, name="Groceries A13", monthly_budget=400.0))
    db.add(Category(id=HOUSE, name="Household A13", monthly_budget=100.0))
    await db.flush()
    db.add(Transaction(
        id="t_a13", account_id="acc_a13", booking_date=date(2026, 10, 12), value_date=date(2026, 10, 12),
        currency="EUR", category_id=GROC, amount=-50.0, counterparty_name="Supermarket",
        splits=[{"category_id": GROC, "amount": -40.0}, {"category_id": HOUSE, "amount": -10.0}],
    ))
    await db.flush()


@time_machine.travel("2026-11-13 12:00:00+01:00", tick=False)
async def test_the_household_slice_opens_on_the_row_it_counts(client: AsyncClient, db_session: AsyncSession) -> None:
    await _split_row(db_session)

    card = (await client.get("/api/v1/dashboard/categories", params=OCTOBER)).json()
    text = repr(card)
    assert HOUSE in text, f"the card counts the Household part: {text[:300]}"

    listed = (await client.get("/api/v1/transactions", params={**OCTOBER, "category_ids": HOUSE})).json()
    rows = listed["items"] if isinstance(listed, dict) and "items" in listed else listed
    assert [r["id"] for r in rows] == ["t_a13"], (
        f"the card counts Household 10.00, its drilldown lists {len(rows)} row(s): the reader clicks a figure "
        "and sees an empty list"
    )


@time_machine.travel("2026-11-13 12:00:00+01:00", tick=False)
async def test_a_split_row_is_listed_under_its_parts_not_under_a_category_none_of_them_holds(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _split_row(db_session)
    db_session.add(Category(id="cat_shop_a13", name="Shopping A13"))
    db_session.add(Transaction(
        id="t_a13_refiled", account_id="acc_a13", booking_date=date(2026, 10, 14),
        value_date=date(2026, 10, 14), currency="EUR", category_id="cat_shop_a13", amount=-20.0,
        counterparty_name="Supermarket", splits=[{"category_id": GROC, "amount": -20.0}],
    ))
    db_session.add(Transaction(
        id="t_a13_plain", account_id="acc_a13", booking_date=date(2026, 10, 15),
        value_date=date(2026, 10, 15), currency="EUR", category_id="cat_shop_a13", amount=-5.0,
        counterparty_name="Kiosk", splits=[],
    ))
    await db_session.flush()

    async def listed(**params: str) -> list[str]:
        body = (await client.get("/api/v1/transactions", params={**OCTOBER, **params})).json()
        return sorted(r["id"] for r in body["items"])

    # The single-category filter (the envelope detail's list) reads the parts too.
    assert await listed(category_id=GROC) == ["t_a13", "t_a13_refiled"]
    # Filed under Shopping, all of its money in Groceries: not Shopping's; an empty split is no split.
    assert await listed(category_ids="cat_shop_a13") == ["t_a13_plain"]
    assert await listed(category_ids=f"{HOUSE},cat_shop_a13") == ["t_a13", "t_a13_plain"]
