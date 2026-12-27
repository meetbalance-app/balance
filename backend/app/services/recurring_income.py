"""Recurring income — the credit-side sibling of the fixed-cost detector (#405).

Read-only analysis, derived from existing transactions: per counterparty an estimated cadence
(weekly / biweekly / semimonthly / monthly / quarterly / yearly), the typical amount, the number of
observations, the last booking and the next expected credit. Served by ``GET /api/v1/dashboard/recurring-income``.

WHAT THIS IS NOT. It is not the fixed-cost detector run with the sign flipped. That detector reads
SEPA mandates, subscription labels, category hints and pinned overrides — all evidence about
things one PAYS. Income has none of those, so the rule here is the plain statistical core the two
share: the same counterparty at least ``_MIN_OCCURRENCES`` times, intervals that fit one cadence
band and stay regular, amounts that stay within ``_MAX_AMOUNT_DEVIATION`` of their median.

ONE FORECAST COUPLING (#1863), and only for a pay that comes more than once a month: the forecast
counts the paydays such a pay still has to come this month (``paydays_until``), because a calendar
month holds two or three of them and its usual month holds two. The forecast's
``salary_expected_date`` reads the same paydays of a salary for its next one (#1865). Everything
else here feeds nothing: ``build_forecast_in_base`` reads ``upcoming_fixed`` and
``monthly_recurring``.

Detection rules:
- Credits only (``amount_minor > 0``), no internal transfers, no hidden duplicates, nothing on an
  account the reader hid (#1621).
- Group by the same key the expenses use: normalised IBAN wins, otherwise normalised name.
- At least ``_MIN_OCCURRENCES`` (3) bookings; cadence from the median interval; erratic intervals
  (spread over one median) or amounts (spread over half the median) → not recurring.
- A row whose currency has no quote makes its group unmeasurable: the cadence stands, its money
  (``figures``) is ``None`` and ``unconvertible_currency`` says why — the same contract the
  expenses' groups keep, for the same reason (a figure nobody can compute is withheld, never zero).

EXACT, IN THE INSTALLATION'S BASE (#1849, ADR-0045). The credits are read as their ``amount_minor``
twins and a group's money is computed with ``Money``: the median, the last amount, and the median
times an exact ratio a month and a year. Each figure is divided and converted into the base in ONE
rounding, the money core's (``fx.to_base`` with ``per``): a group's currency is converted once per
figure, never row by row. A group whose credits came in more than one currency has no one currency
to take a median in, so its rows are each converted first, the one place a row is.
"""

from __future__ import annotations

import calendar
import statistics
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction
from typing import NamedTuple

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money, from_minor, to_minor
from app.core.timezone import today_local
from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction
from app.services import fx
from app.services.account_balances import converts_to_base
from app.services.recurring_expenses import (
    _CADENCE_MONTHS,
    _MAX_AMOUNT_DEVIATION,
    _MIN_OCCURRENCES,
    _MONTHLY_FACTOR,
    _classify_cadence,
    _closed,
    _derive_display_label,
    _every_four_weeks,
    _interval_days,
    _months_on,
    _nearest,
    _next_on_the_calendar,
    _trim_extremes,
    _TxRow,
    _usual_day,
    recurring_key,
)

# The private helpers above are imported on purpose: one definition of "what is a cadence",
# "what is this counterparty's key" and, since #1639, "which calendar day comes next" for both
# directions of money, so the two lists cannot drift apart on the arithmetic that makes them lists.

# A PAY EVERY TWO WEEKS (#1829), the commonest rhythm of a salary in the United States: 26 a year,
# three in some months, a cadence of the income side's own. Its monthly amount is the year's
# average, 26/12 of one payment, never the count in one month. TWICE A MONTH ON FIXED DAYS (#1863),
# the 15th and the last day or the 1st and the 15th: 24 a year, its monthly amount two payments.
#
# EXACT RATIOS (#1849): the expenses' factors are written as floats (52/12, 1/3, 1/12), so each is
# read back as the ratio of whole numbers it was written as, the nearest with a denominator of at
# most twelve, and ``test_recurring_income_parity.py`` holds each ratio to its float.
_MONTHLY_RATIO_INCOME: dict[str, Fraction] = {
    **{cadence: Fraction(factor).limit_denominator(12) for cadence, factor in _MONTHLY_FACTOR.items()},
    "biweekly": Fraction(26, 12),
    "semimonthly": Fraction(2),
    "fourweekly": Fraction(13, 12),
}
_SEMIMONTHLY_PER_YEAR = 24
_DAYS_PER_YEAR = 365

#: The rhythms that pay more than once a month: the forecast counts each of their paydays (#1863).
_MORE_THAN_MONTHLY = frozenset({"weekly", "biweekly", "semimonthly", "fourweekly"})


def _every_two_weeks(interval_days: list[float], median_days: float) -> bool:
    """Whether credits come every two weeks: every gap 12 to 16 days (a payday a holiday moved
    included; ``interval_days`` has one outlier at each end set aside) around a median of 14.

    Twice a month on fixed days is 24 a year, not 26, and is not this: on the 1st and the 15th
    it has gaps of 17 days, on the 15th and the last day a median of 15. Read as 26 a year its
    monthly amount would be 8% too high.
    """
    return median_days <= 14.5 and all(12 <= v <= 16 for v in interval_days)


def _twice_a_month(interval_days: list[float]) -> bool:
    """Whether credits come twice a month on two fixed days (#1863): gaps of 13 to 17 days, 12 to
    19 where a weekend moved a payday (``interval_days`` has one outlier at each end set aside),
    that average the year's 365.25 / 24 = 15.2 days. A pay every two weeks averages 14.0; it is
    asked for first and never reaches this.
    """
    return 14.6 <= statistics.fmean(interval_days) <= 16 and all(12 <= v <= 19 for v in interval_days)


def _turn_days(ordered: Sequence[_Credit]) -> tuple[int, int]:
    """The two days of the month a pay twice a month is due on (#2826, APP-11): the usual day of the
    credits that take the last credit's turn, then of the others, read as a bill's usual day is
    (`recurring_expenses._usual_day`, #2006), so a payday a weekend moved stays the day it paid."""
    latest_first = [tx.booking_date for tx in reversed(ordered)]
    return _usual_day(latest_first[::2]), _usual_day(latest_first[1::2])


def _turn_shift(ordered: Sequence[_Credit], turn_days: tuple[int, int]) -> int:
    """Which way this payer moves a payday a weekend or a bank holiday closes (#2826, APP-11): +1 to
    the next working day, -1 to the one before, 0 where the history shows no move. The way most of
    its last dozen moved credits went, each measured against the nearer of the two turn days, and
    only a move of at most four days off a closed day: a missed pay shifts no turn onto the other."""
    moves = []
    for credit in ordered[-12:]:
        booked = credit.booking_date
        nominal = min(
            (_nearest(booked, turn) for turn in turn_days),
            key=lambda on: (abs((on - booked).days), on),
        )
        if 0 < abs(move := (booked - nominal).days) <= 4 and _closed(nominal):
            moves.append(move)
    later, earlier = sum(1 for m in moves if m > 0), sum(1 for m in moves if m < 0)
    return 1 if later > earlier else -1 if earlier > later else 0


def _books_on(day: date, shift: int) -> date:
    """The day a payday's credit books: its own, or the working day ``shift`` moves a closed one to."""
    while shift and _closed(day):
        day += timedelta(days=shift)
    return day


def _turns_from(day: date, turn_days: tuple[int, int]) -> list[date]:
    """The paydays of both turns in ``day``'s month and the next, on or after ``day``, in order."""
    return sorted(
        on for months in (0, 1) for turn in turn_days if (on := _months_on(day, months, turn)) >= day
    )


def _a_month_on(day: date) -> date:
    """The same day a month on, clamped to the month's end; a month's last day stays the last day,
    which is what a salary on the 15th and the last day means by it."""
    year, month = (day.year + 1, 1) if day.month == 12 else (day.year, day.month + 1)
    last = calendar.monthrange(year, month)[1]
    if day.day == calendar.monthrange(day.year, day.month)[1]:
        return date(year, month, last)
    return date(year, month, min(day.day, last))


class IncomeFigures(NamedTuple):
    """A group's money, exactly, in the installation's base (#1849)."""

    average: Money
    last: Money
    monthly_equivalent: Money
    annual: Money


@dataclass
class RecurringIncomeGroup:
    """A recurring credit that was detected — and, separately, what it brings in.

    The dates and the money are different kinds of fact (see ``RecurringExpenseGroup``): an
    unconvertible group keeps its cadence, dates, count and label, and its ``figures`` are ``None``
    with ``unconvertible_currency`` naming why.
    """

    key_kind: str
    key_value: str
    label: str
    counterparty_iban: str | None
    category_id: str | None
    category_name: str | None
    cadence: str
    occurrences: int
    first_date: date
    last_date: date
    next_expected_date: date | None
    is_active: bool
    confidence: float
    unconvertible_currency: str | None = None
    #: The group's money, exactly, in the base; ``None`` where it is withheld (#1849).
    figures: IncomeFigures | None = None
    #: Twice a month, the two days of the month it is due on, the last credit's first; 31 stands
    #: for a month's last day (#2826, APP-11). ``None`` reads the turns off the booking days.
    turn_days: tuple[int, int] | None = None
    #: Which way the payer moves a payday that falls on a closed day: +1 later, -1 earlier, 0 none.
    turn_shift: int = 0


@dataclass(frozen=True, slots=True)
class _Credit:
    """A credit as the detector reads it (#1849): its amount exactly, in its own currency, or
    ``None`` where that currency has no figure in the base."""

    id: str
    amount: Money | None
    currency: str
    booking_date: date
    counterparty_iban: str | None
    counterparty_name: str | None
    description: str | None
    category_id: str | None


def _label(credit: _Credit, fallback: str) -> str:
    """The expenses' display label (``_derive_display_label``), which reads a row's names and never
    its amount: the row it is handed carries none."""
    return _derive_display_label(
        _TxRow(
            id=credit.id,
            amount=None,
            currency=credit.currency,
            booking_date=credit.booking_date,
            counterparty_iban=credit.counterparty_iban,
            counterparty_name=credit.counterparty_name,
            description=credit.description,
            category_id=credit.category_id,
            is_recurring_override=None,
            sepa_mandate_ref=None,
        ),
        fallback,
    )


def _in_one_currency(
    amounts: list[Money], base: str, quotes: Mapping[str, Decimal], coin_prices: Mapping[str, Decimal]
) -> list[Money] | None:
    """A group's amounts in one currency: their own when they share one, else each in the base, the
    one place a row is converted on its own (a median has no total per currency to convert)."""
    if len({amount.currency for amount in amounts}) == 1:
        return amounts
    converted = [fx.to_base(amount, base, quotes, coin_prices) for amount in amounts]
    if None in converted:
        return None
    return [amount for amount in converted if amount is not None]


def _median(amounts: list[Money]) -> tuple[Money, int]:
    """The median of ``amounts`` (one currency) as the sum of the one or two middle amounts and how
    many they are: exact, so every figure made of it is rounded once."""
    ordered = sorted(amounts, key=to_minor)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle], 1
    return ordered[middle - 1] + ordered[middle], 2


def _figures(
    amounts: list[Money],
    cadence: str,
    median_days: float,
    base: str,
    quotes: Mapping[str, Decimal],
    coin_prices: Mapping[str, Decimal],
) -> IncomeFigures | None:
    """The four figures of a group whose ``amounts`` share one currency, in the base: the median,
    the last amount, and the median times the cadence's exact ratio a month and a year (a year is
    365 over ``median_days``, the median interval, unless the pay comes twice a month). Each is
    divided and converted in ONE rounding (``fx.to_base`` with ``per``), so a month of a salary in
    another currency is not a rounded figure rounded again. ``None`` where one has no figure in the
    base, which withholds them all."""
    total, count = _median(amounts)
    per_month = _MONTHLY_RATIO_INCOME[cadence]
    # Twice a month is 24 a year: its median step, 14 or 15 days, does not say so.
    per_year = (
        Fraction(_SEMIMONTHLY_PER_YEAR)
        if cadence == "semimonthly"
        else _DAYS_PER_YEAR / Fraction(median_days)
    )

    def share(ratio: Fraction) -> Money | None:
        """``total / count`` times ``ratio`` in the base, rounded once."""
        times = from_minor(to_minor(total) * ratio.numerator, total.currency)
        return fx.to_base(times, base, quotes, coin_prices, per=count * ratio.denominator)

    average = share(Fraction(1))
    last = fx.to_base(amounts[-1], base, quotes, coin_prices)
    monthly = share(per_month)
    annual = share(per_year)
    if average is None or last is None or monthly is None or annual is None:
        return None
    return IncomeFigures(average=average, last=last, monthly_equivalent=monthly, annual=annual)


async def detect_recurring_income(
    session: AsyncSession,
    *,
    lookback_days: int = 400,
    reference: date | None = None,
) -> list[RecurringIncomeGroup]:
    """Detect recurring credits and return them sorted by monthly equivalent, largest first."""
    today = reference or today_local()
    window_start = today - timedelta(days=lookback_days)
    base = await fx.get_base_currency(session)
    quotes = await fx.load_quotes(session)
    coin_prices = await fx.load_coin_prices(session)

    result = await session.execute(
        select(
            Transaction.id,
            Transaction.amount_minor,
            Transaction.currency,
            Transaction.booking_date,
            Transaction.counterparty_iban,
            Transaction.counterparty_name,
            Transaction.description,
            Transaction.category_id,
        ).where(
            Transaction.amount_minor > 0,
            Transaction.is_internal_transfer.is_(False),
            Transaction.duplicate_of_id.is_(None),
            # A credit on an account the reader hid is no evidence either (#1621).
            Account.booking_counts_in_totals(),
            Transaction.booking_date >= window_start,
            # A credit dated ahead is not evidence yet — the same bound the expenses keep.
            Transaction.booking_date <= today,
        )
    )
    txs: list[_Credit] = []
    for row in result.all():
        code = (row.currency or base).upper()
        txs.append(
            _Credit(
                id=row.id,
                amount=(
                    from_minor(row.amount_minor, code)
                    if converts_to_base(code, base, quotes, coin_prices)
                    else None
                ),
                currency=row.currency,
                booking_date=row.booking_date,
                counterparty_iban=row.counterparty_iban,
                counterparty_name=row.counterparty_name,
                description=row.description,
                category_id=row.category_id,
            )
        )

    category_ids = {tx.category_id for tx in txs if tx.category_id}
    category_names: dict[str, str] = {}
    if category_ids:
        rows = (await session.execute(select(Category.id, Category.name).where(Category.id.in_(category_ids)))).all()
        category_names = {row[0]: row[1] for row in rows}

    groups: dict[tuple[str, str], list[_Credit]] = defaultdict(list)
    for tx in txs:
        key = recurring_key(tx.counterparty_iban, tx.counterparty_name)
        if key is not None:
            groups[key].append(tx)

    detected: list[RecurringIncomeGroup] = []
    for (kind, value), members in groups.items():
        if len(members) < _MIN_OCCURRENCES:
            continue
        ordered = sorted(members, key=lambda t: t.booking_date)
        intervals = _interval_days([tx.booking_date for tx in ordered])
        if len(intervals) < _MIN_OCCURRENCES - 1:
            continue
        median_interval = statistics.median(intervals)
        interval_sample = _trim_extremes([float(days) for days in intervals])
        cadence = (
            ("fourweekly" if _every_four_weeks(intervals, interval_sample) else None)
            or _classify_cadence(median_interval)
            or ("biweekly" if _every_two_weeks(interval_sample, median_interval) else None)
            or ("semimonthly" if _twice_a_month(interval_sample) else None)
        )
        if cadence is None or median_interval <= 0:
            continue
        interval_spread = (
            (max(interval_sample) - min(interval_sample)) / median_interval if len(interval_sample) > 1 else 0.0
        )
        if interval_spread > 1.0:
            continue

        unconvertible_currency = next((tx.currency for tx in ordered if tx.amount is None), None)
        amount_spread = 0.0
        figures: IncomeFigures | None = None
        if unconvertible_currency is None:
            amounts = _in_one_currency(
                [tx.amount for tx in ordered if tx.amount is not None], base, quotes, coin_prices
            )
            if amounts is None:
                unconvertible_currency = ordered[-1].currency
            else:
                total, _ = _median(amounts)
                if to_minor(total) <= 0:
                    continue
                # The spread is a ratio of amounts of one currency: in minor units, it is the same.
                amount_sample = _trim_extremes(sorted(to_minor(amount) for amount in amounts))
                sample_median = statistics.median(amount_sample)
                amount_spread = (
                    (max(amount_sample) - min(amount_sample)) / sample_median
                    if len(amount_sample) > 1 and sample_median > 0
                    else 0.0
                )
                if amount_spread > _MAX_AMOUNT_DEVIATION:
                    continue
                figures = _figures(amounts, cadence, median_interval, base, quotes, coin_prices)
                if figures is None:
                    unconvertible_currency = ordered[-1].currency

        last_tx = ordered[-1]
        turns = _turn_days(ordered) if cadence == "semimonthly" else None
        if turns is not None and turns[0] == turns[1]:
            # A missed pay put both turns on one day: no reading of two days, the booking days stand.
            turns = None
        label = _label(last_tx, value)
        # nan-ok: observation COUNT and day-gap RATIOS — never a withheld amount
        occ_score = min(1.0, (len(members) - _MIN_OCCURRENCES) / 7.0 + 0.5)
        amount_score = max(0.0, 1.0 - (amount_spread / _MAX_AMOUNT_DEVIATION))
        interval_score = max(0.0, 1.0 - interval_spread)
        confidence = round((occ_score + amount_score + interval_score) / 3.0, 3)

        detected.append(
            RecurringIncomeGroup(
                key_kind=kind,
                key_value=value,
                label=label,
                counterparty_iban=last_tx.counterparty_iban,
                category_id=last_tx.category_id,
                category_name=category_names.get(last_tx.category_id) if last_tx.category_id else None,
                cadence=cadence,
                occurrences=len(members),
                first_date=ordered[0].booking_date,
                last_date=last_tx.booking_date,
                # Twice a month the two days take turns: the next is the other turn's day after the
                # payday the last credit paid, which a weekend may have moved (#2826, APP-11). A
                # calendar cadence steps from its usual day (#2826, APP-12), as a bill's does
                # (`_usual_day`, #2006): a pay on the last day stays on the last day after February,
                # and a 25th a weekend moved to the 23rd is next due on the 25th.
                next_expected_date=(
                    _turns_from(_nearest(last_tx.booking_date, turns[0]) + timedelta(days=1), turns)[0]
                    if turns is not None
                    else _next_on_the_calendar(
                        last_tx.booking_date,
                        cadence,
                        median_interval,
                        _usual_day([tx.booking_date for tx in ordered]) if cadence in _CADENCE_MONTHS else None,
                    )
                ),
                # Still coming in: the last credit is no more than two cadences ago.
                is_active=(today - last_tx.booking_date).days <= 2 * round(median_interval),
                confidence=confidence,
                unconvertible_currency=unconvertible_currency,
                figures=figures,
                turn_days=turns,
                turn_shift=0 if turns is None else _turn_shift(ordered, turns),
            )
        )

    # Largest first, by the exact monthly figure; an unmeasurable group sorts last rather than
    # wherever the store left it.
    detected.sort(
        key=lambda g: (
            g.figures is None,
            -to_minor(g.figures.monthly_equivalent) if g.figures is not None else 0,
            g.label,
        )
    )
    return detected


def paydays_until(group: RecurringIncomeGroup, *, today: date, until: date) -> list[date]:
    """The paydays a pay that comes more than once a month still has to come on or before ``until``
    (#1863): what the forecast adds to the month, because a month holds two or three paydays of a
    pay every two weeks and the usual month it projects holds two. Empty for every other cadence,
    whose month the baseline already is, and for a group that stopped.

    A payday that has come without its credit is still due for less than one step past its day, as
    a bill is (``recurring_expenses.bills_due``): the next credit moves ``next_expected_date``
    on, so a day that has come means nothing has booked since.
    """
    due = group.next_expected_date
    if not group.is_active or due is None or group.cadence not in _MORE_THAN_MONTHLY:
        return []
    step = (due - group.last_date).days
    if step <= 0 or (today - due).days >= step:
        return []
    days: list[date] = []
    if group.cadence == "semimonthly" and group.turn_days is not None:
        # The month's two paydays from ``due`` on, stepped by the days they are due, not the days a
        # weekend moved them to, and each counted on the day it books (#2826, APP-11): a Saturday
        # the payer pays on the Monday after is next month's money, a Sunday 1st paid on the Friday
        # before is this month's. A week past ``until`` is as far as a move reaches.
        day = due
        while day <= until + timedelta(days=7):
            if (booked := _books_on(day, group.turn_shift)) <= until:
                days.append(booked)
            day = _turns_from(day + timedelta(days=1), group.turn_days)[0]
        return days
    if group.cadence == "semimonthly":
        # The month's two days take turns: after ``due`` comes the last credit's day, a month on.
        turns = [due, _a_month_on(group.last_date)]
        while min(turns) <= until:
            day = min(turns)
            days.append(day)
            turns[turns.index(day)] = _a_month_on(day)
        return days
    day = due
    while day <= until:
        days.append(day)
        day += timedelta(days=step)
    return days
