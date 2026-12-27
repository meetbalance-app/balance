"""D6 auditable-numbers: the category donut's total_spend reconciles to the KPI Expenses.

D6 gives the category breakdown an explicit Uncategorized remainder so the donut (and the cashflow
waterfall) reconcile exactly to total_expenses_month — closing the "two expenses numbers on one
dashboard" gap (R1). The endpoint response is now CategoryBreakdownResponse:
``grand_total`` (categorized) + ``uncategorized_total`` == ``total_spend`` == KPI Expenses (within
MONEY_EPSILON), with a ``total_spend_trace`` that reconciles.
"""
from datetime import date, datetime

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints._dashboard_helpers import build_category_spend_trace
from app.core.constants import MONEY_EPSILON
from app.models.account import Account
from app.models.transaction import Transaction
from app.schemas.figure_trace import FLAG_UNCATEGORIZED_RESIDUAL
from app.services import exact_figures

_PERIOD = {"from_date": "2026-06-01", "to_date": "2026-06-30"}


def _eb_account(account_id: str) -> Account:
    return Account(
        id=account_id,
        iban=f"NL91CAT{account_id[-11:].upper():0>11}",
        name="Category-trace account",
        balance=0.0,
        currency="EUR",
        is_active=True,
        is_manual=False,
        is_own_account=True,
    )


def _eur(value: float):
    return exact_figures.read(value, "EUR")


def test_build_category_spend_trace_reconciles_and_flags_residual():
    trace = build_category_spend_trace(
        base="EUR",
        grand_total=_eur(120.0),
        uncategorized_total=_eur(50.0),
        total_spend=_eur(170.0),
        category_count=1,
        uncategorized_residual=False,
        computed_at=datetime(2026, 6, 20),
    )
    assert trace.figure_id == "dashboard.total_spend"
    assert trace.result == pytest.approx(170.0)
    assert sum(s.result for s in trace.steps) == pytest.approx(170.0, abs=1e-9)
    assert trace.reconciles()
    assert {s.op for s in trace.steps} == {"categorized", "uncategorized"}
    assert trace.flags == []
    # A fully-categorized period emits only the categorized step (no noise uncategorized step).
    all_categorized = build_category_spend_trace(
        base="EUR",
        grand_total=_eur(80.0),
        uncategorized_total=_eur(0.0),
        total_spend=_eur(80.0),
        category_count=2,
        uncategorized_residual=False,
        computed_at=datetime(2026, 6, 20),
    )
    assert [s.op for s in all_categorized.steps] == ["categorized"]
    assert all_categorized.reconciles()
    # The residual flag self-declares when the remainder diverges from real uncategorized spend.
    flagged = build_category_spend_trace(
        base="EUR",
        grand_total=_eur(100.0),
        uncategorized_total=_eur(20.0),
        total_spend=_eur(120.0),
        category_count=2,
        uncategorized_residual=True,
        computed_at=datetime(2026, 6, 20),
    )
    assert FLAG_UNCATEGORIZED_RESIDUAL in flagged.flags


@pytest.mark.asyncio
async def test_donut_total_spend_reconciles_to_kpi_expenses(
    client: AsyncClient, db_session: AsyncSession
):
    account = _eb_account("acc_catspend")
    db_session.add(account)
    await db_session.flush()
    db_session.add_all(
        [
            Transaction(id="cat_exp_categorized", account_id=account.id, booking_date=date(2026, 6, 10),
                        amount=-120.0, currency="EUR", category_id="cat_groceries", is_internal_transfer=False),
            Transaction(id="cat_exp_uncategorized", account_id=account.id, booking_date=date(2026, 6, 12),
                        amount=-50.0, currency="EUR", category_id=None, is_internal_transfer=False),
        ]
    )
    await db_session.commit()

    cats = (await client.get("/api/v1/dashboard/categories", params=_PERIOD)).json()
    summary = (await client.get("/api/v1/dashboard/summary", params=_PERIOD)).json()

    kpi_expenses = summary["total_expenses_month"]
    assert kpi_expenses == pytest.approx(170.0, abs=MONEY_EPSILON)

    # Donut total reconciles to the KPI Expenses (within MONEY_EPSILON) — the R1 unification.
    assert cats["total_spend"] == pytest.approx(kpi_expenses, abs=MONEY_EPSILON)
    # The two fields tie out to total_spend exactly.
    assert cats["grand_total"] + cats["uncategorized_total"] == pytest.approx(cats["total_spend"], abs=1e-9)
    # The uncategorized remainder equals the real uncategorized spend.
    assert cats["grand_total"] == pytest.approx(120.0, abs=MONEY_EPSILON)
    assert cats["uncategorized_total"] == pytest.approx(50.0, abs=MONEY_EPSILON)
    # items are categorized-only — no synthetic uncategorized row leaks into the list consumers.
    assert all(item["category_id"] != "cat_uncategorized" for item in cats["items"])
    assert any(item["category_id"] == "cat_groceries" for item in cats["items"])

    # The trace reconciles to total_spend and self-declares no residual (clean uncategorized).
    trace = cats["total_spend_trace"]
    assert trace is not None
    assert trace["figure_id"] == "dashboard.total_spend"
    assert abs(sum(s["result"] for s in trace["steps"]) - trace["result"]) <= MONEY_EPSILON
    assert trace["result"] == pytest.approx(cats["total_spend"], abs=MONEY_EPSILON)
    assert FLAG_UNCATEGORIZED_RESIDUAL not in trace["flags"]


@pytest.mark.asyncio
async def test_all_categorized_has_zero_uncategorized(client: AsyncClient, db_session: AsyncSession):
    account = _eb_account("acc_catallcat")
    db_session.add(account)
    await db_session.flush()
    db_session.add(
        Transaction(id="cat_all_categorized", account_id=account.id, booking_date=date(2026, 6, 8),
                    amount=-80.0, currency="EUR", category_id="cat_groceries", is_internal_transfer=False),
    )
    await db_session.commit()

    cats = (await client.get("/api/v1/dashboard/categories", params=_PERIOD)).json()
    assert cats["uncategorized_total"] == pytest.approx(0.0, abs=MONEY_EPSILON)
    assert cats["grand_total"] == pytest.approx(cats["total_spend"], abs=MONEY_EPSILON)
