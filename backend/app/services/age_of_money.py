"""How old the money is that leaves this household — the *age of money*, as a course over time.

WHAT IT MEASURES, and it is not a balance. Every unit of money that leaves was, at some point, one
that arrived. Age of Money is how long ago that was: match each outflow against the inflows that
funded it, oldest first, and count the days between. Exact (the owner's D10, #1849): each movement
is its amount in the base as a fraction, and nothing is rounded; the age is in days.

IT IS DRAWN AS A LINE AND NEVER AS A FIGURE (the designer's ruling of 10 September 2026): a trend
shown among standings gets read as one, and watched daily for movement that means nothing.

THE QUEUE STARTS AT THE BEGINNING OF TIME, NOT AT THE WINDOW. The age of a euro spent in September
depends on when it arrived, which may be years earlier — so the walk always begins at the first
transaction this installation holds and only the OUTPUT is windowed.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from fractions import Fraction
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.transaction import Transaction
from app.services import exact_figures, fx, money_agg

#: How many outflows the average is taken over — the reason it is a WINDOW
#: rather than the whole history is that the figure is meant to answer "how am I living now". Ten
#: purchases is a few days of a household's spending, so the line moves when the habit moves.
OUTFLOWS_AVERAGED = 10

#: How many months the line carries, the designer's figure. Not a constraint of the walk — the
#: queue holds every euro ever — but of what is drawn: a year is where a season shows up.
MONTHS_DRAWN = 12


@dataclass(frozen=True)
class AgeOfMoneyPoint:
    """One month's answer: the month key, and the age in days exactly, or None while nothing can be
    said."""

    month_key: str
    days: Fraction | None


def _month_key(on: date) -> str:
    return f"{on.year:04d}-{on.month:02d}"


def _months_back(through: date, count: int) -> list[str]:
    """The `count` month keys ending on `through`'s own month, oldest first."""
    index = through.year * 12 + (through.month - 1)
    return [f"{(index - back) // 12:04d}-{(index - back) % 12 + 1:02d}" for back in range(count)][
        ::-1
    ]


def age_of_money_series(
    movements: Sequence[tuple[date, Fraction | None]], *, months: list[str]
) -> list[AgeOfMoneyPoint]:
    """The FIFO walk itself, over `(day, amount in the base)` in date order — positive in, negative
    out. One nobody could convert (None) moved the queue by a size unknown: from its month, None.

    SEPARATED FROM ITS QUERY ON PURPOSE. The rule this implements is a queue and a mean, and both
    are worth being able to state a case about in one line of a test rather than through a seeded
    database. The query half is `age_of_money_by_month`, which is thirty lines and no arithmetic.

    OLDEST EURO FIRST, WEIGHTED BY HOW MUCH OF IT WAS SPENT. An outflow of 100 covered by a euro
    from 60 days ago and 99 from yesterday is one day old, near enough — averaging the two DATES
    instead would call it thirty, which is the difference between a household living a month ahead
    and one that has a single old coin in its pocket.

    A EURO THAT NO INFLOW FUNDED IS NOT OLD, IT IS ZERO DAYS OLD. It can happen: a household whose
    history begins mid-stream spends money this walk never saw arrive. Counting it as ancient would
    reward a gap in the data, and dropping the outflow entirely would quietly shorten the window
    the average is taken over. Zero says what happened.

    NOTHING IS REPORTED UNTIL THE WINDOW IS FULL. An average over three outflows is a different
    statistic wearing this one's name, and on a line it would show as a wild opening swing that
    settles down — a shape the reader would read as their own behaviour rather than as arithmetic.
    """
    inflows: deque[list[Any]] = deque()  # [day, amount still unspent]
    recent_days: deque[Fraction] = deque(maxlen=OUTFLOWS_AVERAGED)
    answers_days: dict[str, Fraction | None] = {}
    cursor = 0

    for on, amount in movements:
        while cursor < len(months) and months[cursor] < _month_key(on):
            answers_days[months[cursor]] = _mean_days_or_none(recent_days)
            cursor += 1
        if amount is None:
            recent_days.clear()
            break
        if amount > 0:
            inflows.append([on, amount])
            continue
        outflow = -amount
        if outflow <= 0:
            continue
        covered = Fraction(0)
        weighted_days = Fraction(0)
        while outflow > 0 and inflows:
            oldest = inflows[0]
            taken = min(outflow, oldest[1])
            weighted_days += (on - oldest[0]).days * taken
            covered += taken
            outflow -= taken
            oldest[1] -= taken
            if oldest[1] <= 0:
                inflows.popleft()
        # The uncovered remainder is zero days old and still part of the divisor, so a purchase
        # half-funded by an old euro is half as old rather than fully so.
        total = covered + max(outflow, Fraction(0))
        recent_days.append(weighted_days / total if total > 0 else Fraction(0))

    while cursor < len(months):
        answers_days[months[cursor]] = _mean_days_or_none(recent_days)
        cursor += 1

    return [AgeOfMoneyPoint(month_key=key, days=answers_days[key]) for key in months]


def _mean_days_or_none(ages_days: deque[Fraction]) -> Fraction | None:
    if len(ages_days) < OUTFLOWS_AVERAGED:
        return None
    return sum(ages_days, Fraction(0)) / len(ages_days)


async def age_of_money_by_month(
    db: AsyncSession,
    *,
    through: date,
    months: int = MONTHS_DRAWN,
    conditions: list[Any] | None = None,
    conversion: exact_figures.Conversion | None = None,
) -> list[AgeOfMoneyPoint]:
    """The last `months` months ending on `through`'s month, oldest first.

    EVERY TRANSACTION IS READ, WINDOWED OR NOT, for the reason the module docstring gives: the age
    of a euro spent this month is a fact about when it arrived. `conditions` narrow WHICH movements
    count — the caller passes the report's own scope, so the line answers the same question as the
    blocks around it — and they are applied to the whole history rather than to the window.

    CONVERTED PER ROW into the base, exactly (its twin times `fx.base_ratio`), never raw-added: a
    queue of euros and kronor mixed together would age whichever currency happened to be typed
    first.
    """
    if conversion is None:
        conversion = await exact_figures.conversion(db)
    rows = (
        await db.execute(
            select(
                Transaction.booking_date,
                Transaction.amount_minor,
                Transaction.amount,
                Transaction.currency,
            )
            .where(Transaction.booking_date <= through, *(conditions or []))
            .order_by(Transaction.booking_date, Transaction.id)
        )
    ).all()
    movements = [
        (on, _in_base(minor, amount, money_agg._code(currency, conversion.base), conversion))
        for on, minor, amount, currency in rows
        if on is not None
    ]
    return age_of_money_series(movements, months=_months_back(through, months))


def _in_base(
    minor: int | None, amount: object, code: str, conversion: exact_figures.Conversion
) -> Fraction | None:
    """A booking's amount in the base as an exact fraction; None where it cannot be read or its
    currency has no quote."""
    try:
        figure = exact_figures.stored(minor, amount, code)
    except ValueError:
        return None
    ratio = None if figure is None else fx.base_ratio(code, *conversion)
    return None if figure is None or ratio is None else Fraction(figure.amount) * ratio
