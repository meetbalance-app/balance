"""Phase-1 auditable-numbers: the Safe-to-spend headline carries a reconciling trace.

The headline is ``buffer - upcoming_bills``. The trace's two signed steps are the card's displayed
fields, each operand read onto the base's grid once (as the endpoint reads them), and since #1849
the headline is their exact difference: the steps reconcile to the emitted figure **exactly** (not
merely within tolerance), with no rounding left to absorb. It carries no fallback flag: a currency
the buffer cannot convert is withheld, never valued 1:1 (#1729, #1783). The builders run with EUR
and with USD as the base, and so does the endpoint.
"""
from datetime import datetime

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import MONEY_EPSILON
from app.models.account import Account
from app.models.exchange_rate import ExchangeRate
from app.services import exact_figures, safe_to_spend
from tests.conftest import USD_QUOTE, USD_RATE, BaseCurrency

_NOW = datetime(2026, 6, 19, 9, 30, 0)


def _steps_sum(trace) -> float:
    return sum(step.result for step in trace.steps)


def _read(value: float, base: str):
    figure = exact_figures.read(value, base)
    assert figure is not None
    return figure


def _float(figure) -> float | None:
    return None if figure is None else float(figure.amount)


@pytest.mark.parametrize("base", ["EUR", "USD"])
@pytest.mark.parametrize(
    "buffer, bills",
    [
        (3200.0, 850.0),      # clean, no residual
        (3200.005, 849.994),  # each operand rounds independently
        (100.0, 0.0),         # no bills
        (500.0, 900.0),       # negative safe-to-spend (a warning)
    ],
)
def test_safe_to_spend_trace_reconciles_exactly(buffer, bills, base):
    res, trace = safe_to_spend.build_safe_to_spend_traced_in_base(
        base=base,
        buffer=_read(buffer, base),
        upcoming_bills=_read(bills, base),
        remaining_days=12,
        monthly_burn=_read(2100.0, base),
        card_balances_due=_read(0.0, base),
        computed_at=_NOW,
        buffer_account_count=2,
        bills_count=3,
    )
    assert trace.figure_id == "dashboard.safe_to_spend"
    assert trace.currency == base
    assert trace.result == _float(res.safe_to_spend)
    # Steps reconcile to the emitted, rounded headline EXACTLY.
    assert _steps_sum(trace) == pytest.approx(_float(res.safe_to_spend), abs=1e-9)
    assert trace.reconciles()
    # The buffer/bills steps equal the card's own displayed (rounded) fields.
    buffer_step = next(s for s in trace.steps if s.op == "buffer")
    bills_step = next(s for s in trace.steps if s.op == "upcoming_bills")
    assert buffer_step.result == _float(res.buffer)
    assert bills_step.result == -float(res.upcoming_bills.amount)
    assert trace.flags == []


@pytest.mark.parametrize("base", ["EUR", "USD"])
def test_safe_to_spend_rounding_adjustment_step_ties_out(base):
    # Operands whose independent rounding left a cent-level residual, which an explicit
    # rounding-adjustment step used to absorb. The headline is the rounded operands' exact
    # difference now (#1849), so there is no residual and no such step; the trace reconciles exactly.
    res, trace = safe_to_spend.build_safe_to_spend_traced_in_base(
        base=base,
        buffer=_read(10.005, base),
        upcoming_bills=_read(0.005, base),
        remaining_days=5,
        monthly_burn=_read(0.0, base),
        card_balances_due=_read(0.0, base),
        computed_at=_NOW,
        buffer_account_count=1,
        bills_count=1,
    )
    assert res.safe_to_spend == res.buffer - res.upcoming_bills
    has_adj_step = any(s.op == "rounding_adjustment" for s in trace.steps)
    assert not has_adj_step
    assert _steps_sum(trace) == pytest.approx(_float(res.safe_to_spend), abs=1e-9)
    assert trace.reconciles()


@pytest.mark.asyncio
async def test_safe_to_spend_endpoint_emits_reconciling_trace(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
):
    db_session.add(ExchangeRate(currency="USD", rate=USD_RATE, quote=str(USD_QUOTE), source="ecb"))
    db_session.add(
        Account(
            id="acc_sts_trace", iban="NL00SAFESPEND0001", name="Main", balance=3000.0,
            currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    await db_session.commit()

    resp = await client.get("/api/v1/dashboard/safe-to-spend")
    assert resp.status_code == 200
    body = resp.json()

    trace = body["safe_to_spend_trace"]
    assert trace is not None
    assert trace["figure_id"] == "dashboard.safe_to_spend"
    assert (trace["currency"], body["buffer"]) == (base_currency.code, base_currency.of(3000.0))
    # Invariant (2): the emitted number equals the trace it ships with.
    assert trace["result"] == pytest.approx(body["safe_to_spend"], abs=MONEY_EPSILON)
    # Invariant (1) over the wire: the steps reproduce the result.
    assert abs(sum(s["result"] for s in trace["steps"]) - trace["result"]) <= MONEY_EPSILON
    # Buffer with no known bills: the buffer step equals the emitted buffer.
    buffer_step = next(s for s in trace["steps"] if s["op"] == "buffer")
    assert buffer_step["result"] == pytest.approx(body["buffer"], abs=MONEY_EPSILON)
