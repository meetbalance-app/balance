"""Phase-3 auditable-numbers (Part 2, item 6): month-close rollups carry backend-only traces.

The close-preview totals (``total_pre_close_balance``, ``total_rollover_out``) and the close-month
``rolled_over_total`` each ship a reconciling FigureTrace — backend-only (the reconciliation IS the
auditability; the close modal already renders the full per-envelope table, so no popover). The totals
are **net signed sums**: a surplus is positive, a carried deficit negative (only when carry_deficit is
set) — the trace's signed per-envelope steps make that explicit.
"""
from datetime import date, datetime

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import MONEY_EPSILON
from app.core.money import from_minor
from app.models.account import Account
from app.models.app_setting import AppSetting
from app.models.category import Category
from app.models.transaction import Transaction
from app.services import budget_envelopes

# May has ended and its recording has not run, as when the recording writes its plan: a recorded
# past month without its row reads 0 assigned (#2260), and a recording of one writes 0.
_IN_JUNE = "2026-06-20 12:00:00"


def _account(account_id: str) -> Account:
    return Account(
        id=account_id, iban=f"NL91CLS{account_id[-11:].upper():0>11}", name="Close-flow account",
        balance=0.0, currency="EUR", is_active=True, is_manual=False, is_own_account=True,
    )


def test_build_envelope_close_traced_reconciles_with_signed_amounts():
    # A surplus (+300) net of a carried deficit (-50) → net 250; signed steps reconcile exactly.
    trace = budget_envelopes.build_envelope_close_traced(
        figure_id=budget_envelopes.ROLLOVER_OUT_FIGURE_ID,
        entries=[("cat_a", "A", from_minor(30000, "EUR")), ("cat_b", "B", from_minor(-5000, "EUR"))],
        total=from_minor(25000, "EUR"),
        computed_at=datetime(2026, 6, 20),
        noun="rollover",
        base="EUR",
    )
    assert trace.figure_id == "budget.total_rollover_out"
    assert trace.result == pytest.approx(250.0)
    assert sum(s.result for s in trace.steps) == pytest.approx(250.0, abs=1e-9)
    assert trace.reconciles()


@pytest.mark.asyncio
@time_machine.travel(_IN_JUNE, tick=False)
async def test_close_preview_and_close_month_emit_reconciling_traces(
    client: AsyncClient, db_session: AsyncSession
):
    account = _account("acc_closeflow")
    db_session.add(account)
    db_session.add(AppSetting(key=budget_envelopes.PLANS_RECORDED_KEY, value="2026-04"))
    # Every envelope's surplus rolls since #1774, so groceries (budget 400) is left the one budget:
    # the seed's other budgets would roll theirs into the totals below.
    for category in (await db_session.execute(select(Category))).scalars().all():
        if category.id != "cat_groceries":
            category.monthly_budget = 0.0
    await db_session.flush()
    db_session.add(
        Transaction(id="txn_closeflow_may", account_id=account.id, booking_date=date(2026, 5, 15),
                    amount=-100.0, currency="EUR", category_id="cat_groceries"),
    )
    await db_session.commit()
    # May's plan, as its recording writes it: the preview counts the rows the close closes, and
    # neither writes one (#1643, #1655).
    await budget_envelopes.record_month_plan(db_session, "2026-05")
    await db_session.commit()

    preview = (
        await client.get(
            "/api/v1/budgets/envelopes/close-preview",
            params={"month_key": "2026-05", "carry_deficit": False},
        )
    ).json()

    # Both preview totals carry a reconciling trace that ties to the emitted total.
    for field, figure_id, emitted in (
        ("total_pre_close_balance_trace", "budget.total_pre_close_balance", preview["total_pre_close_balance"]),
        ("total_rollover_out_trace", "budget.total_rollover_out", preview["total_rollover_out"]),
    ):
        trace = preview[field]
        assert trace is not None and trace["figure_id"] == figure_id
        assert abs(sum(s["result"] for s in trace["steps"]) - trace["result"]) <= MONEY_EPSILON
        assert trace["result"] == pytest.approx(emitted, abs=MONEY_EPSILON)

    # Groceries' €300 surplus is the rolled amount.
    assert preview["total_rollover_out"] == pytest.approx(300.0, abs=MONEY_EPSILON)

    close = (
        await client.post(
            "/api/v1/budgets/envelopes/close-month",
            json={"month_key": "2026-05", "carry_deficit": False},
        )
    ).json()
    trace = close["rolled_over_total_trace"]
    assert trace is not None and trace["figure_id"] == "budget.rolled_over_total"
    assert abs(sum(s["result"] for s in trace["steps"]) - trace["result"]) <= MONEY_EPSILON
    assert trace["result"] == pytest.approx(close["rolled_over_total"], abs=MONEY_EPSILON)
    assert close["rolled_over_total"] == pytest.approx(300.0, abs=MONEY_EPSILON)
