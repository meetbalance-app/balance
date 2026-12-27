"""#1868 — net worth on a past day leaves an infinite rate publication out, as `fx.quotes_on` does.

WHAT WAS WRONG. `load_rate_history` reads the rate history once for the net-worth history and kept
every publication above zero, so an infinite one, which the refresh before #1848 could store from a
quote whose inverse overflows, was the rate of its day and of the days after it. And where a
publication was none, the two readers fell back differently: `fx.rates_on` (as #1867 left it) lets
the current rate stand, while the history read once took the publication before it, so the two
chose the same rate only where every row was valid.

WHAT HOLDS NOW. A publication that is the quote of no finite rate above zero is none in the history
as well: on its days the current quote stands, and a currency without a current quote either is
withheld, so the day's figure is withheld with it. The history converts at quotes since #1849
(`quotes_as_of`, held to `fx.quotes_on` by the last test).
"""

from __future__ import annotations

import math
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import to_minor
from app.models.exchange_rate import ExchangeRate, ExchangeRateHistory
from app.services import fx
from app.services.net_worth_entries import LEG_ASSET
from app.services.net_worth_history import (
    History,
    Holding,
    load_quote_history,
    quotes_as_of,
    resolve,
)

pytestmark = pytest.mark.asyncio

EARLIER, DAY, LATER = date(2026, 5, 18), date(2026, 5, 20), date(2026, 5, 22)


def _held(currency: str, minor: int) -> Holding:
    """A holding valued in `currency` since before the publications."""
    return Holding(leg=LEG_ASSET, currency=currency, created=EARLIER, observed=((EARLIER, minor),))


async def _history(db: AsyncSession, *holdings: Holding) -> History:
    return History(
        snapshots=(),
        holdings=holdings,
        base="EUR",
        quotes=await fx.load_quotes(db),
        quote_history=await load_quote_history(db),
    )


async def test_a_days_infinite_publication_withholds_a_currency_without_a_quote(
    db_session: AsyncSession,
) -> None:
    """THE ACCEPTANCE LINE: the forint has an infinite publication on the day and an infinite rate
    stored now (both from the old refresh), so the day's net worth withholds it, as `fx.quotes_on`
    does."""
    db_session.add_all([
        ExchangeRate(currency="HUF", rate=math.inf, source="ecb"),
        ExchangeRateHistory(currency="HUF", day=DAY, rate=math.inf, source="ecb"),
    ])
    await db_session.commit()
    history = await _history(db_session, _held("EUR", 100_000), _held("HUF", 10_000_000))

    assert "HUF" not in history.quotes_on(DAY)
    assert history.quotes_on(DAY) == await fx.quotes_on(db_session, DAY)
    assert resolve(history, DAY).figure is None


async def test_a_days_infinite_publication_leaves_the_current_quote_standing(
    db_session: AsyncSession,
) -> None:
    """The dollar's publication of the day is infinite: that day, and the days after it, the quote
    held now stands, as in `fx.quotes_on`; the day before keeps its own publication."""
    db_session.add_all([
        ExchangeRate(currency="USD", rate=1.0 / 1.2, quote="1.2", source="ecb"),
        ExchangeRateHistory(currency="USD", day=EARLIER, rate=0.8, quote="1.25", source="ecb"),
        ExchangeRateHistory(currency="USD", day=DAY, rate=math.inf, quote="1e-310", source="ecb"),
    ])
    await db_session.commit()
    history = await _history(db_session, _held("USD", 100_000))

    figure = resolve(history, EARLIER).figure
    assert figure is not None and to_minor(figure) == 80_000
    for day in (DAY, LATER):
        figure = resolve(history, day).figure
        # 1,000 dollars at 1.2 a euro: 833.333... rounded once.
        assert figure is not None and to_minor(figure) == 83_333, day
        assert history.quotes_on(day) == await fx.quotes_on(db_session, day), day
        assert history.quotes_on(day)["USD"] == Decimal("1.2"), day


async def test_the_history_read_once_and_quotes_on_choose_the_same_quote_on_every_day(
    db_session: AsyncSession,
) -> None:
    """THE PARITY LINE: one rule in two readers, over publications that are none as well — an
    infinite one, a zero and a negative one, each after a valid one — on every day, before,
    between and after them."""
    first, second, third = date(2026, 3, 2), date(2026, 3, 9), date(2026, 3, 16)
    db_session.add_all([
        ExchangeRate(currency="USD", rate=0.80, source="ecb"),
        ExchangeRate(currency="GBP", rate=1.15, source="ecb"),
        ExchangeRate(currency="CHF", rate=1.05, source="ecb"),
        ExchangeRate(currency="HUF", rate=math.inf, source="ecb"),
        ExchangeRateHistory(currency="USD", day=first, rate=0.90, source="ecb"),
        ExchangeRateHistory(currency="USD", day=second, rate=math.inf, source="ecb"),
        ExchangeRateHistory(currency="USD", day=third, rate=0.85, source="ecb"),
        ExchangeRateHistory(currency="GBP", day=first, rate=1.16, source="ecb"),
        ExchangeRateHistory(currency="GBP", day=second, rate=0.0, source="ecb"),
        ExchangeRateHistory(currency="CHF", day=first, rate=1.02, source="ecb"),
        ExchangeRateHistory(currency="CHF", day=second, rate=-1.0, source="ecb"),
        ExchangeRateHistory(currency="HUF", day=first, rate=math.inf, source="ecb"),
    ])
    await db_session.commit()
    current, history = await fx.load_quotes(db_session), await load_quote_history(db_session)

    for day in (date(2026, 1, 1), first, date(2026, 3, 5), second, date(2026, 3, 12), third, date(2026, 9, 1)):
        assert quotes_as_of(current, history, day) == await fx.quotes_on(db_session, day), day
