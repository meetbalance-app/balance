"""The report builder's envelope asks as much for twelve months as for one (#1597).

`budget_vs_actual_envelope` walked the board once for every month of its range, each walk paying
for its categories, its anchors and the months of history. It reads every month of the range from
one walk now (`budget_rollover.boards_with_standing_budgets`, #1532). This holds the acceptance: the
statements the dataset sends do not depend on how many months it covers, and the amounts are the
board's, compared with a tolerance as money is (ADR-0003).
"""
from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.budget_envelope import BudgetEnvelope
from app.models.category import Category
from app.models.transaction import Transaction
from app.services.report_planner import _dataset_for_widget
from tests.conftest import test_engine

pytestmark = pytest.mark.asyncio

GROCERIES = "cat_groceries"


async def _a_year_of_groceries(db: AsyncSession) -> None:
    """Groceries budgeted 300 with an envelope row in every month of 2025 and 100 + i spent in month
    i; every other budget off, since the test database ships budgeted categories."""
    db.add(Account(id="acc_1597_env", iban="NL91ENVE0000015970", name="Payment", balance=0.0,
                   currency="EUR", is_active=True, is_manual=False, is_own_account=True))
    for category in (await db.execute(select(Category))).scalars().all():
        category.monthly_budget = 300.0 if category.id == GROCERIES else 0.0
    await db.flush()
    for index in range(12):
        month, day = f"2025-{index + 1:02d}", date(2025, index + 1, 10)
        db.add(BudgetEnvelope(id=f"env_1597_{month}", month_key=month, category_id=GROCERIES,
                              budgeted_amount=300.0, status="open"))
        db.add(Transaction(id=f"txn_1597_{index}", account_id="acc_1597_env", booking_date=day,
                           value_date=day, amount=-(100.0 + index), currency="EUR",
                           category_id=GROCERIES, is_internal_transfer=False))
    await db.commit()


async def _envelope(db: AsyncSession, from_date: date) -> tuple[int, dict[str, Any]]:
    """The SELECTs the dataset sent from ``from_date`` to the end of 2025, and Groceries' row."""
    db.expunge_all()  # neither range inherits the rows the other one loaded
    selects = {"n": 0}

    def _on_exec(conn, cursor, statement, params, context, executemany):  # noqa: ANN001 — SQLAlchemy's event signature, untyped by the library
        if statement.lstrip().upper().startswith("SELECT"):
            selects["n"] += 1

    event.listen(test_engine.sync_engine, "before_cursor_execute", _on_exec)
    try:
        rows = await _dataset_for_widget(
            db=db, datasource_key="budget_vs_actual_envelope", from_date=from_date,
            to_date=date(2025, 12, 31), dimensions=["category"], metrics=["budget", "actual"],
            merged_filters={},
        )
    finally:
        event.remove(test_engine.sync_engine, "before_cursor_execute", _on_exec)
    return selects["n"], next(row for row in rows if row["category_id"] == GROCERIES)


async def test_the_report_envelope_asks_as_much_for_twelve_months_as_for_one(
    db_session: AsyncSession,
) -> None:
    await _a_year_of_groceries(db_session)

    await _envelope(db_session, date(2025, 12, 1))  # whatever a first call pays once, it pays here
    one_month, december = await _envelope(db_session, date(2025, 12, 1))
    twelve_months, year = await _envelope(db_session, date(2025, 1, 1))

    assert one_month == twelve_months, f"{one_month} SELECTs for one month, {twelve_months} for twelve"
    # December: 111 spent against its own 300 and the 2,145 January to November left over. The
    # year: 1,266 spent against twelve times 300, nothing carried into January.
    assert (december["actual"], december["budget"]) == (pytest.approx(111.0), pytest.approx(2445.0))
    assert (year["actual"], year["budget"]) == (pytest.approx(1266.0), pytest.approx(3600.0))
