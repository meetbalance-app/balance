"""Audit 13, area h6 (DRL): a report envelope row's transaction count and the rows its drilldown lists.

`budget_vs_actual_envelope` adds a booking's id to its row's `transaction_count` for every part
that reaches the envelope, BEFORE it asks whether the part went out (report_planner.py, the
`_transactions.add` above `if minor is None or minor < 0`), while `actual` sums only what went
out. The row's drilldown is expense-focused (`_EXPENSE_FOCUSED_DRILLDOWN_DATASOURCES`, `amount < 0`).
So a refund is one of the row's "transactions" and is not among the rows a click on it lists.
"""

from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction
from app.services.report_planner import _dataset_for_widget

pytestmark = pytest.mark.asyncio

_FOOD = "cat_drl_rpt_food"


def _row(tid: str, day: date, amount: float) -> Transaction:
    return Transaction(
        id=tid, account_id="acc_drl_rpt", booking_date=day, value_date=day, amount=amount,
        currency="EUR", category_id=_FOOD, counterparty_name="Shop", is_internal_transfer=False,
    )


async def test_the_rows_under_an_envelope_row_are_as_many_as_its_transaction_count(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)
    for category in (await db_session.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
    db_session.add_all([
        Account(id="acc_drl_rpt", iban="NL00DRLR0000000001", name="Current", balance=0.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True),
        Category(id=_FOOD, name="Food DRL", monthly_budget=300.0),
    ])
    await db_session.flush()
    db_session.add_all([
        _row("t_drl_rpt_1", date(2026, 6, 5), -20.0),
        _row("t_drl_rpt_2", date(2026, 6, 9), -40.0),
        _row("t_drl_rpt_back", date(2026, 6, 12), 10.0),  # a refund from the shop
    ])
    await db_session.commit()

    rows = await _dataset_for_widget(
        db=db_session, datasource_key="budget_vs_actual_envelope",
        from_date=date(2026, 6, 1), to_date=date(2026, 6, 30), dimensions=["category"],
        metrics=["actual", "transaction_count"], merged_filters={},
    )
    food = next(row for row in rows if row["category_id"] == _FOOD)
    assert food["actual"] == pytest.approx(60.0)

    response = await client.post(
        "/api/v1/reports/drilldown",
        json={
            "datasource_key": "budget_vs_actual_envelope", "widget_id": "w1",
            "dimensions": ["category"], "from_date": "2026-06-01", "to_date": "2026-06-30",
            "runtime_filters": {}, "datasource_filters": {},
            "selected_row": {"category": "Food DRL", "category_id": _FOOD}, "limit": 50,
        },
    )
    assert response.status_code == 200, response.text
    listed = response.json()
    ids = sorted(row["id"] for row in listed["rows"])
    assert food["transaction_count"] == listed["total_rows"], (
        f"The report's Food DRL row says {food['transaction_count']} transactions and € "
        f"{food['actual']:.2f} actual; a click on it lists {listed['total_rows']} rows {ids}: the "
        "refund is counted as one of the row's transactions and is not among the rows it opens"
    )
    assert food["transaction_count"] == 2 and ids == ["t_drl_rpt_1", "t_drl_rpt_2"], (food, ids)
