"""Audit 13, area h6 (DRL): a budget figure and the list it opens.

An envelope's Spent and the line under the board ("N categories without an envelope · € X") read
the board's spend scope (`budget_envelopes._cashflow_spend_filters`): nothing on an account the
reader hid, nothing left out of the totals on its own (#604), no transfer to an own IBAN. The
envelope's detail lists its month with `GET /transactions?category_id=…&from_date=…&to_date=…`
(budgets-envelope-detail.tsx:107) and the line routes to `/transactions?txn_cats=…&from=…&to=…`
(budgets-outside-line.tsx:54), which the list asks as `category_ids=…` with `exclude_internal=false`
(transaction-table.tsx:364). Neither request carries the board's scope, so both lists hold rows
the figure above them never counted.

The envelope's detail (DRL-1) asks `budget_scope=true` since #2825 and is held here. The line under
the board (DRL-2) routes with `txn_scope=budget`, and the list then asks `budget_scope=true` for its
rows and its foot (transaction-table.tsx); its request is held here too.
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
_FOOD = "cat_drl_groceries"
_HOBBY = "cat_drl_hobby"


def _envelope(category_id: str, budgeted: float) -> BudgetEnvelope:
    return BudgetEnvelope(
        id=f"env_{category_id}_{_MONTH}", month_key=_MONTH, category_id=category_id,
        opening_balance=0.0, budgeted_amount=budgeted, spent_amount=0.0,
        rollover_in=0.0, rollover_out=0.0, closing_balance=0.0, status="open",
    )


def _txn(tid: str, amount: float, category: str, account: str, **extra: object) -> Transaction:
    day = date(2026, 6, 10)
    return Transaction(
        id=tid, account_id=account, booking_date=day, value_date=day,
        amount=amount, currency="EUR", category_id=category,
        counterparty_name="Shop", is_internal_transfer=False, **extra,
    )


async def _seed(db: AsyncSession) -> None:
    db.add_all([
        Account(
            id="acc_drl_main", iban="NL91DRLX00000001", name="Payment account",
            balance=0.0, currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        ),
        # The reader hid this one: it counts nowhere (#1621), "only the transaction list still
        # shows such bookings" (Account.booking_counts_in_totals).
        Account(
            id="acc_drl_hidden", iban="NL91DRLX00000002", name="Business account",
            balance=0.0, currency="EUR", is_active=True, is_manual=False, is_own_account=True,
            hidden_by_user=True,
        ),
    ])
    for category in (await db.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
    db.add_all([
        Category(id=_FOOD, name="Groceries", monthly_budget=300.0),
        Category(id=_HOBBY, name="Hobby", monthly_budget=0.0),
    ])
    await db.flush()
    db.add(_envelope(_FOOD, 300.0))
    db.add_all([
        # Groceries: 100 counted; 60 on the hidden account and 25 left out of the totals are not.
        _txn("t_drl_food", -100.0, _FOOD, "acc_drl_main"),
        _txn("t_drl_food_hidden", -60.0, _FOOD, "acc_drl_hidden"),
        _txn("t_drl_food_left_out", -25.0, _FOOD, "acc_drl_main", excluded_from_reports=True),
        # Hobby, no envelope: 45 counted on the line; 70 hidden and 15 left out are not.
        _txn("t_drl_hobby", -45.0, _HOBBY, "acc_drl_main"),
        _txn("t_drl_hobby_hidden", -70.0, _HOBBY, "acc_drl_hidden"),
        _txn("t_drl_hobby_left_out", -15.0, _HOBBY, "acc_drl_main", excluded_from_reports=True),
    ])
    await db.commit()


async def _board(client: AsyncClient) -> dict:
    response = await client.get("/api/v1/budgets/envelopes", params={"month_key": _MONTH})
    assert response.status_code == 200, response.text
    return response.json()


async def test_the_envelope_detail_lists_only_the_rows_its_spent_counts(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed(db_session)
    board = await _board(client)
    food = next(item for item in board["items"] if item["category_id"] == _FOOD)
    assert food["spent_amount"] == pytest.approx(100.0)

    # The detail's own request (budgets-envelope-detail.tsx:107-114).
    listed = await client.get(
        "/api/v1/transactions",
        params={
            "category_id": _FOOD, "from_date": "2026-06-01", "to_date": "2026-06-30",
            "page_size": 50, "sort_by": "booking_date", "sort_dir": "desc",
            # The board's scope, which the detail asks since #2825 (DRL-1).
            "budget_scope": "true",
        },
    )
    assert listed.status_code == 200, listed.text
    rows = {(item["id"], item["amount"]) for item in listed.json()["items"]}
    listed_out = -sum(amount for _, amount in rows)
    assert rows == {("t_drl_food", -100.0)}, (
        f"Groceries' envelope says Spent € {food['spent_amount']:.2f}, and its detail's timeline "
        f"under it lists {sorted(rows)} (€ {listed_out:.2f} out): a booking on the account the "
        "reader hid and one left out of the totals are drawn as spending of this envelope, which "
        "its Spent never counted"
    )


async def test_the_line_under_the_board_opens_only_the_rows_it_counts(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed(db_session)
    board = await _board(client)
    assert board["outside_category_ids"] == [_HOBBY]
    assert board["outside_spent"] == pytest.approx(45.0)

    # The route of the line (`txn_cats`, `from`, `to`, `txn_scope=budget`) as the transaction list
    # asks it: the table's filter starts with `exclude_internal: false`, and the scope key adds
    # `budget_scope` to the list and to its foot alike.
    params = {
        "category_ids": ",".join(board["outside_category_ids"]),
        "from_date": "2026-06-01", "to_date": "2026-06-30", "exclude_internal": "false",
        "budget_scope": "true",
    }
    listed = await client.get("/api/v1/transactions", params={**params, "page_size": 50})
    assert listed.status_code == 200, listed.text
    foot = await client.get("/api/v1/transactions/summary", params={**params, "sides": "true"})
    assert foot.status_code == 200, foot.text
    out = foot.json()["sides"]["debit"]["net_base"]
    ids = sorted(item["id"] for item in listed.json()["items"])
    assert ids == ["t_drl_hobby"] and out == pytest.approx(-45.0), (
        f"The line under the board reads '1 category without an envelope · € "
        f"{board['outside_spent']:.2f} this month'; the list it opens holds {ids} and its foot "
        f"says Out € {-out:.2f}: the hidden account's booking and the one left out of the "
        "totals are listed and summed as that spend"
    )
