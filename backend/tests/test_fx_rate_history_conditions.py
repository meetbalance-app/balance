"""The ECB rate history, condition by condition — issue #1745.

`test_a_move_converts_at_its_own_days_rate.py` holds the history's purpose (#1642): a booking
converts at its own day's rate, a refresh records its day and fills ninety days once, a failed fill
keeps the day's rate. The first nightly mutation run after it (28 September 2026) left 29 mutants
of the four functions behind that alive: which cubes of a feed are a publication, what a written
row says, when the ninety-day feed is read, what the log is told, and which publication a day
reads. Each gets the feed or the history that needs it here. The ECB is never reached:
`httpx.AsyncClient` is replaced by a stand-in, as the other fx tests replace it.

Eight of the 29 changed nothing the functions did, so no test here reads them:
  * `rate >= 0` for `rate > 0` in `rates_on`: a rate of 0 was refused by `rate and`. Gone: the
    guard is now `0 < rate < math.inf`, and `test_fx_base_ratio_conditions.py` stores a rate of 0;
  * `contextlib.suppress(ValueError)` without `TypeError` in `_publications`: a cube reached that
    line only with two non-empty strings, and `float` of a string raises nothing but `ValueError`.
    Gone since #1848: a figure is read by `_published_quote`, exactly, and a refusal is a `None`;
  * the upsert's conflict target left out, or `None`: SQLite (3.35 and later) then takes any unique
    constraint, and the history's only one is the (currency, day) key the target names;
  * `"CURRENCY"` or `"DAY"` in the conflict target: SQLite reads a column's name without regard to
    case. `"RATE"`, `"SOURCE"` or `"QUOTE"` as a key of what it sets did the same in SQLite, but
    SQLAlchemy warns of a key that is no column; `test_fx_base_ratio_conditions.py` makes the
    warning an error.
"""
from __future__ import annotations

import logging
import xml.etree.ElementTree as ET
from datetime import date, timedelta
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.exchange_rate import ExchangeRate, ExchangeRateHistory
from app.services import fx

pytestmark = pytest.mark.asyncio

_NS = (
    'xmlns:gesmes="http://www.gesmes.org/xml/2002-08-01" '
    'xmlns="http://www.ecb.int/vocabulary/2002-08-01/eurofxref"'
)
DAY = date(2026, 5, 20)


def _envelope(body: str) -> ET.Element:
    """An ECB envelope around `body`: its sender, then the one outer cube the feed wraps its days in."""
    return ET.fromstring(
        f"<gesmes:Envelope {_NS}><gesmes:subject>Reference rates</gesmes:subject>"
        f"<Cube>{body}</Cube></gesmes:Envelope>"
    )


class _Feed:
    """`httpx.AsyncClient` stand-in: serves one body or raises one error, and records what it was
    asked for."""

    def __init__(self, *, text: str | None = None, exc: Exception | None = None) -> None:
        self._text, self._exc = text, exc
        self.asked: list[object] = []

    def __call__(self, **kwargs: object) -> _Feed:
        return self

    async def __aenter__(self) -> _Feed:
        return self

    async def __aexit__(self, *exc_info: object) -> bool:
        return False

    async def get(self, url: object) -> _Feed:
        self.asked.append(url)
        if self._exc is not None:
            raise self._exc
        return self

    @property
    def text(self) -> str:
        assert self._text is not None
        return self._text

    def raise_for_status(self) -> None:
        return None


def _ninety_days() -> str:
    """The ninety-day feed with two days of one currency."""
    return (
        f"<gesmes:Envelope {_NS}><Cube>"
        '<Cube time="2026-05-20"><Cube currency="USD" rate="1.10"/></Cube>'
        '<Cube time="2026-05-19"><Cube currency="USD" rate="1.25"/></Cube>'
        "</Cube></gesmes:Envelope>"
    )


async def _rows(db: AsyncSession) -> dict[tuple[str, date], tuple[float, str | None, str | None]]:
    rows = await db.execute(
        select(
            ExchangeRateHistory.currency,
            ExchangeRateHistory.day,
            ExchangeRateHistory.rate,
            ExchangeRateHistory.quote,
            ExchangeRateHistory.source,
        )
    )
    return {
        (currency, day): (rate, quote, source) for currency, day, rate, quote, source in rows.all()
    }


async def _held(db: AsyncSession, days: int, currencies: int = 1) -> None:
    """`days` publications of `currencies` currencies, one day apart, the last on `DAY`."""
    codes = [f"C{n:02d}" for n in range(currencies)]
    db.add_all(
        ExchangeRateHistory(currency=code, day=DAY - timedelta(days=n), rate=1.0, source="ecb")
        for n in range(days)
        for code in codes
    )
    await db.flush()


def _messages(caplog: pytest.LogCaptureFixture, level: int) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.name == fx.logger.name and r.levelno == level]


# ── Which cubes are a publication ───────────────────────────────────────────────


async def test_a_publication_is_a_dated_cube_of_the_ecbs_own_vocabulary() -> None:
    """The feed's outer cube carries no day and is passed over; a day that cannot be read skips
    that day, not the ones after it; a cube of another vocabulary, dated or not, is no
    publication; and a code comes back in capitals, as every other read of a rate keys it."""
    root = _envelope(
        '<Cube time="not-a-day"><Cube currency="USD" rate="9.99"/></Cube>'
        '<Cube time="2026-05-20"><Cube currency="usd" rate="1.10"/>'
        '<Cube currency="GBP" rate="0.85"/><Cube currency="JPY" rate="n/a"/>'
        '<Cube currency="CHF"/></Cube>'
        '<other:Cube xmlns:other="urn:not-the-ecb" time="2026-05-19">'
        '<Cube currency="USD" rate="7.00"/></other:Cube>'
    )

    assert fx._publications(root) == {DAY: {"USD": Decimal("1.10"), "GBP": Decimal("0.85")}}


# ── What a written row says ─────────────────────────────────────────────────────


async def test_each_rate_is_written_as_euros_per_unit_from_the_ecb(db_session: AsyncSession) -> None:
    """A rate under one unit per euro is a rate like any other (a pound is 0.85 of them), and
    nothing to write writes nothing. Each row keeps the figure as published beside its float inverse
    (#1848), which is the float it always was: one over the figure, to the bit. A rate of nothing
    no longer reaches this function: `_publications` passes it over (`test_fx_quotes_and_to_base.py`)."""
    written = await fx._record_history(
        db_session, {DAY: {"USD": Decimal("1.25"), "GBP": Decimal("0.850")}}
    )

    assert written == 2
    assert await _rows(db_session) == {
        ("USD", DAY): (1 / 1.25, "1.25", "ecb"),
        ("GBP", DAY): (1 / 0.85, "0.850", "ecb"),
    }
    assert await fx._record_history(db_session, {}) == 0
    assert await fx._record_history(db_session, {DAY: {}}) == 0


async def test_a_day_already_held_is_written_over(db_session: AsyncSession) -> None:
    db_session.add(ExchangeRateHistory(currency="USD", day=DAY, rate=0.5, quote="2", source="manual"))
    await db_session.flush()

    assert await fx._record_history(db_session, {DAY: {"USD": Decimal("1.25")}}) == 1
    assert await _rows(db_session) == {("USD", DAY): (0.8, "1.25", "ecb")}


# ── When the ninety-day feed is read ────────────────────────────────────────────


async def test_thirty_days_held_is_enough(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`_HISTORY_BACKFILL_BELOW_DAYS` is 30: thirty days held, and the feed is not asked."""
    await _held(db_session, days=30)
    feed = _Feed(text=_ninety_days())
    monkeypatch.setattr(fx.httpx, "AsyncClient", feed)

    await fx._backfill_history(db_session)

    assert feed.asked == []


async def test_days_are_counted_not_rows(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Thirty currencies on one day are one day held: thirty rows, and still too few days to
    convert a booking of last month at its own rate."""
    await _held(db_session, days=1, currencies=30)
    feed = _Feed(text=_ninety_days())
    monkeypatch.setattr(fx.httpx, "AsyncClient", feed)

    await fx._backfill_history(db_session)

    assert feed.asked == [fx._ECB_HIST_90D_URL]
    assert (await _rows(db_session))[("USD", DAY)] == (1 / 1.10, "1.10", "ecb")


# ── What the log is told ────────────────────────────────────────────────────────


async def test_a_fill_says_how_many_rates_it_wrote(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(fx.httpx, "AsyncClient", _Feed(text=_ninety_days()))

    with caplog.at_level(logging.INFO, logger=fx.logger.name):
        await fx._backfill_history(db_session)

    assert _messages(caplog, logging.INFO) == ["ECB rate history backfilled: 2 rate(s)"]


async def test_a_failed_fill_says_why_and_that_it_kept_what_is_stored(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(fx.httpx, "AsyncClient", _Feed(exc=httpx.ConnectError("down")))

    with caplog.at_level(logging.INFO, logger=fx.logger.name):
        await fx._backfill_history(db_session)

    assert _messages(caplog, logging.WARNING) == [
        "ECB rate history backfill failed (kept what is stored): down"
    ]
    assert _messages(caplog, logging.INFO) == []
    assert await _rows(db_session) == {}


# ── Which publication a day reads ───────────────────────────────────────────────


async def test_each_currency_reads_its_own_last_publication(db_session: AsyncSession) -> None:
    """The last publication on or before the day is found per currency: the pound's last one
    came a day before the dollar's, and it is still the pound's rate that day."""
    db_session.add_all([
        ExchangeRate(currency="USD", rate=0.9, source="ecb"),
        ExchangeRate(currency="GBP", rate=1.2, source="ecb"),
        ExchangeRateHistory(currency="USD", day=DAY, rate=0.8, source="ecb"),
        ExchangeRateHistory(currency="GBP", day=DAY - timedelta(days=1), rate=1.1, source="ecb"),
    ])
    await db_session.flush()

    rates = await fx.rates_on(db_session, DAY)

    assert rates["USD"] == 0.8
    assert rates["GBP"] == 1.1


async def test_a_publication_below_zero_is_no_rate(db_session: AsyncSession) -> None:
    """A stored rate below zero is not a rate: the day keeps the current one, as it does for a
    currency without a publication."""
    db_session.add_all([
        ExchangeRate(currency="USD", rate=0.9, source="ecb"),
        ExchangeRateHistory(currency="USD", day=DAY, rate=-0.8, source="ecb"),
    ])
    await db_session.flush()

    assert (await fx.rates_on(db_session, DAY))["USD"] == 0.9
