"""Net worth on a past day converts at the quotes of that day (#1688, after #1642).

THE DEFECT. A balance in another currency was converted at the latest rate on every day of its
history, so a chart of net worth moved each time a rate arrived, back to the first day it drew, and a
day's figure depended on when it was read. The rule of `fx.quotes_on` (#1642) — per currency the last
publication on or before the day, the current quote for a currency the history does not reach — now
values every day that is computed: a day before the first stored snapshot, and the late entry added
to a stored one. A stored snapshot is a total of the base and is never converted again.

Exact (#1849): each currency's total converted once at the day's quote, so figures compare with `==`.
The last test holds the history read once (`quotes_as_of`) to `fx.quotes_on`.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import to_minor
from app.models.exchange_rate import ExchangeRate, ExchangeRateHistory
from app.services import fx
from app.services.net_worth_entries import LEG_ASSET
from app.services.net_worth_history import (
    History,
    Holding,
    load_history,
    load_quote_history,
    quotes_as_of,
    resolve,
)

FIRST, SECOND = date(2026, 3, 2), date(2026, 3, 9)
#: US dollars per euro on the two days, the second the one held now: 0.80 and 0.625 euros a dollar.
ON_FIRST, ON_SECOND = Decimal("1.25"), Decimal("1.6")
#: EUR per US dollar, as the rows store them (the inverses of the quotes above).
RATE_FIRST, RATE_SECOND = 0.80, 0.625


def _house(created: date = FIRST) -> Holding:
    """A holding valued at 1,000 dollars from the first day on."""
    return Holding(leg=LEG_ASSET, currency="USD", created=created, observed=((FIRST, 100_000),))


def _history(*snapshots: tuple[date, int], holdings: tuple[Holding, ...] = ()) -> History:
    return History(
        snapshots=tuple(snapshots),
        holdings=holdings or (_house(),),
        base="EUR",
        quotes={"EUR": Decimal(1), "USD": ON_SECOND},
        quote_history={"USD": ((FIRST, SECOND), (ON_FIRST, ON_SECOND))},
    )


def _cents(history: History, day: date) -> int | None:
    figure = resolve(history, day).figure
    return None if figure is None else to_minor(figure)


def test_a_computed_day_converts_at_the_quote_of_that_day() -> None:
    """The issue's own sentence: the first day at the first quote, after the second has arrived."""
    assert _cents(_history(), FIRST) == 80_000
    assert _cents(_history(), date(2026, 3, 5)) == 80_000
    assert _cents(_history(), SECOND) == 62_500


def test_a_late_entry_on_a_stored_day_converts_at_that_days_quote() -> None:
    """The house entered after the snapshot of the 5th joins it at the quote of the 5th."""
    history = _history((date(2026, 3, 5), 500_000), holdings=(_house(date(2026, 3, 20)),))
    assert _cents(history, date(2026, 3, 5)) == 580_000


def test_a_day_before_the_history_takes_the_current_quote() -> None:
    """What every day used before: never worse than before, and never withheld where a quote is."""
    history = History(
        snapshots=(),
        holdings=(Holding(leg=LEG_ASSET, currency="USD", created=date(2025, 1, 1),
                          observed=((date(2025, 1, 1), 100_000),)),),
        base="EUR",
        quotes={"EUR": Decimal(1), "USD": ON_SECOND},
        quote_history={"USD": ((FIRST, SECOND), (ON_FIRST, ON_SECOND))},
    )
    assert _cents(history, date(2025, 6, 1)) == 62_500


async def test_the_history_read_once_answers_as_quotes_on_does(db_session: AsyncSession) -> None:
    """One rule in two readers: `quotes_as_of` over the history read once, and `fx.quotes_on`, a
    query per day, give the same quotes on every day, before, between and after the publications."""
    db_session.add_all([
        ExchangeRate(currency="USD", rate=RATE_SECOND),
        ExchangeRate(currency="GBP", rate=1.15),
        ExchangeRateHistory(currency="USD", day=FIRST, rate=RATE_FIRST, source="test"),
        ExchangeRateHistory(currency="USD", day=SECOND, rate=RATE_SECOND, source="test"),
        ExchangeRateHistory(currency="GBP", day=SECOND, rate=1.16, source="test"),
    ])
    await db_session.commit()
    current, history = await fx.load_quotes(db_session), await load_quote_history(db_session)
    for day in (date(2026, 1, 1), FIRST, date(2026, 3, 5), SECOND, date(2026, 9, 1)):
        assert quotes_as_of(current, history, day) == await fx.quotes_on(db_session, day), day
    # The history every reader reads holds the same publications as their quotes.
    assert (await load_history(db_session)).quote_history["USD"] == (
        (FIRST, SECOND), (ON_FIRST, ON_SECOND)
    )
