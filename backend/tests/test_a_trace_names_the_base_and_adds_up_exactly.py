"""A trace speaks the installation's base, and its arithmetic is checked exactly (#1849, #1850, D3).

A figure's trace used to fall back on the euro: `CalcStep.currency`, `FigureTrace.currency` and
`DerivationInput.unit` defaulted to "EUR", and a figure withheld for a missing rate said "No EUR
rate for AED" whatever the base was, or "No EUR rate for  —" when the part that stopped it named
no currency. The two self-checks compared within half a cent, a float's tolerance, where the
amounts they hold read back exactly since #1849. And the runway, rounded with `round()` (ties to
even), disagreed with its own trace, which rounds by the one rule: a buffer of 3,250 at a burn of
1,000 was 3.2 months on the card and 3.3 in the trace that explained it.

A figure withheld for another reason than a rate must say that reason: Safe to spend said "no rate
into USD" when the buffer was withheld for a balance nobody measured or for one no exact figure was
made of, and a card with no exact balance was called a card without a sign. And a legacy code that
is no ISO code in capitals ("USDT") stopped the figure without being named.
"""
from __future__ import annotations

import math
from datetime import datetime
from decimal import Decimal

import pytest
from httpx import AsyncClient
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.exchange_rate import ExchangeRate
from app.schemas.figure_trace import (
    OP_AMOUNT_UNREADABLE,
    OP_BALANCE_NEVER_MEASURED,
    OP_RATIO,
    CalcStep,
    DerivationInput,
    DerivationTrace,
    FigureTrace,
    withheld_for_absent_balance,
    withheld_for_fx,
)
from app.services import buffer, exact_figures, safe_to_spend
from tests.conftest import USD_QUOTE, USD_RATE, BaseCurrency

_NOW = datetime(2026, 10, 2, 12, 0)


def _money(amount: str, base: str) -> object:
    return exact_figures.read(Decimal(amount), base)


@pytest.mark.asyncio
async def test_a_withheld_buffer_names_the_currency_and_the_base(
    db_session: AsyncSession, base_currency: str
) -> None:
    db_session.add(
        Account(
            id="acc_aed", iban="NL00AED00000000001", name="Dirham", balance=100.0, currency="AED",
            is_active=True, is_manual=False, is_own_account=True,
        )
    )
    await db_session.flush()

    total, trace = await buffer.compute_buffer_in_base(db_session, base_currency, {"EUR": Decimal(1)})

    assert total is None
    assert trace.currency == base_currency
    [step] = trace.steps
    assert step.currency == base_currency
    assert step.label == f"No rate from AED into {base_currency} — this figure cannot be converted"


@pytest.mark.parametrize("base", ["EUR", "USD"])
def test_safe_to_spend_withheld_by_an_unmeasured_buffer_says_so_in_the_base(base: str) -> None:
    """Safe to spend withheld because the buffer is, for a balance nobody measured: the trace says
    that, never "No EUR rate for  —" and never a rate into the base that nobody is missing."""
    buffer_trace = withheld_for_absent_balance(buffer.FIGURE_ID, buffer.SPEC_VERSION, base=base, count=2)

    _res, trace = safe_to_spend.build_safe_to_spend_traced_in_base(
        base=base, buffer=None, upcoming_bills=_money("10", base), remaining_days=5,
        monthly_burn=None, card_balances_due=_money("0", base), computed_at=_NOW,
        buffer_trace=buffer_trace,
    )

    [step] = trace.steps
    assert trace.currency == step.currency == base
    assert (step.op, step.count) == (OP_BALANCE_NEVER_MEASURED, 2)
    assert step.label.startswith("2 account balance(s) were never reported by the bank")


@pytest.mark.parametrize("base", ["EUR", "USD"])
def test_a_legacy_code_is_named_as_it_was_stored(base: str) -> None:
    """A code that is no ISO code in capitals ("usdt", "€€€") still stops the figure, and the
    sentence names it, as "No EUR rate for USDT" did; with no code at all it says so."""
    trace = withheld_for_fx("x", "x.v1", ["usdt", "€€€", " ", "AED"], base=base, count=3)
    empty = withheld_for_fx("x", "x.v1", [], base=base)

    [step], [none_named] = trace.steps, empty.steps
    assert trace.result is None and step.result is None
    assert step.label == f"No rate from AED, USDT, €€€ into {base} — this figure cannot be converted"
    assert step.detail == {"currencies": "AED, USDT, €€€"}
    assert none_named.label == f"An amount in this figure has no rate into {base} — it cannot be converted"
    assert none_named.detail == {"currencies": ""}


@pytest.mark.asyncio
async def test_a_buffer_in_a_legacy_code_is_withheld_and_names_it(
    db_session: AsyncSession, base_currency: str
) -> None:
    db_session.add(
        Account(
            id="acc_usdt", iban="NL00USDT0000000001", name="Tether", balance=100.0, currency="USDT",
            is_active=True, is_manual=False, is_own_account=True,
        )
    )
    await db_session.flush()

    total, trace = await buffer.compute_buffer_in_base(db_session, base_currency, {"EUR": Decimal(1)})

    assert total is None
    [step] = trace.steps
    assert step.label == f"No rate from USDT into {base_currency} — this figure cannot be converted"


def _account(account_id: str, currency: str, balance: float, **extra: object) -> Account:
    return Account(
        id=account_id, iban=f"NL00{account_id.upper():0<14}", name=account_id, balance=balance,
        currency=currency, is_active=True, is_own_account=True, **{"is_manual": False, **extra},
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("source", "balance", "op"),
    [("absent", 100.0, OP_BALANCE_NEVER_MEASURED), ("provider", math.inf, OP_AMOUNT_UNREADABLE)],
)
async def test_safe_to_spend_names_why_the_buffer_was_withheld(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency,
    source: str, balance: float, op: str,
) -> None:
    """A balance nobody measured, or one no exact figure was ever made of (an infinite float, whose
    twin no trigger could write), withholds the buffer and safe to spend FOR THAT REASON: the
    trace beside the dash said "no rate into USD" for an account held in dollars."""
    db_session.add(ExchangeRate(currency="USD", rate=USD_RATE, quote=str(USD_QUOTE), source="ecb"))
    db_session.add(_account("acc_main", base_currency.code, 500.0))
    db_session.add(_account("acc_odd", base_currency.code, balance, balance_source=source))
    await db_session.commit()

    resp = await client.get("/api/v1/dashboard/safe-to-spend")

    assert resp.status_code == 200
    body = resp.json()
    assert body["buffer"] is None and body["safe_to_spend"] is None
    for name in ("buffer_trace", "safe_to_spend_trace"):
        [step] = body[name]["steps"]
        assert (step["op"], step["count"], step["currency"]) == (op, 1, base_currency.code), name


@pytest.mark.asyncio
async def test_a_card_with_no_exact_balance_is_not_called_a_card_without_a_sign(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """A hand-kept card's balance stored as an infinity has no twin: the card is withheld, and the
    trace says its amount could not be read, not that the bank sent no credit/debit indicator."""
    db_session.add(ExchangeRate(currency="USD", rate=USD_RATE, quote=str(USD_QUOTE), source="ecb"))
    db_session.add(_account("acc_main", base_currency.code, 500.0))
    db_session.add(
        _account("acc_card", base_currency.code, -math.inf, is_manual=True, manual_account_kind="card")
    )
    await db_session.commit()

    resp = await client.get("/api/v1/dashboard/safe-to-spend")

    assert resp.status_code == 200
    body = resp.json()
    assert body["buffer"] is not None and body["safe_to_spend"] is None
    [step] = body["safe_to_spend_trace"]["steps"]
    assert (step["op"], step["count"], step["currency"]) == (OP_AMOUNT_UNREADABLE, 1, base_currency.code)


def test_no_trace_assumes_the_euro() -> None:
    with pytest.raises(ValidationError):
        CalcStep(op="x", label="x", result=1.0, count=1)
    with pytest.raises(ValidationError):
        FigureTrace(figure_id="x", result=1.0, computed_at=_NOW, spec_version="x.v1")
    with pytest.raises(ValidationError):
        DerivationInput(name="x", label="x", value=1.0)


def test_steps_half_a_cent_from_the_result_do_not_reconcile() -> None:
    trace = FigureTrace(
        figure_id="x", result=30.004, currency="USD", computed_at=_NOW, spec_version="x.v1",
        steps=[
            CalcStep(op="a", label="a", result=10.0, count=1, currency="USD"),
            CalcStep(op="b", label="b", result=20.0, count=1, currency="USD"),
        ],
    )

    assert not trace.reconciles()
    assert trace.model_copy(update={"result": 30.0}).reconciles()


def test_a_figure_beside_a_withheld_step_does_not_reconcile() -> None:
    """A part that could not be counted, left out of a figure that still ships, is that part counted
    as zero (#2013): the steps beside it must not vouch for the figure. Withheld, it has nothing to
    check."""
    trace = FigureTrace(
        figure_id="x", result=100.0, currency="EUR", computed_at=_NOW, spec_version="x.v1",
        steps=[
            CalcStep(op="a", label="a", result=100.0, count=1, currency="EUR"),
            CalcStep(op="b", label="b", result=None, count=1, currency="EUR"),
        ],
    )

    assert not trace.reconciles()
    assert trace.model_copy(update={"result": None}).reconciles()


def test_a_tenth_and_a_fifth_add_up_to_three_tenths() -> None:
    """The steps are the amounts they read back as, so 0.1 + 0.2 is 0.3, not 0.30000000000000004."""
    trace = FigureTrace(
        figure_id="x", result=0.3, currency="EUR", computed_at=_NOW, spec_version="x.v1",
        steps=[
            CalcStep(op="a", label="a", result=0.1, count=1, currency="EUR"),
            CalcStep(op="b", label="b", result=0.2, count=1, currency="EUR"),
        ],
    )

    assert trace.reconciles()


def _ratio(numerator: float, denominator: float, result: float, *, unit: str, precision: int) -> DerivationTrace:
    return DerivationTrace(
        figure_id="x", result=result, unit=unit, operation=OP_RATIO, formula="a ÷ b",
        computed_at=_NOW, spec_version="x.v1", result_precision=precision,
        inputs=[
            DerivationInput(name="a", label="a", value=numerator, unit="EUR", role="numerator"),
            DerivationInput(name="b", label="b", value=denominator, unit="days", role="denominator"),
        ],
    )


def test_a_daily_allowance_off_by_less_than_half_a_cent_does_not_recompute() -> None:
    assert _ratio(10.0, 3.0, 3.33, unit="EUR", precision=2).recomputes()
    assert not _ratio(10.0, 3.0, 3.334, unit="EUR", precision=2).recomputes()


def test_a_tie_the_float_division_misses_rounds_on_the_exact_ratio() -> None:
    """0.35 / 0.1 is 3.5 exactly and 3.4999999999999996 in floats: a whole number of it is 4."""
    assert _ratio(0.35, 0.1, 4.0, unit="ratio", precision=0).recomputes()
    assert not _ratio(0.35, 0.1, 3.0, unit="ratio", precision=0).recomputes()


@pytest.mark.parametrize("base", ["EUR", "USD"])
def test_the_runway_on_the_card_is_the_runway_its_trace_recomputes(base: str) -> None:
    """3,250 at 1,000 a month is 3.25 months: 3.3 by the one rule, on the card and in the trace."""
    buffer_figure, burn = _money("3250", base), _money("1000", base)
    res = safe_to_spend.build_safe_to_spend_in_base(
        base=base, buffer=buffer_figure, upcoming_bills=_money("0", base), remaining_days=10,
        monthly_burn=burn, card_balances_due=_money("0", base),
    )
    trace = safe_to_spend.build_runway_traced(
        base=base, buffer=buffer_figure, monthly_burn=burn, runway_months=res.runway_months,
        computed_at=_NOW,
    )

    assert res.runway_months == 3.3
    assert trace.result == res.runway_months
    assert trace.recomputes()
