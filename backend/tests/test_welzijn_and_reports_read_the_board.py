"""Welzijn and Reports give a category the envelope board's budget percentage (#1335).

Both read `budget_used_pct_rollup` from `/dashboard/categories`, which computed it its own way:
gross spend on linked accounts only, over `monthly_budget`. With 300 spent in a subcategory, a
refund of 20 and 50 on a hand-kept account, the board said 330 of 400 (82.5 %) and the category
endpoint said something else. The owner's ruling: one definition, the board's.
"""
from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from app.models.budget_envelope import BudgetEnvelope
from app.models.category import Category
from app.models.transaction import Transaction
from app.services import budget_rollover
from app.services.budget_envelopes import month_key_for_date

pytestmark = pytest.mark.asyncio


async def _seed(db: AsyncSession) -> None:
    for category in (await db.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
    db.add(Account(id="acc_w1335", iban="NL91WELZ0000013351", name="Payment", balance=1000.0,
                   currency="EUR", is_active=True, is_manual=False, is_own_account=True))
    db.add(Account(id="acc_w1335_cash", iban="MANUAL-1335-CASH", name="Cash", balance=100.0, currency="EUR",
                   is_active=True, is_manual=True, is_own_account=True))
    db.add(Category(id="cat_groc_1335", name="Groceries 1335", monthly_budget=400.0))
    await db.flush()
    db.add(Category(id="cat_groc_1335_child", name="Market 1335", parent_id="cat_groc_1335", monthly_budget=0.0))
    await db.flush()
    first = date(today_local().year, today_local().month, 1)
    for tid, account, amount, category in (
        ("t1335a", "acc_w1335", -300.0, "cat_groc_1335_child"),   # the branch
        ("t1335b", "acc_w1335", 20.0, "cat_groc_1335"),           # a refund
        ("t1335c", "acc_w1335_cash", -50.0, "cat_groc_1335"),     # a hand-kept account
    ):
        db.add(Transaction(id=tid, account_id=account, amount=amount, currency="EUR",
                           booking_date=first, description=tid, category_id=category))
    await db.flush()


async def test_the_category_percentage_is_the_boards(client: AsyncClient, db_session: AsyncSession) -> None:
    await _seed(db_session)
    today = today_local()
    # The board's own figures, read the way the board reads them — not through its GET, which
    # materialises the month's envelopes with a best-effort commit this test must not depend on.
    board = await budget_rollover.board_with_standing_budgets(
        db_session, month_key=month_key_for_date(today)
    )
    month = board["cat_groc_1335"]
    capacity = float((month.opening_balance + month.budgeted_amount).amount)
    spent = float(month.spent_amount.amount)
    assert (spent, capacity) == (330.0, 400.0)

    categories = (
        await client.get("/api/v1/dashboard/categories",
                         params={"from_date": today.replace(day=1).isoformat(), "to_date": today.isoformat()})
    ).json()
    item = next(i for i in categories["items"] if i["category_id"] == "cat_groc_1335")
    assert item["board_budget"] == pytest.approx(capacity)
    assert item["board_spent"] == pytest.approx(spent)
    assert item["budget_used_pct_rollup"] == pytest.approx(82.5)


async def test_a_category_without_a_budget_carries_no_board_figures(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed(db_session)
    today = today_local()
    categories = (
        await client.get("/api/v1/dashboard/categories",
                         params={"from_date": today.replace(day=1).isoformat(), "to_date": today.isoformat()})
    ).json()
    for item in categories["items"]:
        if item["budget"] <= 0:
            assert item["board_budget"] is None and item["board_spent"] is None


async def test_a_ceiling_the_board_withheld_withholds_the_percentage(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Last month spent yen nobody has a rate for, so this month's carry-in, and with it the
    board's ceiling, is withheld. The percentage fell back to the other definition, gross spend over
    the plan (#1954): the branch's 300 of 400 printed 75 % where the board has no figure. It is
    withheld too."""
    await _seed(db_session)
    today = today_local()
    first = date(today.year, today.month, 1)
    last_month = date(first.year - 1, 12, 1) if first.month == 1 else date(first.year, first.month - 1, 1)
    # The walk runs from the category's first envelope, so last month has one.
    db_session.add(BudgetEnvelope(id="env1954", month_key=month_key_for_date(last_month),
                                  category_id="cat_groc_1335", budgeted_amount=400.0))
    db_session.add(Transaction(id="t1954_jpy", account_id="acc_w1335", amount=-5000.0, currency="JPY",
                               booking_date=last_month, description="t1954_jpy",
                               category_id="cat_groc_1335"))
    await db_session.flush()
    board = await budget_rollover.board_with_standing_budgets(
        db_session, month_key=month_key_for_date(today)
    )
    # THE INSTRUMENT: the board itself has no ceiling for the category this month.
    assert board["cat_groc_1335"].opening_balance is None

    categories = (
        await client.get("/api/v1/dashboard/categories",
                         params={"from_date": first.isoformat(), "to_date": today.isoformat()})
    ).json()
    item = next(i for i in categories["items"] if i["category_id"] == "cat_groc_1335")
    assert item["budget"] == pytest.approx(400.0)
    assert item["board_budget"] is None
    assert item["budget_used_pct_rollup"] is None
