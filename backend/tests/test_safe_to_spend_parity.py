"""Safe to spend, exact and in the installation's base: parity with the float arithmetic (#1849,
#1811).

`safe_to_spend.build_safe_to_spend_in_base` takes its operands as `Money` in the base: the buffer
and the card balances due as `buffer` computes them, each bill's price read once and the prices
added, the burn the exact baseline rounded once. Safe to spend is buffer − upcoming bills − card
balances due (spec `safe_to_spend.v2`), which never rounds; the daily allowance is that divided by
the days left, rounded once (`money.divide`), a half away from zero. The float view the endpoint
called is gone (#1849): the endpoint hands it `Money`.

This file holds the exact figures to the float arithmetic they replaced, to the cent, on operands
read onto the grid once (`exact_figures.read`, the one rounding the bills and the burn always had
here), with EUR and with USD as the base; the one place the two can part is a daily allowance that
lands on half a cent, where the one rule rounds away from zero
(`test_a_daily_allowance_on_half_a_cent_rounds_away_from_zero`). The runway is held to the card's
rule, not to `round()`: a ratio on a tie goes to the tenth away from zero (3.25 months is 3.3, where
`round()` took the even 3.2), as the runway's trace has always recomputed it.
"""
from __future__ import annotations

import math
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money, from_minor
from app.models.account import Account
from app.models.exchange_rate import ExchangeRate
from app.services import exact_figures
from app.services.recurring_expenses import invalidate_recurring_cache
from app.services.safe_to_spend import (
    build_safe_to_spend_in_base,
    build_safe_to_spend_traced_in_base,
)
from tests.conftest import BaseCurrency

_NOW = datetime(2026, 8, 25, 12, 0)
_BASES = ("EUR", "USD")

#: Operands as the endpoint hands them on: the buffer and the card total on the grid (computed
#: exactly), the bills a float sum of projected amounts and the burn a trimmed mean, neither
#: rounded yet. (buffer, bills, cards, days left, burn)
_CASES = (
    (3000.0, 800.0, 0.0, 11, 2000.0),
    (3807.29, 1234.567, 640.04, 30, 2105.333333333333),
    (500.0, 900.0, 0.0, 10, 0.0),
    (1000.0, 0.0, 999.99, 3, 1500.0),
    (2500.0, 1000.004, 0.0, 7, 1800.0),
    (-120.5, 0.0, 30.0, 1, 950.25),
    # Runways on a tie, either side of zero: 3.25 months and -0.25.
    (3250.0, 0.0, 0.0, 10, 1000.0),
    (-250.0, 0.0, 0.0, 5, 1000.0),
)


def _read(value: float, base: str) -> Money | None:
    """An operand onto the base's grid once, as the endpoint reads a figure handed on as a float."""
    return exact_figures.read(value, base)


def _as_float(figure: Money | None) -> float | None:
    return None if figure is None else float(figure.amount)


def _tenths(numerator: float, denominator: float) -> float:
    """The card's runway rule: the ratio of the two decimals to a tenth, a half away from zero."""
    ratio = Decimal(repr(numerator)) / Decimal(repr(denominator))
    return float(ratio.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def _float_arithmetic(buffer: float, bills: float, cards: float, days: int, burn: float) -> dict:
    """The figures as `build_safe_to_spend` computed them before #1849, floats throughout, but the
    runway, which is the card's rule (`_tenths`)."""
    bills_r = round(bills, 2)
    burn_r = round(burn, 2)
    safe = buffer - bills_r - cards
    per_day = safe / days if days > 0 and safe > 0 else 0.0
    return {
        "buffer": round(buffer, 2),
        "upcoming_bills": bills_r,
        "card_balances_due": cards,
        "safe_to_spend": round(safe, 2),
        "per_day": round(per_day, 2),
        "monthly_burn": burn_r,
        "runway_months": _tenths(round(buffer, 2), burn_r) if burn_r > 0 else None,
    }


@pytest.mark.parametrize("base", _BASES)
@pytest.mark.parametrize(("buffer", "bills", "cards", "days", "burn"), _CASES)
def test_the_exact_card_agrees_with_the_float_arithmetic_to_the_cent(
    base: str, buffer: float, bills: float, cards: float, days: int, burn: float
) -> None:
    old = _float_arithmetic(buffer, bills, cards, days, burn)

    res = build_safe_to_spend_in_base(
        base=base, buffer=_read(buffer, base), upcoming_bills=_read(bills, base),
        card_balances_due=_read(cards, base), remaining_days=days, monthly_burn=_read(burn, base),
    )

    for field, was in old.items():
        now = getattr(res, field) if field == "runway_months" else _as_float(getattr(res, field))
        assert now == (was if was is None else pytest.approx(was, abs=1e-9)), field
    assert res.remaining_days == days


@pytest.mark.parametrize("base", _BASES)
def test_the_exact_card_is_one_chain_that_never_rounds_but_once(base: str) -> None:
    def m(text: str) -> Money:
        return Money(Decimal(text), base)

    res = build_safe_to_spend_in_base(
        base=base, buffer=m("3807.29"), upcoming_bills=m("1234.57"),
        card_balances_due=m("640.04"), remaining_days=30, monthly_burn=m("2105.33"),
    )

    assert res.safe_to_spend == m("1932.68")
    assert res.safe_to_spend == res.buffer - res.upcoming_bills - res.card_balances_due
    assert res.per_day == m("64.42")  # 1932.68 / 30 = 64.4226…, rounded once
    assert res.runway_months == 1.8


@pytest.mark.parametrize("base", _BASES)
def test_the_trace_reconciles_exactly_and_names_the_base(base: str) -> None:
    res, trace = build_safe_to_spend_traced_in_base(
        base=base, buffer=_read(3200.005, base), upcoming_bills=_read(849.994, base),
        card_balances_due=_read(0.005, base), card_count=1, remaining_days=12,
        monthly_burn=_read(2100.0, base), computed_at=_NOW, buffer_account_count=2, bills_count=3,
    )

    assert trace.currency == base
    assert [step.op for step in trace.steps] == ["buffer", "upcoming_bills", "card_balances_due"]
    assert all(step.currency == base for step in trace.steps)
    steps = sum((Decimal(repr(step.result)) for step in trace.steps), Decimal(0))
    assert steps == Decimal(repr(trace.result)) == Decimal("2350.01")
    assert trace.result == _as_float(res.safe_to_spend)


@pytest.mark.parametrize("base", _BASES)
def test_the_exact_trace_has_no_rounding_to_absorb(base: str) -> None:
    res, trace = build_safe_to_spend_traced_in_base(
        base=base, buffer=Money(Decimal("10.01"), base), upcoming_bills=Money(Decimal("0.01"), base),
        card_balances_due=from_minor(0, base), remaining_days=5, monthly_burn=from_minor(0, base),
        computed_at=_NOW, buffer_account_count=1, bills_count=1,
    )

    assert res.safe_to_spend == Money(Decimal("10.00"), base)
    assert [step.op for step in trace.steps] == ["buffer", "upcoming_bills"]
    assert trace.reconciles()
    assert res.runway_months is None


def test_a_daily_allowance_on_half_a_cent_rounds_away_from_zero() -> None:
    """1.25 over ten days is 0.125 a day: the one rule rounds it to 0.13, where `round()` on the
    float gave 0.12 (half to even). The only figure here that the rule can move off the old one."""
    old = _float_arithmetic(1001.25, 1000.0, 0.0, 10, 1000.0)

    res = build_safe_to_spend_in_base(
        base="EUR", buffer=_read(1001.25, "EUR"), upcoming_bills=_read(1000.0, "EUR"),
        card_balances_due=from_minor(0, "EUR"), remaining_days=10, monthly_burn=_read(1000.0, "EUR"),
    )

    assert old["per_day"] == 0.12
    assert res.per_day == Money(Decimal("0.13"), "EUR")


def test_the_figures_lie_on_the_bases_grid() -> None:
    """A base without decimals: the bills and the burn go onto whole yen, and so does the
    allowance."""
    res = build_safe_to_spend_in_base(
        base="JPY", buffer=_read(250000.0, "JPY"), upcoming_bills=_read(1234.567, "JPY"),
        card_balances_due=from_minor(0, "JPY"), remaining_days=7, monthly_burn=_read(90000.4, "JPY"),
    )

    assert _as_float(res.upcoming_bills) == 1235.0
    assert _as_float(res.monthly_burn) == 90000.0
    assert _as_float(res.safe_to_spend) == 248765.0
    assert _as_float(res.per_day) == 35538.0  # 248765 / 7 = 35537.857…


@pytest.mark.parametrize("base", _BASES)
@pytest.mark.parametrize("missing", ["buffer", "upcoming_bills", "card_balances_due"])
def test_an_operand_that_is_no_figure_withholds_the_chain(base: str, missing: str) -> None:
    operands = {
        name: _read(value, base)
        for name, value in {"buffer": 3000.0, "upcoming_bills": 1000.0, "card_balances_due": 900.0}.items()
    }
    operands[missing] = _read(math.nan, base)

    res = build_safe_to_spend_in_base(
        base=base, remaining_days=7, monthly_burn=_read(2000.0, base), **operands
    )

    assert res.safe_to_spend is None and res.per_day is None
    assert getattr(res, missing) is None
    # The runway divides the buffer alone, so it survives a bill or a card.
    assert res.runway_months == (None if missing == "buffer" else 1.5)


async def test_the_card_through_the_endpoint_is_in_the_base(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    db_session.add_all(
        [
            ExchangeRate(currency="USD", rate=0.8, quote="1.25", source="ecb"),
            Account(
                id="acc_stsp_pay", iban="NL00STSP0000000001", name="Checking", balance=3000.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True,
            ),
            Account(
                id="acc_stsp_card", iban="NL00STSP0000000002", name="Visa", balance=-400.10,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True,
                manual_account_kind="card", balance_source="provider",
            ),
        ]
    )
    await db_session.commit()
    invalidate_recurring_cache()

    with time_machine.travel("2026-08-25 12:00:00", tick=False):
        response = await client.get("/api/v1/dashboard/safe-to-spend")
    assert response.status_code == 200, response.text
    body = response.json()

    # Each part converted once; safe to spend is the parts subtracted, which never rounds (in
    # dollars 3,750.00 − 500.13, not the euro figure converted).
    assert body["buffer"] == base_currency.of(3000.0)
    assert body["card_balances_due"] == base_currency.of(400.10)
    assert body["upcoming_bills"] == 0.0
    assert Decimal(repr(body["safe_to_spend"])) == Decimal(repr(body["buffer"])) - Decimal(
        repr(body["card_balances_due"])
    )
    trace = body["safe_to_spend_trace"]
    assert trace["currency"] == base_currency
    assert sum(Decimal(repr(step["result"])) for step in trace["steps"]) == Decimal(
        repr(trace["result"])
    )
