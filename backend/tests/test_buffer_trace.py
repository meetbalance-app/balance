"""Phase-2 auditable-numbers: the Safe-to-spend buffer carries a reconciling trace.

Mirrors ``test_cashflow_trace`` for the buffer figure. The two enforcement invariants hold
(see :meth:`FigureTrace.reconciles`):
  (1) the trace's per-currency steps reproduce its result; and
  (2) the number the endpoint emits (``SafeToSpend.buffer``) equals the trace it ships with.
Plus: the per-currency ``steps`` (built from an independent breakdown query) reconcile to the
authoritative ``money_agg.sum_by_currency_in_base`` total, a missing quote withholds the figure,
and manual savings accounts are excluded from the buffer.

The tests of the figure itself run with EUR and with USD as the installation's base
(`base_currency`, #1849): the euro balances at 1.25 dollars to the euro.
"""
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import MONEY_EPSILON
from app.core.money import Money
from app.models.account import Account
from app.models.exchange_rate import ExchangeRate
from app.services import buffer, money_agg
from app.services.exact_figures import Conversion
from tests.conftest import BaseCurrency

_EUR_ONLY = Conversion("EUR", {"EUR": Decimal(1)}, {})


def _payment_account(account_id: str, *, balance: float, currency: str = "EUR") -> Account:
    return Account(
        id=account_id,
        iban=f"NL91BUF{account_id[-11:].upper():0>11}",
        name="Buffer-trace account",
        balance=balance,
        currency=currency,
        is_active=True,
        is_manual=False,
        is_own_account=True,
    )


@pytest.mark.asyncio
async def test_buffer_trace_reconciles_and_agrees_with_money_agg(
    db_session: AsyncSession, base_currency: BaseCurrency
):
    db_session.add_all(
        [
            _payment_account("acc_buf_a", balance=2500.0),
            _payment_account("acc_buf_b", balance=1200.5),
        ]
    )
    await db_session.commit()

    value, trace = await buffer.compute_buffer_in_base(db_session, *base_currency.conversion)

    # Hand oracle: 2500 + 1200.5 = 3700.5 euros, 4625.625 dollars at 1.25, rounded once.
    assert value == Money(Decimal({"EUR": "3700.50", "USD": "4625.63"}[base_currency.code]), base_currency.code)
    assert trace.figure_id == "dashboard.buffer"
    assert trace.currency == base_currency
    # Invariant (1): the steps reproduce the result.
    assert trace.reconciles()
    assert trace.result is not None and Decimal(repr(trace.result)) == value.amount
    # The emitted total equals the authoritative (guarded) money_agg helper — the per-currency
    # steps come from an independent breakdown query yet reconcile to it.
    money_agg_total = await money_agg.sum_by_currency_in_base(
        db_session, Account.balance, Account.currency, buffer._buffer_conditions(), *base_currency.conversion
    )
    assert value == money_agg_total
    # A single EUR step folds both accounts; its count is the source-account count.
    assert [s.op for s in trace.steps] == ["buffer_eur"]
    assert trace.steps[0].count == 2
    # Clean EUR-only data trips no degraded-condition flag.
    assert trace.flags == []


@pytest.mark.asyncio
async def test_the_buffer_is_withheld_when_an_account_currency_has_no_rate(
    db_session: AsyncSession,
):
    """The buffer is what Veilig-om-uit-te-geven is built on, which is why this one matters most.

    It used to answer 1400 — 1000 EUR plus 400 USD valued 1:1 — with a flag beside it, and the
    comment called that "the figure self-declares the fallback". The reader does not read flags;
    they read the number, and a buffer that comes out too low tells them they have less room than
    they do. Now there is no number and the trace names the currency.
    """
    db_session.add_all(
        [
            _payment_account("acc_buf_eur", balance=1000.0, currency="EUR"),
            _payment_account("acc_buf_usd", balance=400.0, currency="USD"),
        ]
    )
    await db_session.commit()

    value, trace = await buffer.compute_buffer_in_base(db_session, *_EUR_ONLY)

    assert value is None
    assert trace.result is None
    assert trace.reconciles()
    assert [step.op for step in trace.steps] == ["fx_rate_missing"]
    assert "USD" in (trace.steps[0].detail or {}).get("currencies", "")


@pytest.mark.asyncio
async def test_the_buffer_still_splits_by_currency_when_every_rate_is_there(
    db_session: AsyncSession,
):
    """The positive control: the per-currency breakdown is unchanged where it can be computed —
    only what the missing currency touches goes blank."""
    db_session.add_all(
        [
            _payment_account("acc_buf_eur2", balance=1000.0, currency="EUR"),
            _payment_account("acc_buf_usd2", balance=400.0, currency="USD"),
        ]
    )
    await db_session.commit()

    value, trace = await buffer.compute_buffer_in_base(
        db_session, "EUR", {"EUR": Decimal(1), "USD": Decimal("1.25")}
    )

    assert value == Money(Decimal("1320"), "EUR")  # 1000 + 400 / 1.25
    assert trace.reconciles()
    assert {s.op for s in trace.steps} == {"buffer_eur", "buffer_usd"}
    usd_step = next(s for s in trace.steps if s.op == "buffer_usd")
    assert usd_step.currency == "EUR"
    assert usd_step.detail == {"native_currency": "USD", "native_amount": 400.0}


@pytest.mark.asyncio
async def test_buffer_excludes_manual_savings(db_session: AsyncSession, base_currency: BaseCurrency):
    payment = _payment_account("acc_buf_pay", balance=800.0)
    savings = Account(
        id="acc_buf_sav",
        iban="NL91BUFSAVINGS0001",
        name="Rainy day",
        balance=5000.0,
        currency="EUR",
        is_active=True,
        is_manual=True,
        is_own_account=True,
        manual_account_kind="savings",
    )
    db_session.add_all([payment, savings])
    await db_session.commit()

    value, trace = await buffer.compute_buffer_in_base(db_session, *base_currency.conversion)

    # Only the payment account counts; the manual savings balance is excluded.
    assert value == Money(Decimal({"EUR": "800", "USD": "1000"}[base_currency.code]), base_currency.code)
    assert trace.steps[0].count == 1
    assert trace.reconciles()


@pytest.mark.asyncio
async def test_safe_to_spend_endpoint_emits_reconciling_buffer_trace(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
):
    db_session.add(ExchangeRate(currency="USD", rate=0.8, quote="1.25", source="ecb"))
    db_session.add(_payment_account("acc_buf_ep", balance=3000.0))
    await db_session.commit()

    resp = await client.get("/api/v1/dashboard/safe-to-spend")
    assert resp.status_code == 200
    body = resp.json()

    trace = body["buffer_trace"]
    assert trace is not None
    assert trace["figure_id"] == "dashboard.buffer"
    assert trace["currency"] == base_currency
    assert body["buffer"] == pytest.approx(base_currency.of(3000.0))
    # Invariant (2): the emitted number equals the trace it ships with.
    assert trace["result"] == pytest.approx(body["buffer"], abs=MONEY_EPSILON)
    # Invariant (1) over the wire: the steps reproduce the result.
    assert abs(sum(s["result"] for s in trace["steps"]) - trace["result"]) <= MONEY_EPSILON
