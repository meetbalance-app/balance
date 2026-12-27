"""Recurring expenses, exact and in the installation's base: parity with the float fold (#1849, #1811).

`recurring_expenses.detect_recurring_expenses` reads the debits' `amount_minor` twins and takes
each one into the base (`fx.get_base_currency`) as an exact fraction, at the ratio `fx.to_base`
converts at (`fx.base_ratio`), never rounded. Every DECISION the detector makes is made on those
exact values: whether a group is recurring (the amount spread), the dominant cluster of a known
subscription (the five-unit bands), a settled new level, the subscription and fixed-cost scores'
thresholds, the year-ago level and the trend. Each FIGURE — the typical amount, the last one, the
monthly equivalent (the cadence's exact ratio: 52/12, 1, 1/3, 1/12), the annual cost (twelve of
that monthly figure since #2270; the float code took 365 over the median interval) and the year-ago monthly level — is rounded ONCE, a half away from zero, into a
`Money` of the base, the group's `figures`.

Before #1849 each debit was converted on its own with the float rates and the figures were float
products, never rounded. This file holds the conversion to two things:

* THE DECISION TABLE: every group of the ledger below, run through the float code before the
  conversion with EUR as the base (the only base it knew), recorded as `DECISIONS_BEFORE`. The
  exact code decides every one of them the same way: detected or not, cadence, active,
  subscription, fixed cost, confidence, trend, next expected day, occurrences, a year-ago level,
  withheld or not, and the price-creep insight's verdict.
* THE FIGURES: equal to the float code's to the cent (`FIGURES_BEFORE`, recorded the same way), and
  to an oracle in exact fractions rounded once, with EUR and with USD as the base.

THE LEDGER reaches each kind of decision: a rent, a known subscription that also sold a device on
the same account (the band filter), a weekly charge a hundredth over and one under the 75 a month
the subscription score draws its line at, a quarterly charge of exactly 100 a month, a yearly one, a
dollar charge of exactly 75 euros a month, a weekly dollar charge, a yen charge, one payee in two
currencies, pounds (no quote: withheld), an amount that settled on a new level, a price that rose
a year ago (the price-creep insight), an even count whose median is half a cent off the grid, and a
steady rise (the trend).
"""
from __future__ import annotations

import calendar
import statistics
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money, from_minor, to_minor
from app.core.timezone import today_local
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from app.services import exact_figures, fx, insights
from app.services.recurring_expenses import (
    _MONTHLY_FACTOR,
    _MONTHLY_RATIO,
    RecurringExpenseGroup,
    _fixed_cost_signal_score,
    _subscription_signal_score,
    detect_recurring_expenses,
    invalidate_recurring_cache,
)

_QUOTES = {"USD": "1.25", "JPY": "160"}
#: Units of each currency per euro.
_PER_EURO = {"EUR": Fraction(1), "USD": Fraction(5, 4), "JPY": Fraction(160)}

#: The float fields the figures replace, as `ExpenseFigures` names them.
FIGURES = ("average", "last", "monthly_equivalent", "annual_cost")


def _every(today: date, days: int, count: int) -> list[date]:
    return [today - timedelta(days=days * n) for n in range(count, 0, -1)]


def _ledger(today: date) -> dict[str, tuple[str, str, list[tuple[date, str, str]]]]:
    """IBAN -> (payee, category, its debits as (day, amount as text, currency)), before today."""
    monthly = _every(today, 30, 12)
    return {
        "NL01RENT0000000001": ("Woonstichting", "cat_housing",
                               [(d, "1250.00", "EUR") for d in monthly]),
        "NL02KPNX0000000002": ("KPN B.V.", "cat_entertainment",
                               [(d, "25.00", "EUR") for d in monthly]
                               + [(today - timedelta(days=95), "300.00", "EUR")]),
        "NL03OVER0000000003": ("Lessen Over", "cat_education",
                               [(d, "17.31", "EUR") for d in _every(today, 7, 10)]),
        "NL04UNDR0000000004": ("Lessen Onder", "cat_education",
                               [(d, "17.30", "EUR") for d in _every(today, 7, 10)]),
        "NL05QRTR0000000005": ("Verzekeraar Kwartaal", "cat_home",
                               [(d, "300.00", "EUR") for d in _every(today, 91, 4)]),
        "NL06YEAR0000000006": ("Jaarcontributie", "cat_sport",
                               [(d, "120.00", "EUR") for d in _every(today, 365, 2)]),
        "US07USDM0000000007": ("Cloud Storage Inc", "cat_entertainment",
                               [(d, "93.75", "USD") for d in monthly]),
        "US08USDW0000000008": ("Weekly Club", "cat_sport",
                               [(d, "20.00", "USD") for d in _every(today, 7, 9)]),
        "JP09YENM0000000009": ("Yen Service", "cat_entertainment",
                               [(d, "2000", "JPY") for d in monthly[-6:]]),
        "NL10MIXD0000000010": ("Twee Valuta", "cat_fixed_costs",
                               [(d, ("40.00", "50.00")[n % 2], ("EUR", "USD")[n % 2])
                                for n, d in enumerate(monthly[-6:])]),
        "GB11PNDS0000000011": ("Pound Service", "cat_entertainment",
                               [(d, "15.00", "GBP") for d in monthly[-4:]]),
        "NL12STEP0000000012": ("Hypotheekbank", "cat_housing",
                               [(d, ("50.00", "60.00")[n >= 9], "EUR") for n, d in enumerate(monthly)]),
        "NL13CREE0000000013": ("Waterbedrijf", "cat_fixed_costs",
                               [(d, ("40.00", "44.00")[n >= 3], "EUR")
                                for n, d in enumerate(_every(today, 30, 13))]),
        "NL14HALF0000000014": ("Halve Cent", "cat_entertainment",
                               [(d, ("10.00", "10.01")[n % 2], "EUR") for n, d in enumerate(monthly[-4:])]),
        "NL15RISE0000000015": ("Stijgende Post", "cat_fixed_costs",
                               [(d, f"{100 + 3 * n}.00", "EUR") for n, d in enumerate(monthly[-8:])]),
    }


async def _seed(db: AsyncSession, today: date) -> dict[str, tuple[str, str, list[tuple[date, str, str]]]]:
    db.add_all(
        ExchangeRate(currency=code, rate=1.0 / float(quote), quote=quote, source="ecb")
        for code, quote in _QUOTES.items()
    )
    ledger = _ledger(today)
    for iban, (payee, category, debits) in ledger.items():
        for n, (day, text, currency) in enumerate(debits):
            db.add(Transaction(
                id=f"{iban[2:6]}_{n:02d}", account_id=None, booking_date=day, amount=-float(text),
                currency=currency, counterparty_name=payee, counterparty_iban=iban,
                category_id=category, categorization_source="dictionary",
                is_internal_transfer=False, is_manual_override=False,
            ))
    await db.flush()
    invalidate_recurring_cache()
    return ledger


def _float_cents(value: float | Money | None) -> int | None:
    """A figure in whole minor units, as `money_parity` records it: a float the old code handed on,
    or a `Money`."""
    if value is None:
        return None
    exact = value.amount if isinstance(value, Money) else Decimal(repr(value))
    return int(exact.scaleb(2).quantize(Decimal(1), rounding=ROUND_HALF_UP))


async def _decisions(db: AsyncSession, today: date) -> dict[str, tuple[Any, ...]]:
    groups = await detect_recurring_expenses(db, reference=today)
    creep = {
        i.id: i.severity
        for i in await insights._price_creep(
            today=today, recurring=groups, conversion=await exact_figures.conversion(db)
        )
    }
    return {
        g.key_value: (
            n,
            g.cadence,
            g.is_active,
            g.is_subscription,
            g.is_fixed_cost,
            g.confidence,
            g.amount_trend,
            (g.next_expected_date - today).days if g.next_expected_date else None,
            g.occurrences,
            g.figures is not None and g.figures.monthly_equivalent_year_ago is not None,
            g.unconvertible_currency,
            len(g.payments),
            creep.get(f"price_creep:{g.key_kind}:{g.key_value}"),
        )
        for n, g in enumerate(groups)
    }


def _float_figures(group: RecurringExpenseGroup) -> tuple[int | None, ...]:
    if group.figures is None:
        return (None,) * 5
    return tuple(
        _float_cents(getattr(group.figures, name))
        for name in (*FIGURES, "monthly_equivalent_year_ago")
    )


#: What the detector decides about a group, in this order (`_decisions`).
DECISION_COLUMNS = (
    "position", "cadence", "active", "subscription", "fixed_cost", "confidence", "trend",
    "next_in_days", "occurrences", "year_ago", "withheld", "payments", "price_creep",
)

#: The float code before #1849, with EUR as the base, on the ledger above: what it decided. The
#: yearly charge of NL06 is in no table: one payment lies in the window, and that was no group
#: (`YEARLY_KEPT` below).
DECISIONS_BEFORE: dict[str, tuple[Any, ...]] = {
    "GB11PNDS0000000011": (
        13, "monthly", True, True, False, 0.881, None, 0, 4, False, "GBP", 0, None,
    ),
    "JP09YENM0000000009": (
        11, "monthly", True, True, False, 0.976, 0.0, 0, 6, False, None, 6, None,
    ),
    "NL01RENT0000000001": (
        0, "monthly", True, False, True, 1.0, 0.0, 0, 12, False, None, 12, None,
    ),
    "NL02KPNX0000000002": (
        10, "monthly", True, True, False, 0.722, 0.0, 0, 13, False, None, 13, None,
    ),
    "NL03OVER0000000003": (
        3, "weekly", True, True, False, 1.0, 0.0, 0, 10, False, None, 10, None,
    ),
    "NL04UNDR0000000004": (
        5, "weekly", True, True, False, 1.0, 0.0, 0, 10, False, None, 10, None,
    ),
    "NL05QRTR0000000005": (
        2, "quarterly", True, False, True, 0.881, None, 1, 4, False, None, 4, None,
    ),
    "NL10MIXD0000000010": (
        9, "monthly", True, False, True, 0.976, 0.0, 0, 6, False, None, 6, None,
    ),
    "NL12STEP0000000012": (
        7, "monthly", True, False, True, 0.867, 20.0, 0, 12, False, None, 12, None,
    ),
    "NL13CREE0000000013": (
        8, "monthly", True, False, True, 0.939, 10.0, 0, 13, True, None, 13, "warning",
    ),
    "NL14HALF0000000014": (
        12, "monthly", True, True, False, 0.88, None, 0, 4, False, None, 4, None,
    ),
    "NL15RISE0000000015": (
        1, "monthly", True, False, True, 0.91, 14.6, 0, 8, False, None, 8, None,
    ),
    "US07USDM0000000007": (
        4, "monthly", True, True, False, 1.0, 0.0, 0, 12, False, None, 12, None,
    ),
    "US08USDW0000000008": (
        6, "weekly", True, True, False, 1.0, 0.0, 0, 9, False, None, 9, None,
    ),
}

#: The float code before #1849, with EUR as the base: each figure in whole cents, in the order of
#: `FIGURES` and then the year-ago monthly level.
FIGURES_BEFORE: dict[str, tuple[int | None, ...]] = {
    "GB11PNDS0000000011": (
        None, None, None, None, None,
    ),
    "JP09YENM0000000009": (
        1250, 1250, 1250, 15208, None,
    ),
    "NL01RENT0000000001": (
        125000, 125000, 125000, 1520833, None,
    ),
    "NL02KPNX0000000002": (
        2500, 2500, 2500, 30417, None,
    ),
    "NL03OVER0000000003": (
        1731, 1731, 7501, 90259, None,
    ),
    "NL04UNDR0000000004": (
        1730, 1730, 7497, 90207, None,
    ),
    "NL05QRTR0000000005": (
        30000, 30000, 10000, 120330, None,
    ),
    "NL10MIXD0000000010": (
        4000, 4000, 4000, 48667, None,
    ),
    "NL12STEP0000000012": (
        6000, 6000, 6000, 73000, None,
    ),
    "NL13CREE0000000013": (
        4400, 4400, 4400, 53533, 4000,
    ),
    "NL14HALF0000000014": (
        1000, 1001, 1000, 12173, None,
    ),
    "NL15RISE0000000015": (
        11050, 12100, 11050, 134442, None,
    ),
    "US07USDM0000000007": (
        7500, 7500, 7500, 91250, None,
    ),
    "US08USDW0000000008": (
        1600, 1600, 6933, 83429, None,
    ),
}


#: The one decision that moved on purpose: an unconvertible group keeps its four payments in pounds,
#: where the float code kept none, so a report withholds every month they fall in (#1849).
PAYMENTS_KEPT = {"GB11PNDS0000000011": 4}

#: The one group added on purpose (TIME-4): NL06's yearly charge, paid 730 and 365 days ago, renews
#: today, and the 400-day window held only its last payment, so it was in no list; it now reads the
#: payment a year before that (`_with_the_year_before`). It ranks above the pounds, still last.
YEARLY_KEPT: dict[str, tuple[Any, ...]] = {
    "NL06YEAR0000000006": (
        13, "yearly", True, True, False, 0.786, None, 0, 2, True, None, 2, None,
    ),
}
YEARLY_KEPT_FIGURES = {"NL06YEAR0000000006": (12000, 12000, 1000, 12000, 1000)}
POSITION_MOVED = {"GB11PNDS0000000011": 14}

#: THE NEXT EXPECTED DAY FOLLOWS THE CALENDAR (#1639, #1929): a monthly or quarterly bill is next due
#: on the same day a month or a quarter after its last debit, clamped to that month's last day. The
#: ledger steps 30 and 91 days, so how far off that day is depends on the months behind today:
#: `DECISIONS_BEFORE` was recorded on 3 October 2026, after a September of 30 days, and holds 0 and 1.
#: Read as fixed numbers they turned the gate red from 31 October 2026, after a 31-day October.
CALENDAR_MONTHS = {"monthly": 1, "quarterly": 3}
RECORDED_ON = date(2026, 10, 3)


def _calendar_step(day: date, months: int) -> date:
    year, month = divmod(day.month - 1 + months, 12)
    year, month = day.year + year, month + 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def _next_in_days(iban: str, today: date) -> Any:
    """The next-expected column of `DECISIONS_BEFORE` on `today`: on the calendar for a calendar
    cadence, as recorded for the others."""
    row = DECISIONS_BEFORE[iban]
    months = CALENDAR_MONTHS.get(row[DECISION_COLUMNS.index("cadence")])
    if months is None:
        return row[DECISION_COLUMNS.index("next_in_days")]
    last = max(day for day, _text, _currency in _ledger(today)[iban][2])
    return (_calendar_step(last, months) - today).days


def test_the_calendar_column_is_the_recorded_one_on_the_day_it_was_recorded() -> None:
    column = DECISION_COLUMNS.index("next_in_days")
    assert {iban: _next_in_days(iban, RECORDED_ON) for iban in DECISIONS_BEFORE} == {
        iban: row[column] for iban, row in DECISIONS_BEFORE.items()
    }
    # After a 31-day month a monthly bill is a day further off; a quarter after 30 November is
    # 28 February, the day before 1 March.
    assert _next_in_days("NL01RENT0000000001", date(2026, 10, 31)) == 1
    assert _next_in_days("NL05QRTR0000000005", date(2027, 3, 1)) == -1


async def test_every_decision_is_the_float_codes(db_session: AsyncSession) -> None:
    today = today_local()
    await _seed(db_session, today)
    payments = DECISION_COLUMNS.index("payments")
    next_in_days = DECISION_COLUMNS.index("next_in_days")
    expected = {}
    for iban, row in DECISIONS_BEFORE.items():
        decided = list(row)
        decided[next_in_days] = _next_in_days(iban, today)
        decided[payments] = PAYMENTS_KEPT.get(iban, row[payments])
        decided[0] = POSITION_MOVED.get(iban, row[0])
        expected[iban] = tuple(decided)
    for iban, row in YEARLY_KEPT.items():
        # A year on, on the calendar: a day further off while the past year holds a 29 February.
        last = max(day for day, _text, _currency in _ledger(today)[iban][2])
        decided = list(row)
        decided[next_in_days] = (_calendar_step(last, 12) - today).days
        expected[iban] = tuple(decided)

    assert await _decisions(db_session, today) == expected


#: The one place the exact figures and the float code's part, each named (#1849): NL14's median is
#: 10.005 exactly, the middle of 10.00 and 10.01. The float code held it as 10.004999… and the
#: monthly figure made of it rounded down to 10.00; rounded once, a half away from zero, it is 10.01.
#: Its annual cost (10.005 × 365 / 30 = 121.7275) rounds to 121.73 both ways.
NAMED_DIFFERENCES = {"NL14HALF0000000014": (1001, 1001, 1001, 12173, None)}


async def test_every_figure_is_the_float_codes_to_the_cent(db_session: AsyncSession) -> None:
    today = today_local()
    await _seed(db_session, today)

    groups = await detect_recurring_expenses(db_session, reference=today)

    # THE ANNUAL COST LEFT THE FLOAT CODE'S FORMULA (#2270): twelve months of the monthly figure,
    # not 365 over the median interval, so that column is held by the exact oracle below alone.
    def without_annual(figures: tuple[int | None, ...]) -> tuple[int | None, ...]:
        return figures[:3] + figures[4:]

    assert {g.key_value: without_annual(_float_figures(g)) for g in groups} == {
        key: without_annual(figures)
        for key, figures in {**FIGURES_BEFORE, **NAMED_DIFFERENCES, **YEARLY_KEPT_FIGURES}.items()
    }
    assert FIGURES_BEFORE["NL14HALF0000000014"][:3] == (1000, 1001, 1000)


def _cents(value: Fraction, exponent: int = 2) -> int:
    """A figure in whole minor units (two decimals unless `exponent` says), a half away from zero."""
    scaled = value * 10**exponent
    whole, rest = divmod(abs(scaled.numerator), scaled.denominator)
    whole += 2 * rest >= scaled.denominator
    return whole if scaled >= 0 else -whole


def _oracle(iban: str, debits: list[tuple[date, str, str]], cadence: str, base: str,
            today: date) -> tuple[int, ...]:
    """The figures in exact fractions at the quotes, each rounded once: the typical amount (the
    median; for NL12 the level it settled on; for NL02 without the device sold on its account),
    the last amount, a month of it, a year of it, and, for NL13 and NL06, a month a year ago."""
    def in_base(text: str, currency: str) -> Fraction:
        return Fraction(Decimal(text)) * _PER_EURO[base] / _PER_EURO[currency]

    kept = [debit for debit in debits if not (iban.startswith("NL02") and debit[1] == "300.00")]
    amounts = [in_base(text, currency) for _, text, currency in kept]
    typical = Fraction(statistics.median(amounts))
    if iban.startswith("NL12"):
        typical = in_base("60.00", "EUR")
    ratio = Fraction(_MONTHLY_FACTOR[cadence]).limit_denominator(12)
    figures = (
        _cents(typical),
        _cents(in_base(*max(debits)[1:])),
        _cents(typical * ratio),
        _cents(typical * ratio * 12),
    )
    if iban.startswith("NL13"):
        return (*figures, _cents(in_base("40.00", "EUR") * ratio))
    if iban.startswith("NL06"):
        return (*figures, _cents(in_base("120.00", "EUR") * ratio))
    return figures


async def test_every_figure_is_the_exact_one_rounded_once(
    db_session: AsyncSession, base_currency: str
) -> None:
    today = today_local()
    ledger = await _seed(db_session, today)

    groups = {g.key_value: g for g in await detect_recurring_expenses(db_session, reference=today)}

    pounds = groups.pop("GB11PNDS0000000011")
    assert pounds.figures is None and pounds.unconvertible_currency == "GBP"
    assert [paid for _day, paid in pounds.payments] == [Money(Decimal("15.00"), "GBP")] * 4
    assert set(groups) == {*DECISIONS_BEFORE, *YEARLY_KEPT} - {"GB11PNDS0000000011"}
    for iban, group in groups.items():
        assert group.figures is not None, iban
        exact = [figure for figure in group.figures if figure is not None]
        assert {figure.currency for figure in exact} == {base_currency}, iban
        assert tuple(to_minor(figure) for figure in exact) == _oracle(
            iban, ledger[iban][2], group.cadence, base_currency, today
        ), iban


async def test_the_largest_monthly_figure_comes_first(
    db_session: AsyncSession, base_currency: str
) -> None:
    today = today_local()
    await _seed(db_session, today)

    groups = await detect_recurring_expenses(db_session, reference=today)

    monthly = [to_minor(g.figures.monthly_equivalent) for g in groups if g.figures is not None]
    assert monthly == sorted(monthly, reverse=True)
    assert groups[-1].figures is None


def test_each_ratio_is_the_float_factor_it_replaces() -> None:
    assert set(_MONTHLY_RATIO) == set(_MONTHLY_FACTOR)
    for cadence, ratio in _MONTHLY_RATIO.items():
        assert float(ratio) == _MONTHLY_FACTOR[cadence], cadence
    assert _MONTHLY_RATIO["weekly"] == Fraction(52, 12)


def test_base_ratio_is_the_ratio_to_base_rounds_once() -> None:
    """`fx.base_ratio` is what `fx.to_base` multiplies by before its one rounding: for every pair
    of currencies here, an amount times the ratio, rounded once, is `to_base` of it; a currency
    `to_base` withholds has no ratio."""
    quotes = {code: Decimal(quote) for code, quote in _QUOTES.items()}
    for base in ("EUR", "USD", "JPY"):
        for currency in ("EUR", "USD", "JPY"):
            ratio = fx.base_ratio(currency, base, quotes)
            assert ratio == _PER_EURO[base] / _PER_EURO[currency], (currency, base)
            for minor in (1, 5, 1999, 123457, -98765):
                amount = from_minor(minor, currency)
                expected = fx.to_base(amount, base, quotes)
                assert expected is not None
                exponent = 0 if base == "JPY" else 2
                assert to_minor(expected) == _cents(Fraction(amount.amount) * ratio, exponent)
        assert fx.base_ratio("GBP", base, quotes) is None
    assert fx.base_ratio("EUR", "GBP", quotes) is None


def test_the_score_thresholds_compare_the_exact_monthly_amount() -> None:
    """The subscription score's 75 and 150 and the fixed-cost score's 100 and 300 are compared with
    the exact monthly amount in the base, before its figure is rounded: a weekly 17.31 is 75.01 a
    month and over the line, a weekly 17.30 is 74.97 and under it, and 75 itself is under it. A
    withheld amount scores on neither side."""
    common: dict[str, Any] = {
        "cadence": "monthly", "confidence": 0.9, "occurrences": 6, "category_id": None,
        "category_name": None, "label": "Payee",
    }
    weekly = _MONTHLY_RATIO["weekly"]
    over = _subscription_signal_score(monthly_equivalent=Fraction(1731, 100) * weekly, **common)
    under = _subscription_signal_score(monthly_equivalent=Fraction(1730, 100) * weekly, **common)
    at = _subscription_signal_score(monthly_equivalent=Fraction(75), **common)
    assert under == at == over + 1
    assert _subscription_signal_score(monthly_equivalent=None, **common) == over
    assert _subscription_signal_score(monthly_equivalent=Fraction(15001, 100), **common) == over - 2
    assert _subscription_signal_score(monthly_equivalent=Fraction(150), **common) == over

    def fixed(monthly: Fraction | None) -> int:
        return _fixed_cost_signal_score(monthly_equivalent=monthly, **common)

    assert fixed(Fraction(100)) == fixed(None)
    assert fixed(Fraction(10001, 100)) == fixed(None) + 1
    assert fixed(Fraction(300)) == fixed(None) + 1
    assert fixed(Fraction(30001, 100)) == fixed(None) + 3
