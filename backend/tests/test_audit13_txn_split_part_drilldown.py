"""Audit 13 (functional, TXN-3): a category's figure counts a split part, its drill-down list does not.

The dashboard's category breakdown is split-aware (`money_agg.category_totals_in_base`, #1024): a
part counts under its own category. Clicking that slice opens the list with that category
(`dashboard-page.tsx` `drilldown({txn_cat})` -> `transaction-table.tsx` `category_ids`), and the
list filters `Transaction.category_id` only (`transactions._apply_filters`), so a row whose PART is
in the category is not listed, and a row filed under it whose parts are all elsewhere is.
"""
from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction

pytestmark = pytest.mark.asyncio


async def test_the_drilldown_under_a_category_lists_the_split_row_its_figure_counts(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    db_session.add(
        Account(id="acc_a13s", iban="NL00SPLT0000000013", name="Main", balance=0.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True)
    )
    await db_session.flush()
    db_session.add(
        Transaction(id="txn_a13s", account_id="acc_a13s", booking_date=date(2026, 6, 1),
                    value_date=date(2026, 6, 1), amount=-100.0, currency="EUR",
                    category_id="cat_dining", counterparty_name="Hypermarkt",
                    is_internal_transfer=False)
    )
    await db_session.commit()
    split = await client.patch(
        "/api/v1/transactions/txn_a13s",
        json={"splits": [
            {"category_id": "cat_groceries", "amount": -30.0},
            {"category_id": "cat_dining", "amount": -70.0},
        ]},
    )
    assert split.status_code == 200, split.text

    period = {"from_date": "2026-06-01", "to_date": "2026-06-30"}
    # The figures: the budget card's envelope (the card whose row opens the drill-down) and the
    # category breakdown, both split-aware.
    board = (await client.get("/api/v1/budgets/envelopes", params={"month_key": "2026-06"})).json()
    spent = {item["category_id"]: item["spent_amount"] for item in board["items"]}
    assert spent.get("cat_groceries") == pytest.approx(30.0), f"sanity: the envelope counts the part ({spent})"
    breakdown = (await client.get("/api/v1/dashboard/categories", params=period)).json()
    by_cat = {c["category_id"]: c["total"] for c in breakdown["items"]}
    assert by_cat.get("cat_groceries") == pytest.approx(30.0), "sanity: the slice counts the part"

    # What the row's drill-down asks (`drilldown({txn_cat})`): the category, the period.
    listed = await client.get(
        "/api/v1/transactions",
        params={**period, "category_ids": "cat_groceries", "exclude_internal": "false"},
    )
    assert listed.status_code == 200, listed.text
    ids = [item["id"] for item in listed.json()["items"]]
    assert ids == ["txn_a13s"], (
        f"the Groceries envelope on the dashboard's budget card reads 30.00 spent in June (a split "
        f"part of txn_a13s), and clicking the row lists {ids} (nothing): the drill-down filters the "
        "row's own category only, so the money the figure counts is nowhere in the list under it"
    )
