"""Audit 13, area h6 (DRL), the row found while fixing DRL-2 (#2909): on a split row the board's
line counts only the part in scope, and the list's foot summed the whole row.

The line under the board ("N categories without an envelope · € X") and every category figure count
a split row by its parts (`money_agg.category_totals_in_base`). The list a category link opens holds
the row by its parts too (`_filed_under`, TXN-3), whole, and its foot (`GET /transactions/summary`)
summed the row's whole amount: a -100 split into -30 Hobby and -70 Groceries read Out 100 under a
line that says 30.
"""

from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.budget_envelope import BudgetEnvelope
from app.models.category import Category
from app.models.transaction import Transaction

pytestmark = pytest.mark.asyncio

_MONTH = "2026-06"
_FOOD = "cat_drl_split_groceries"
_HOBBY = "cat_drl_split_hobby"
_BOOKS = "cat_drl_split_books"


def _txn(tid: str, amount: float, category: str, **extra: object) -> Transaction:
    day = date(2026, 6, 10)
    return Transaction(
        id=tid, account_id="acc_drl_split", booking_date=day, value_date=day,
        amount=amount, currency="EUR", category_id=category,
        counterparty_name="Shop", is_internal_transfer=False, **extra,
    )


async def _seed(db: AsyncSession) -> None:
    db.add(Account(
        id="acc_drl_split", iban="NL91DRLS00000001", name="Payment account",
        balance=0.0, currency="EUR", is_active=True, is_manual=False, is_own_account=True,
    ))
    for category in (await db.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
    db.add_all([
        Category(id=_FOOD, name="Groceries", monthly_budget=300.0),
        Category(id=_HOBBY, name="Hobby", monthly_budget=0.0),
        Category(id=_BOOKS, name="Books", monthly_budget=0.0),
    ])
    await db.flush()
    db.add(BudgetEnvelope(
        id=f"env_{_FOOD}_{_MONTH}", month_key=_MONTH, category_id=_FOOD,
        opening_balance=0.0, budgeted_amount=300.0, spent_amount=0.0,
        rollover_in=0.0, rollover_out=0.0, closing_balance=0.0, status="open",
    ))
    db.add_all([
        # One booking of 100 at the shop: 30 of it Hobby (no envelope), 70 Groceries.
        _txn("t_drl_split", -100.0, _FOOD,
             splits=[{"category_id": _HOBBY, "amount": -30.0}, {"category_id": _FOOD, "amount": -70.0}]),
        _txn("t_drl_hobby", -45.0, _HOBBY),
        # A refund split the same way: 4 of it back to Hobby.
        _txn("t_drl_split_back", 10.0, _FOOD,
             splits=[{"category_id": _HOBBY, "amount": 4.0}, {"category_id": _FOOD, "amount": 6.0}]),
        # Books: a part of a third split row, the other part in Groceries.
        _txn("t_drl_split_books", -20.0, _FOOD,
             splits=[{"category_id": _BOOKS, "amount": -12.5}, {"category_id": _FOOD, "amount": -7.5}]),
    ])
    await db.commit()


async def _foot(client: AsyncClient, params: dict[str, str]) -> dict:
    response = await client.get("/api/v1/transactions/summary", params={**params, "sides": "true"})
    assert response.status_code == 200, response.text
    return response.json()


async def test_the_lists_foot_sums_the_part_the_line_counts(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed(db_session)
    board = (await client.get("/api/v1/budgets/envelopes", params={"month_key": _MONTH})).json()
    assert sorted(board["outside_category_ids"]) == sorted([_HOBBY, _BOOKS])
    line = float(board["outside_spent"])

    # The line's route as the list asks it (transaction-table.tsx): `txn_cats`, the month,
    # `exclude_internal=false` and the board's scope.
    params = {
        "category_ids": ",".join(board["outside_category_ids"]),
        "from_date": "2026-06-01", "to_date": "2026-06-30", "exclude_internal": "false",
        "budget_scope": "true",
    }
    listed = await client.get("/api/v1/transactions", params={**params, "page_size": 50})
    assert sorted(item["id"] for item in listed.json()["items"]) == [
        "t_drl_hobby", "t_drl_split", "t_drl_split_back", "t_drl_split_books",
    ]
    foot = await _foot(client, params)
    out = -float(foot["sides"]["debit"]["net_base"])
    back = float(foot["sides"]["credit"]["net_base"])
    assert (out, back, float(foot["net_base"])) == (
        pytest.approx(87.5), pytest.approx(4.0), pytest.approx(-83.5),
    ), foot
    assert float(foot["total_abs_base"]) == pytest.approx(91.5), foot
    assert out - back == pytest.approx(line), (
        f"the line under the board says {line:.2f}; the list it opens sums Out {out:.2f} and In {back:.2f}"
    )
    assert foot["count"] == 4


async def test_a_category_link_sums_its_part_and_no_filter_the_whole_row(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed(db_session)
    window = {"from_date": "2026-06-01", "to_date": "2026-06-30", "exclude_internal": "false"}

    groceries = await _foot(client, {**window, "category_id": _FOOD})
    assert float(groceries["sides"]["debit"]["net_base"]) == pytest.approx(-77.5), groceries
    assert float(groceries["sides"]["credit"]["net_base"]) == pytest.approx(6.0), groceries

    # Both filters ask each of the row: the parts held are those in both.
    both = await _foot(client, {**window, "category_id": _HOBBY, "category_ids": f"{_HOBBY},{_BOOKS}"})
    assert float(both["sides"]["debit"]["net_base"]) == pytest.approx(-75.0), both

    # No category filter: every row whole, as before.
    everything = await _foot(client, window)
    assert float(everything["sides"]["debit"]["net_base"]) == pytest.approx(-165.0), everything
    assert float(everything["net_base"]) == pytest.approx(-155.0), everything
