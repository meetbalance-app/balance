"""Phase-2 auditable-numbers: the envelope board's total_available carries a reconciling trace.

``total_available == total_opening + total_budgeted - total_spent`` at the aggregate level. The
trace's three signed macro steps use the board's own rounded totals (so they equal the displayed
tiles); since #1849 every term is exact in the base, so the steps add up with no rounding step and
a difference is refused. The endpoint test also confirms the board totals reconcile to the
per-envelope rows (so total_budgeted / total_spent are auditability-covered too).
"""
from datetime import date, datetime
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import MONEY_EPSILON
from app.core.money import Money
from app.models.account import Account
from app.models.transaction import Transaction
from app.services import budget_envelopes

_NOW = datetime(2026, 6, 20, 9, 0, 0)


def _steps_sum(trace) -> float:
    return sum(step.result for step in trace.steps)


def _eur(amount: float) -> Money:
    return Money(Decimal(repr(amount)), "EUR")


@pytest.mark.parametrize(
    "opening, budgeted, spent, available",
    [
        (0.0, 400.0, 120.0, 280.0),   # clean, no residual
        (50.0, 400.0, 220.5, 229.5),  # carry-in present
        (0.0, 100.0, 150.0, -50.0),   # overspent -> negative available
    ],
)
def test_board_available_trace_reconciles_exactly(opening, budgeted, spent, available):
    trace = budget_envelopes.build_board_available_traced(
        total_opening=_eur(opening),
        total_budgeted=_eur(budgeted),
        total_spent=_eur(spent),
        total_available=_eur(available),
        envelope_count=3,
        computed_at=_NOW,
        base="EUR",
    )
    assert trace.figure_id == "budget.total_available"
    assert trace.result == pytest.approx(available)
    # Steps reconcile to the emitted total EXACTLY.
    assert _steps_sum(trace) == pytest.approx(available, abs=1e-9)
    assert trace.reconciles()
    # The macro steps equal the board's own totals (spent is signed negative).
    by_op = {s.op: s.result for s in trace.steps}
    assert by_op["opening"] == pytest.approx(opening)
    assert by_op["budgeted"] == pytest.approx(budgeted)
    assert by_op["spent"] == pytest.approx(-spent)
    assert trace.flags == []


def test_board_available_trace_refuses_a_cent_its_terms_do_not_hold():
    # opening+budgeted-spent = 230.00; a total_available off by a cent is no longer absorbed by a
    # rounding step (#1849): every term is exact, so the difference is a sum made differently.
    with pytest.raises(ValueError, match="miss the figure"):
        budget_envelopes.build_board_available_traced(
            total_opening=_eur(50.0),
            total_budgeted=_eur(400.0),
            total_spent=_eur(220.0),
            total_available=_eur(230.01),
            envelope_count=2,
            computed_at=_NOW,
            base="EUR",
        )


@pytest.mark.asyncio
async def test_envelope_board_emits_reconciling_available_trace(
    client: AsyncClient, db_session: AsyncSession
):
    account = Account(
        id="acc_avail_trace",
        iban="NL91BUDGETAVAIL01",
        name="Budget avail",
        balance=0.0,
        currency="EUR",
        is_active=True,
        is_manual=False,
        is_own_account=True,
    )
    db_session.add(account)
    await db_session.flush()
    db_session.add(
        Transaction(
            id="txn_avail_trace",
            account_id=account.id,
            booking_date=date(2026, 6, 12),
            value_date=date(2026, 6, 12),
            amount=-120.0,
            currency="EUR",
            category_id="cat_groceries",
        )
    )
    await db_session.commit()

    resp = await client.get("/api/v1/budgets/envelopes", params={"month_key": "2026-06"})
    assert resp.status_code == 200
    body = resp.json()

    trace = body["total_available_trace"]
    assert trace is not None
    assert trace["figure_id"] == "budget.total_available"
    # Invariant (2): the emitted number equals the trace it ships with.
    assert trace["result"] == pytest.approx(body["total_available"], abs=MONEY_EPSILON)
    # Invariant (1) over the wire: the steps reproduce the result.
    assert abs(sum(s["result"] for s in trace["steps"]) - trace["result"]) <= MONEY_EPSILON
    # The trace's macro steps tie the OTHER two board totals to the envelope rows.
    by_op = {s["op"]: s["result"] for s in trace["steps"]}
    assert by_op["budgeted"] == pytest.approx(body["total_budgeted"], abs=MONEY_EPSILON)
    assert by_op["spent"] == pytest.approx(-body["total_spent"], abs=MONEY_EPSILON)
    # And the board totals reconcile to the per-envelope items.
    assert body["total_budgeted"] == pytest.approx(
        round(sum(i["budgeted_amount"] for i in body["items"]), 2), abs=MONEY_EPSILON
    )
    assert body["total_spent"] == pytest.approx(
        round(sum(i["spent_amount"] for i in body["items"]), 2), abs=MONEY_EPSILON
    )
    assert body["total_available"] == pytest.approx(
        round(sum(i["available_amount"] for i in body["items"]), 2), abs=MONEY_EPSILON
    )
