"""The report's budget is the board's over every month in the range, booked or not (#1715).

`budget_vs_actual_envelope` read the budget only off the months that held a booking: an empty first
month came back through the next month's opening, but an empty month in the middle or at the end
did not. With 500 a month over January to March and nothing booked in February, the report said
1,000 where the dashboard said 1,500.
"""
from __future__ import annotations

from datetime import date

import pytest
import time_machine
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.app_setting import AppSetting
from app.models.category import Category
from app.models.transaction import Transaction
from app.services import budget_envelopes, budget_rollover
from app.services.report_planner import _dataset_for_widget

pytestmark = pytest.mark.asyncio

_FOOD = "cat_1715_food"
_MONTHS = ("2026-01", "2026-02", "2026-03")
# In April, with no month of the range recorded yet, the plan stands in every one of them: a recorded
# past month without its envelope row assigns 0 (#2260).
_IN_APRIL = time_machine.travel("2026-04-15 12:00:00", tick=False)


async def _seed(db: AsyncSession, *booked: tuple[date, float]) -> None:
    # The test database ships budgeted categories; the board would hold theirs too.
    for category in (await db.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
    db.add_all([
        Account(id="acc_1715", iban="NL00ENVE0000017151", name="Current", balance=0.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True),
        Category(id=_FOOD, name="Food 1715", monthly_budget=500.0),
        AppSetting(key=budget_envelopes.PLANS_RECORDED_KEY, value="2025-12"),
    ])
    await db.flush()
    for i, (day, amount) in enumerate(booked):
        db.add(Transaction(
            id=f"t_1715_{i}", account_id="acc_1715", booking_date=day, value_date=day, amount=amount,
            currency="EUR", category_id=_FOOD, counterparty_name="Shop", is_internal_transfer=False,
        ))
    await db.commit()


async def _budget(db: AsyncSession) -> float:
    rows = await _dataset_for_widget(
        db=db, datasource_key="budget_vs_actual_envelope",
        from_date=date(2026, 1, 1), to_date=date(2026, 3, 31), dimensions=["category"],
        metrics=["budget", "actual"], merged_filters={},
    )
    return {row["category_id"]: row for row in rows}[_FOOD]["budget"]


async def _boards_say(db: AsyncSession) -> float:
    boards = [(await budget_rollover.board_with_standing_budgets(db, month_key=m))[_FOOD] for m in _MONTHS]
    return float(sum(b.budgeted_amount.amount for b in boards) + boards[0].opening_balance.amount)


@_IN_APRIL
async def test_an_empty_month_in_the_middle_keeps_its_budget(db_session: AsyncSession) -> None:
    await _seed(db_session, (date(2026, 1, 10), -100.0), (date(2026, 3, 10), -50.0))
    assert await _budget(db_session) == pytest.approx(1500.0)
    assert await _budget(db_session) == pytest.approx(await _boards_say(db_session))


@_IN_APRIL
async def test_an_empty_month_at_the_end_keeps_its_budget(db_session: AsyncSession) -> None:
    await _seed(db_session, (date(2026, 1, 10), -100.0), (date(2026, 2, 10), -50.0))
    assert await _budget(db_session) == pytest.approx(1500.0)
    assert await _budget(db_session) == pytest.approx(await _boards_say(db_session))
