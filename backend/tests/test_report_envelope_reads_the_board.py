"""The report builder's envelope dataset takes the opening the board shows (#1335).

`budget_vs_actual_envelope` added the stored `opening_balance` column to the month's assignment.
The board has shown the DERIVED opening since B2, so the report's budget and the board's disagreed
wherever the two openings did. The fixture carries 80 in from last month and poisons this month's
stored opening with 9999, a figure no reading of the data supports.
"""
from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.budget_envelope import BudgetEnvelope
from app.models.category import Category
from app.models.transaction import Transaction
from app.services.report_planner import _dataset_for_widget

pytestmark = pytest.mark.asyncio


async def test_the_budget_is_the_derived_opening_plus_the_assignment(db_session: AsyncSession) -> None:
    for category in (await db_session.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
    db_session.add_all([
        Account(id="acc_1335", iban="NL00REPB0000013351", name="Current", balance=0.0, currency="EUR",
                is_active=True, is_manual=False, is_own_account=True),
        Category(id="cat_1335", name="Groceries 1335", monthly_budget=100.0),
    ])
    await db_session.flush()
    db_session.add_all([
        BudgetEnvelope(id="env_1335_may", month_key="2026-05", category_id="cat_1335", opening_balance=0.0,
                       budgeted_amount=80.0, spent_amount=0.0, closing_balance=80.0, rollover_in=0.0,
                       rollover_out=0.0, status="closed"),
        BudgetEnvelope(id="env_1335_jun", month_key="2026-06", category_id="cat_1335", opening_balance=9999.0,
                       budgeted_amount=100.0, spent_amount=30.0, closing_balance=10069.0, rollover_in=0.0,
                       rollover_out=0.0, status="closed"),
        Transaction(id="t_1335", account_id="acc_1335", booking_date=date(2026, 6, 10), amount=-30.0,
                    currency="EUR", category_id="cat_1335"),
    ])
    await db_session.commit()

    rows = await _dataset_for_widget(
        db=db_session, datasource_key="budget_vs_actual_envelope",
        from_date=date(2026, 6, 1), to_date=date(2026, 6, 30), dimensions=["category"],
        metrics=["budget", "actual", "variance"], merged_filters={},
    )
    row = next(r for r in rows if r["category"] == "Groceries 1335")
    assert row["budget"] == pytest.approx(180.0), "80 carried in + 100 assigned, never 9999 + 100"
    assert row["actual"] == pytest.approx(30.0)
