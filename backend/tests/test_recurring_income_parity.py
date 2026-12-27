"""Recurring income, exact and in the installation's base: parity with the float fold (#1849, #1811).

`recurring_income.detect_recurring_income` reads the credits' `amount_minor` twins and computes a
group's money with `Money`: the median, the last amount, and the median times an exact ratio a
month (26/12 for a pay every two weeks, 2 for one twice a month, 52/12 for a weekly one) and a year
(24 twice a month, else 365 over the median interval). Each figure is divided and converted into the
base in ONE rounding, a half away from zero (`fx.to_base` with `per`); the group carries them as
`figures`, which the endpoint and the forecast read.

Before #1849 each credit was converted on its own with the float rates and the figures were float
products, never rounded. This file holds both to an oracle, the same figures in exact fractions
rounded once: on every figure of the ledger below, with EUR and with USD as the base, the exact side
equals it, and so does the float fold to the cent. Where one rounding and two part ways (a month of
a salary in another currency, rounded in its currency and then again in the base),
`test_fx_quotes_and_to_base.py` shows it on `fx.to_base` itself.

THE LEDGER's groups are chosen to reach each ratio and each kind of median: a monthly salary, a
pay every two weeks whose two middle amounts are a cent apart (a median of half a cent), a pay twice
a month, a dollar pay every two weeks, a yen salary, a weekly and a quarterly credit, one payer in
two currencies, and pounds, which have no quote and are withheld.
"""
from __future__ import annotations

import calendar
import statistics
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import to_minor
from app.core.timezone import today_local
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from app.services import fx
from app.services.recurring_expenses import _MONTHLY_FACTOR, _interval_days
from app.services.recurring_income import (
    _MONTHLY_RATIO_INCOME,
    RecurringIncomeGroup,
    detect_recurring_income,
)

_QUOTES = {"USD": "1.25", "JPY": "160"}
#: Units of each currency per euro, the euro and the pound (no quote) included where they convert.
_PER_EURO = {"EUR": Fraction(1), "USD": Fraction(5, 4), "JPY": Fraction(160)}

FIGURES = ("average_amount", "last_amount", "monthly_equivalent", "annual_amount")


def _months_back(today: date, count: int) -> list[tuple[int, int]]:
    year, month = today.year, today.month
    out = []
    for _ in range(count):
        year, month = (year - 1, 12) if month == 1 else (year, month - 1)
        out.append((year, month))
    return out


def _ledger(today: date) -> dict[str, list[tuple[date, str, str]]]:
    """IBAN -> its credits (day, amount as text, currency), every day before today."""
    def every(days: int, count: int) -> list[date]:
        return [today - timedelta(days=days * n) for n in range(count, 0, -1)]

    twice_a_month = sorted(
        date(year, month, day)
        for year, month in _months_back(today, 6)
        for day in (15, calendar.monthrange(year, month)[1])
    )
    return {
        "NL01SALA0000000001": [(d, "2400.00", "EUR") for d in every(30, 6)],
        "NL02HALF0000000002": [(d, ("1000.00", "1000.01")[n % 2], "EUR") for n, d in enumerate(every(14, 10))],
        "NL03SEMI0000000003": [(d, "1500.00", "EUR") for d in twice_a_month],
        "US04BIWK0000000004": [(d, "2000.00", "USD") for d in every(14, 8)],
        "JP05YENS0000000005": [(d, "250000", "JPY") for d in every(30, 5)],
        "NL06WEEK0000000006": [(d, "150.00", "EUR") for d in every(7, 10)],
        "US07QRTR0000000007": [(d, "900.00", "USD") for d in every(91, 4)],
        "NL08MIXD0000000008": [(d, ("1000.00", "1250.00")[n % 2], ("EUR", "USD")[n % 2])
                               for n, d in enumerate(every(30, 6))],
        "GB09PNDS0000000009": [(d, "500.00", "GBP") for d in every(30, 3)],
    }


async def _seed(db: AsyncSession, today: date) -> dict[str, list[tuple[date, str, str]]]:
    db.add_all(
        ExchangeRate(currency=code, rate=1.0 / float(quote), quote=quote, source="ecb")
        for code, quote in _QUOTES.items()
    )
    ledger = _ledger(today)
    for iban, credits in ledger.items():
        for n, (day, text, currency) in enumerate(credits):
            db.add(Transaction(
                id=f"{iban[-4:]}_{n:02d}", account_id=None, booking_date=day, amount=float(text),
                currency=currency, counterparty_name=f"Payer {iban[:4]}", counterparty_iban=iban,
                category_id="cat_salary", categorization_source="dictionary",
                is_internal_transfer=False, is_manual_override=False,
            ))
    await db.flush()
    return ledger


def _cents(value: Fraction, base: str) -> int:
    """A figure in whole minor units of `base` (two decimals here), a half away from zero."""
    scaled = value * 100
    whole, rest = divmod(abs(scaled.numerator), scaled.denominator)
    whole += 2 * rest >= scaled.denominator
    return whole if scaled >= 0 else -whole


def _float_cents(value: float) -> int:
    """A float figure in whole minor units, as `money_parity` records it."""
    return int(Decimal(repr(value)).scaleb(2).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def _oracle(credits: list[tuple[date, str, str]], cadence: str, base: str) -> dict[str, int]:
    """The four figures in exact fractions, converted at the quotes, each rounded once."""
    def in_base(text: str, currency: str) -> Fraction:
        return Fraction(Decimal(text)) * _PER_EURO[base] / _PER_EURO[currency]

    amounts = [in_base(text, currency) for _, text, currency in credits]
    if len({currency for _, _, currency in credits}) > 1:
        # One payer in two currencies: each row is converted first, as the module does.
        amounts = [Fraction(_cents(amount, base), 100) for amount in amounts]
    median = Fraction(statistics.median(amounts))
    interval = Fraction(statistics.median(_interval_days([day for day, _, _ in credits])))
    per_year = Fraction(24) if cadence == "semimonthly" else 365 / interval
    return {
        "average_amount": _cents(median, base),
        "last_amount": _cents(amounts[-1], base),
        "monthly_equivalent": _cents(median * _MONTHLY_RATIO_INCOME[cadence], base),
        "annual_amount": _cents(median * per_year, base),
    }


async def _float_fold(db: AsyncSession, credits: list[tuple[date, str, str]], cadence: str,
                      base: str) -> dict[str, int]:
    """The four figures as computed before #1849, folded into `base`: every credit's float
    converted with the float rates (`fx.convert`), the median and the factors as float products."""
    rates = await fx.load_rates(db)
    amounts = [fx.convert(float(text), currency, base, rates) for _, text, currency in credits]
    typical = statistics.median(amounts)
    median_interval = statistics.median(_interval_days([day for day, _, _ in credits]))
    factor = {**_MONTHLY_FACTOR, "biweekly": 26 / 12, "semimonthly": 2}[cadence]
    return {
        "average_amount": _float_cents(typical),
        "last_amount": _float_cents(amounts[-1]),
        "monthly_equivalent": _float_cents(typical * factor),
        "annual_amount": _float_cents(
            typical * (24 if cadence == "semimonthly" else 365.0 / median_interval)
        ),
    }


def _cents_of(group: RecurringIncomeGroup) -> dict[str, int]:
    assert group.figures is not None
    return {name: to_minor(figure) for name, figure in zip(FIGURES, group.figures, strict=True)}


async def test_every_figure_is_the_exact_one_rounded_once(
    db_session: AsyncSession, base_currency: str
) -> None:
    today = today_local()
    ledger = await _seed(db_session, today)

    groups = {group.counterparty_iban: group for group in
              await detect_recurring_income(db_session, reference=today)}

    assert sorted(groups) == sorted(ledger)
    assert {iban: group.cadence for iban, group in groups.items()} == {
        "NL01SALA0000000001": "monthly", "NL02HALF0000000002": "biweekly",
        "NL03SEMI0000000003": "semimonthly", "US04BIWK0000000004": "biweekly",
        "JP05YENS0000000005": "monthly", "NL06WEEK0000000006": "weekly",
        "US07QRTR0000000007": "quarterly", "NL08MIXD0000000008": "monthly",
        "GB09PNDS0000000009": "monthly",
    }
    pounds = groups.pop("GB09PNDS0000000009")
    assert pounds.figures is None and pounds.unconvertible_currency == "GBP"

    for iban, group in groups.items():
        exact = _cents_of(group)
        assert {figure.currency for figure in group.figures or ()} == {base_currency}, iban
        assert exact == _oracle(ledger[iban], group.cadence, base_currency), iban
        assert exact == await _float_fold(db_session, ledger[iban], group.cadence, base_currency), iban


async def test_the_largest_monthly_figure_comes_first(
    db_session: AsyncSession, base_currency: str
) -> None:
    today = today_local()
    await _seed(db_session, today)

    groups = await detect_recurring_income(db_session, reference=today)

    measured = [group for group in groups if group.figures is not None]
    monthly = [to_minor(group.figures.monthly_equivalent) for group in measured if group.figures]
    assert monthly == sorted(monthly, reverse=True)
    assert groups[-1].figures is None


def test_each_ratio_is_the_float_factor_it_replaces() -> None:
    floats = {**_MONTHLY_FACTOR, "biweekly": 26 / 12, "semimonthly": 2, "fourweekly": 13 / 12}
    assert set(_MONTHLY_RATIO_INCOME) == set(floats)
    for cadence, ratio in _MONTHLY_RATIO_INCOME.items():
        assert float(ratio) == floats[cadence], cadence
    assert _MONTHLY_RATIO_INCOME["weekly"] == Fraction(52, 12)
    assert _MONTHLY_RATIO_INCOME["biweekly"] == Fraction(13, 6)
