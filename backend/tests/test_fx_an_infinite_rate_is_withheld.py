"""#1867 — a stored rate that is no finite number is left out: the currency is withheld.

WHAT WAS WRONG. `load_rates` and `rates_on` took a stored rate as long as it was above zero, and an
infinite one is. The refresh before #1848 could store one: a quote so small in the ECB's text that
its inverse overflows a float. The refresh refuses such a figure now (`_published_quote`), but a row
it stored before can still be there. The exact side shared it in one shape: a row that also kept
the text it was made from read that text back as a quote (`_exact_quote`), since `1 / quote` is
the same infinity.

WHAT HOLDS NOW. A rate that is no finite number counts as no rate, as one of zero or below always
did: the current rate leaves the currency out, so a conversion of it is withheld (NaN on the float
side, absent on the exact side); a day's publication that is none leaves the current rate standing,
as a currency without a publication that day does.
"""

from __future__ import annotations

import math
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.exchange_rate import ExchangeRate, ExchangeRateHistory
from app.services import fx

DAY = date(2026, 5, 20)

pytestmark = pytest.mark.asyncio


async def _rows(db: AsyncSession) -> None:
    db.add_all([
        ExchangeRate(currency="USD", rate=1.0 / 1.2, quote="1.2", source="ecb"),
        # Stored by the old refresh from a quote whose inverse overflows: without its text, and with.
        ExchangeRate(currency="HUF", rate=math.inf, source="ecb"),
        ExchangeRate(currency="ISK", rate=math.inf, quote="1e-310", source="ecb"),
        ExchangeRateHistory(currency="HUF", day=DAY, rate=math.inf, source="ecb"),
        ExchangeRateHistory(currency="USD", day=DAY, rate=math.inf, quote="1e-310", source="ecb"),
    ])
    await db.commit()


async def test_the_current_rates_leave_an_infinite_rate_out(db_session: AsyncSession) -> None:
    """THE ACCEPTANCE LINE, for `load_rates`: the currency is withheld."""
    await _rows(db_session)

    rates = await fx.load_rates(db_session)

    assert set(rates) == {"EUR", "USD"}
    assert rates["USD"] == pytest.approx(1.0 / 1.2)
    assert math.isnan(fx.to_eur(100.0, "HUF", rates))


async def test_a_days_rates_leave_an_infinite_rate_out(db_session: AsyncSession) -> None:
    """THE ACCEPTANCE LINE, for `rates_on`: HUF has no finite rate at all and is withheld; USD's
    infinite publication of the day is none, so its current rate stands."""
    await _rows(db_session)

    rates = await fx.rates_on(db_session, DAY)

    assert set(rates) == {"EUR", "USD"}
    assert rates["USD"] == pytest.approx(1.0 / 1.2)
    assert math.isnan(fx.to_eur(100.0, "HUF", rates))


async def test_the_exact_quotes_leave_an_infinite_rate_out(db_session: AsyncSession) -> None:
    """The exact side: a row that kept the text of its overflowing quote gives no quote either."""
    await _rows(db_session)

    assert await fx.load_quotes(db_session) == {"EUR": Decimal(1), "USD": Decimal("1.2")}
    assert await fx.quotes_on(db_session, DAY) == {"EUR": Decimal(1), "USD": Decimal("1.2")}
