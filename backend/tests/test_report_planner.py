"""The budget block gives every budgeted envelope its row, booked or not (#1986).

`budget_vs_actual_envelope` made its rows from bookings alone. Under the default dimensions, month
and category, a month without a booking and an envelope that spent nothing had no row, though the
board budgets them. The fixture: Food carries 300 a month and spends 100 in January, Rent carries
800 and spends nothing; the report runs January to February.
"""
from __future__ import annotations

from datetime import date
from typing import Any

import pytest
import time_machine
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.app_setting import AppSetting
from app.models.budget_envelope import BudgetEnvelope
from app.models.category import Category
from app.models.transaction import Transaction
from app.services import budget_envelopes, budget_rollover
from app.services.report_planner import _dataset_for_widget
from app.services.report_scope import ReportFilter, scope_for_datasource

pytestmark = pytest.mark.asyncio

_FOOD, _RENT = "cat_1986_food", "cat_1986_rent"
# In March, with neither month of the report recorded yet, the plan stands in both: a recorded past
# month without its envelope row assigns 0 (#2260).
_IN_MARCH = time_machine.travel("2026-03-15 12:00:00", tick=False)


async def _seed(db: AsyncSession) -> None:
    # The test database ships budgeted categories; the board would hold theirs too.
    for category in (await db.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
    db.add_all([
        Account(id="acc_1986", iban="NL00ENVE0000019861", name="Current", balance=0.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True),
        Category(id=_FOOD, name="Food 1986", monthly_budget=300.0),
        Category(id=_RENT, name="Rent 1986", monthly_budget=800.0),
        AppSetting(key=budget_envelopes.PLANS_RECORDED_KEY, value="2025-12"),
    ])
    await db.flush()
    db.add_all([
        # January's row starts Food's walk there, so February opens with what January left.
        BudgetEnvelope(
            id="env_1986_food_jan", month_key="2026-01", category_id=_FOOD, opening_balance=0.0,
            budgeted_amount=300.0, spent_amount=100.0, closing_balance=200.0, rollover_in=0.0,
            rollover_out=0.0, status="closed",
        ),
        Transaction(
            id="t_1986_food", account_id="acc_1986", booking_date=date(2026, 1, 10),
            value_date=date(2026, 1, 10), amount=-100.0, currency="EUR", category_id=_FOOD,
            counterparty_name="Shop", is_internal_transfer=False,
        ),
    ])
    await db.commit()


async def _rows(db: AsyncSession, report_filter: ReportFilter | None = None) -> dict[tuple[str, str], Any]:
    scoped = await scope_for_datasource(
        db, "budget_vs_actual_envelope", report_filter=report_filter or ReportFilter()
    )
    rows = await _dataset_for_widget(
        db=db, datasource_key="budget_vs_actual_envelope",
        from_date=date(2026, 1, 1), to_date=date(2026, 2, 28), dimensions=[],
        metrics=["budget", "actual", "variance", "transaction_count"], merged_filters={},
        scoped=scoped,
    )
    return {(row["month"], row["category_id"]): row for row in rows}


async def _board_budget(db: AsyncSession, month_key: str, category_id: str) -> float:
    month = (await budget_rollover.board_with_standing_budgets(db, month_key=month_key))[category_id]
    return float(month.budgeted_amount.amount + month.opening_balance.amount)


@_IN_MARCH
async def test_an_envelope_with_a_budget_and_nothing_spent_has_its_row(db_session: AsyncSession) -> None:
    await _seed(db_session)

    rows = await _rows(db_session)

    rent = rows.get(("2026-01", _RENT))
    assert rent is not None, "an envelope the board budgets has its row with nothing spent"
    assert rent["category"] == "Rent 1986"
    assert rent["budget"] == pytest.approx(800.0)
    assert rent["budget"] == pytest.approx(await _board_budget(db_session, "2026-01", _RENT))
    assert rent["actual"] == 0, "nothing spent is a measured 0, not a figure withheld"
    assert rent["variance"] == pytest.approx(800.0)
    assert rent["transaction_count"] == 0


@_IN_MARCH
async def test_an_empty_month_has_its_row(db_session: AsyncSession) -> None:
    await _seed(db_session)

    rows = await _rows(db_session)

    food = rows.get(("2026-02", _FOOD))
    assert food is not None, "a month without a booking keeps the envelope's row"
    assert food["budget"] == pytest.approx(500.0), "200 carried in from January + 300 assigned"
    assert food["budget"] == pytest.approx(await _board_budget(db_session, "2026-02", _FOOD))
    assert food["actual"] == 0
    assert food["transaction_count"] == 0
    assert rows[("2026-01", _FOOD)]["actual"] == pytest.approx(100.0)
    assert set(rows) == {(m, c) for m in ("2026-01", "2026-02") for c in (_FOOD, _RENT)}


@_IN_MARCH
async def test_the_span_view_of_the_preset_has_the_untouched_envelope_too(
    db_session: AsyncSession,
) -> None:
    await _seed(db_session)

    rows = await _dataset_for_widget(
        db=db_session, datasource_key="budget_vs_actual_envelope",
        from_date=date(2026, 1, 1), to_date=date(2026, 2, 28), dimensions=["category"],
        metrics=["budget", "actual"], merged_filters={},
    )
    by_id = {row["category_id"]: row for row in rows}

    assert set(by_id) == {_FOOD, _RENT}
    assert by_id[_RENT]["budget"] == pytest.approx(1600.0), "800 in each of the two months"
    assert by_id[_RENT]["actual"] == 0


@_IN_MARCH
async def test_an_envelope_the_report_filter_leaves_out_stays_out(db_session: AsyncSession) -> None:
    await _seed(db_session)

    rows = await _rows(db_session, ReportFilter(exclude_category_ids=(_RENT,)))

    assert set(rows) == {("2026-01", _FOOD), ("2026-02", _FOOD)}


@_IN_MARCH
async def test_a_month_the_board_budgets_at_zero_makes_no_row(db_session: AsyncSession) -> None:
    await _seed(db_session)
    db_session.add(BudgetEnvelope(
        id="env_1986_rent_feb", month_key="2026-02", category_id=_RENT, opening_balance=0.0,
        budgeted_amount=0.0, spent_amount=0.0, closing_balance=0.0, rollover_in=0.0,
        rollover_out=0.0, status="open",
    ))
    await db_session.commit()

    rows = await _rows(db_session)

    assert ("2026-01", _RENT) in rows
    assert ("2026-02", _RENT) not in rows, "a budget of 0 that month makes no row; a booking would"
