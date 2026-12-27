"""Cash flow, exact and in the installation's base: parity with the float fold (#1849, #1811).

`cashflow.compute_cashflow_in_base` reads the `amount_minor` twins, sums them per currency as
integers and converts each currency's total once (`fx.to_base`), into the base
`fx.get_base_currency` reads. The authoritative total is `money_agg.sum_amount_in_base`; the
per-currency steps of the trace are an independent read held to it EXACTLY, with no tolerance; net
cash flow is income minus expenses, which never rounds. This file holds the exact figures and every
trace step to the float fold they replaced, to the cent, on a period in EUR, USD and JPY, with EUR
and with USD as the base.

THE YEN tell one rounding from two, as in `test_net_worth_parity.py`: three single yen are 0.01875
euros (0.02) or 0.0234375 dollars (0.02), and 0.03 either way when each yen is rounded on its own.
"""
from __future__ import annotations

import math
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money, minor_exponent, to_minor
from app.core.timezone import today_local
from app.models.account import Account
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from app.services import fx, money_agg
from app.services.cashflow import compute_cashflow_in_base

_QUOTES = {"USD": "1.25", "JPY": "160"}

#: The period: the whole of last month, so no booking lies after today.
_LAST = today_local().replace(day=1) - timedelta(days=1)
_FIRST = _LAST.replace(day=1)
_PERIOD = [Transaction.booking_date >= _FIRST, Transaction.booking_date <= _LAST]

#: (amount, currency) of every booking in the period.
_BOOKINGS = (
    (300.0, "EUR"), (200.10, "EUR"), (123.45, "USD"), (10.01, "USD"), (1.0, "JPY"), (1.0, "JPY"),
    (1.0, "JPY"), (-80.0, "EUR"), (-20.55, "EUR"), (-50.50, "USD"), (-1.0, "JPY"), (-1.0, "JPY"),
    (-1.0, "JPY"),
)

#: The period's figures, each currency's total converted once and the results added.
_EXPECTED = {
    "EUR": {"income": "606.89", "expenses": "140.97", "cashflow": "465.92"},
    "USD": {"income": "758.61", "expenses": "176.21", "cashflow": "582.40"},
}
#: The per-currency steps: each currency's total in the base, rounded once.
_EXPECTED_STEPS = {
    "EUR": {
        "income_eur": "500.10", "income_jpy": "0.02", "income_usd": "106.77",
        "expense_eur": "100.55", "expense_jpy": "0.02", "expense_usd": "40.40",
    },
    "USD": {
        "income_eur": "625.13", "income_jpy": "0.02", "income_usd": "133.46",
        "expense_eur": "125.69", "expense_jpy": "0.02", "expense_usd": "50.50",
    },
}


async def _seed(db: AsyncSession, bookings=_BOOKINGS) -> None:
    db.add_all(
        ExchangeRate(currency=code, rate=1.0 / float(quote), quote=quote, source="ecb")
        for code, quote in _QUOTES.items()
    )
    db.add(
        Account(
            id="acc_cfp", iban="NL00CFPA0000000001", name="Cash-flow parity", balance=0.0,
            currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    await db.flush()
    db.add_all(
        Transaction(
            id=f"cfp_{n}", account_id="acc_cfp", booking_date=_FIRST + timedelta(days=n % 27),
            amount=amount, currency=currency, is_internal_transfer=False,
        )
        for n, (amount, currency) in enumerate(bookings)
    )
    await db.commit()


def _minor_units_of_float(value: float | None, currency: str) -> int | None:
    """A float figure in whole minor units, as `money_parity` records it (its shortest decimal, a
    half away from zero); None for a withheld one."""
    if value is None or not math.isfinite(value):
        return None
    scaled = Decimal(repr(value)).scaleb(minor_exponent(currency))
    return int(scaled.quantize(Decimal(1), rounding=ROUND_HALF_UP))


async def _float_fold(db: AsyncSession, base: str) -> dict[str, float]:
    """The figures as they were computed before #1849, folded into `base`: SQL's float `SUM` per
    currency, each converted with the float rates (`fx.convert`), the steps and totals added up as
    floats."""
    rates = await fx.load_rates(db)
    out: dict[str, float] = {}
    for prefix, sign, value in (
        ("income", Transaction.amount > 0, Transaction.amount),
        ("expense", Transaction.amount < 0, func.abs(Transaction.amount)),
    ):
        rows = await db.execute(
            select(Transaction.currency, func.sum(value)).where(*_PERIOD, sign)
            .group_by(Transaction.currency)
        )
        steps = {
            f"{prefix}_{code.lower()}": fx.convert(float(native), code, base, rates)
            for code, native in rows.all()
        }
        out.update(steps)
        out["expenses" if prefix == "expense" else prefix] = sum(steps.values())
    out["cashflow"] = out["income"] - out["expenses"]
    return out


async def test_the_exact_cash_flow_agrees_with_the_float_fold_to_the_cent(
    db_session: AsyncSession, base_currency: str
) -> None:
    await _seed(db_session)

    old = await _float_fold(db_session, base_currency)
    exact = await compute_cashflow_in_base(
        db_session,
        base_conditions=list(_PERIOD),
        base=base_currency,
        quotes=await fx.load_quotes(db_session),
    )

    for name, expected in _EXPECTED[base_currency].items():
        figure = getattr(exact, name)
        assert figure == Money(Decimal(expected), base_currency), name
        assert to_minor(figure) == _minor_units_of_float(old[name], base_currency), name
    for trace in (exact.income_trace, exact.expense_trace):
        assert trace.currency == base_currency
        assert trace.reconciles()
        for step in trace.steps:
            assert step.currency == base_currency, step.op
            assert step.result == float(Decimal(_EXPECTED_STEPS[base_currency][step.op])), step.op
            assert _minor_units_of_float(step.result, base_currency) == _minor_units_of_float(
                old[step.op], base_currency
            ), step.op
    assert [step.op for step in exact.cashflow_trace.steps] == ["income", "expenses"]
    assert exact.cashflow_trace.currency == base_currency
    assert exact.cashflow_trace.result == float(Decimal(_EXPECTED[base_currency]["cashflow"]))


async def test_the_steps_are_the_authoritative_total_exactly(
    db_session: AsyncSession, base_currency: str
) -> None:
    """The steps are a second read, held to `money_agg`'s total with `==`: each is a currency's
    total rounded once, and the total is those rounded totals added."""
    await _seed(db_session)
    quotes = await fx.load_quotes(db_session)

    exact = await compute_cashflow_in_base(
        db_session, base_conditions=list(_PERIOD), base=base_currency, quotes=quotes
    )

    income = await money_agg.sum_amount_in_base(
        db_session, [*_PERIOD, Transaction.amount > 0], base_currency, quotes
    )
    assert exact.income == income
    assert sum(
        (Decimal(_EXPECTED_STEPS[base_currency][s.op]) for s in exact.income_trace.steps),
        Decimal(0),
    ) == exact.income.amount
    assert exact.cashflow == exact.income - exact.expenses


async def test_each_currency_total_is_rounded_once_not_each_row(
    db_session: AsyncSession, base_currency: str
) -> None:
    await _seed(db_session, bookings=((1.0, "JPY"), (1.0, "JPY"), (1.0, "JPY")))

    exact = await compute_cashflow_in_base(
        db_session,
        base_conditions=list(_PERIOD),
        base=base_currency,
        quotes=await fx.load_quotes(db_session),
    )

    assert exact.income == Money(Decimal("0.02"), base_currency)
    [step] = exact.income_trace.steps
    assert step.detail == {"native_currency": "JPY", "native_amount": 3.0}
    assert step.label == f"Sum of 3 JPY income transaction(s), converted to {base_currency}"


async def test_a_currency_without_a_quote_withholds_only_its_own_side(
    db_session: AsyncSession, base_currency: str
) -> None:
    await _seed(db_session, bookings=(*_BOOKINGS, (100.0, "GBP")))

    old = await _float_fold(db_session, base_currency)
    exact = await compute_cashflow_in_base(
        db_session,
        base_conditions=list(_PERIOD),
        base=base_currency,
        quotes=await fx.load_quotes(db_session),
    )

    assert _minor_units_of_float(old["income"], base_currency) is None
    assert exact.income is None and exact.cashflow is None
    assert exact.expenses == Money(Decimal(_EXPECTED[base_currency]["expenses"]), base_currency)
    assert exact.income_trace.result is None
    assert "GBP" in exact.income_trace.model_dump_json()
    assert "GBP" in exact.cashflow_trace.model_dump_json()
