"""Each condition of `fx.refresh_rates` on its own — issue #1652.

`test_fx.py` holds that a failed refresh raises and keeps the rates on file, and
`test_perf_be_fx.py` that a refresh drops the rate memo. The counted mutation run of 26 September
2026 still left 51 mutants of `refresh_rates` alive: what it asks the ECB and how long it waits,
the words it fails with, which cubes of the feed it reads, which rates it writes and what a written
row says. Each gets the feed that needs it here. The ECB is never reached: `httpx.AsyncClient` is
replaced by a stand-in that serves the feed and records what it was asked, as the other fx tests
replace it.

The error text is not decoration: the refresh endpoint hands it to the screen as the 502's detail.
The log line is the operator's copy, and names which of the three failures it was.

One of the 51 changed nothing the function did, so no test here read it:
  * `contextlib.suppress(ValueError)` without `TypeError`: a cube reached that line only with two
    non-empty strings, and `float` of a string raises nothing but `ValueError`. Gone since #1848: a
    figure is read exactly by `_published_quote`, and a refusal is a `None`.
"""
from __future__ import annotations

import logging
import xml.etree.ElementTree as ET

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.exchange_rate import ExchangeRate
from app.services import fx

pytestmark = pytest.mark.asyncio


class _Response:
    def __init__(self, text: str) -> None:
        self.text = text

    def raise_for_status(self) -> None:
        return None


class _Feed:
    """`httpx.AsyncClient` stand-in: serves one body or raises one error, and records the keyword
    arguments of every client built from it and every address it was asked for."""

    def __init__(self, *, text: str | None = None, exc: Exception | None = None) -> None:
        self._text = text
        self._exc = exc
        self.built_with: list[dict[str, object]] = []
        self.asked: list[object] = []

    def __call__(self, **kwargs: object) -> _Feed:
        self.built_with.append(kwargs)
        return self

    async def __aenter__(self) -> _Feed:
        return self

    async def __aexit__(self, *exc_info: object) -> bool:
        return False

    async def get(self, url: object) -> _Response:
        self.asked.append(url)
        if self._exc is not None:
            raise self._exc
        assert self._text is not None
        return _Response(self._text)


def _ecb_feed(*cubes: str) -> str:
    """The daily feed as the ECB serves it: its two namespaces, a sender, one day of rate cubes."""
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<gesmes:Envelope xmlns:gesmes="http://www.gesmes.org/xml/2002-08-01"'
        ' xmlns="http://www.ecb.int/vocabulary/2002-08-01/eurofxref">'
        "<gesmes:subject>Reference rates</gesmes:subject>"
        "<gesmes:Sender><gesmes:name>European Central Bank</gesmes:name></gesmes:Sender>"
        '<Cube><Cube time="2026-09-25">' + "".join(cubes) + "</Cube></Cube>"
        "</gesmes:Envelope>"
    )


def _cube(currency: str, rate: str) -> str:
    return f'<Cube currency="{currency}" rate="{rate}"/>'


async def _stored(db: AsyncSession) -> dict[str, tuple[float, str | None]]:
    """Every row of the rate table: code -> (euros per unit, source)."""
    rows = await db.execute(select(ExchangeRate.currency, ExchangeRate.rate, ExchangeRate.source))
    return {currency: (rate, source) for currency, rate, source in rows.all()}


def _warnings(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.name == fx.logger.name]


# ── What it asks, and how long it waits ─────────────────────────────────────────


async def test_the_feed_is_asked_of_the_ecb_and_not_waited_on_forever(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The ECB's daily feed, from a client with a timeout: httpx reads `None` as no timeout at all,
    and a server that never answers would then hold the refresh, and the scheduled job, open."""
    feed = _Feed(text=_ecb_feed(_cube("USD", "1.25")))
    monkeypatch.setattr(fx.httpx, "AsyncClient", feed)

    assert await fx.refresh_rates(db_session) == 1

    # The daily feed, then, once while the rate history is thin, the ninety-day feed (#1642): both
    # from the ECB, and each from a client of its own built with the timeout. Only the last build
    # was kept, the ninety-day feed's, so the daily feed's client lost its timeout unseen (#1745).
    assert feed.asked == [fx._ECB_URL, fx._ECB_HIST_90D_URL]
    assert feed.built_with == [{"timeout": fx._HTTP_TIMEOUT}, {"timeout": fx._HTTP_TIMEOUT}]


# ── The three failures: each says which it was, and nothing is written ─────────


async def test_an_unreachable_feed_says_so_to_the_reader_and_to_the_log(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(fx.httpx, "AsyncClient", _Feed(exc=httpx.ConnectError("boom")))

    with (
        caplog.at_level(logging.WARNING, logger=fx.logger.name),
        pytest.raises(fx.FxRefreshError) as raised,
    ):
        await fx.refresh_rates(db_session)

    assert str(raised.value) == "The ECB rate feed could not be reached."
    assert isinstance(raised.value.__cause__, httpx.ConnectError)
    assert _warnings(caplog) == ["ECB FX rate refresh failed (network): boom"]
    assert await _stored(db_session) == {}


async def test_a_body_that_is_no_xml_says_so_to_the_reader_and_to_the_log(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A body whose parser message ("syntax error: line 1, column 0") the log's redaction filter
    leaves as it is. That filter rewrites the record before caplog reads it, and `<not-xml` gives
    "unclosed token: line 1, column 0", which it redacts as if it were a secret."""
    monkeypatch.setattr(fx.httpx, "AsyncClient", _Feed(text="Service Unavailable"))

    with (
        caplog.at_level(logging.WARNING, logger=fx.logger.name),
        pytest.raises(fx.FxRefreshError) as raised,
    ):
        await fx.refresh_rates(db_session)

    cause = raised.value.__cause__
    assert str(raised.value) == "The ECB rate feed could not be read."
    assert isinstance(cause, ET.ParseError)
    assert _warnings(caplog) == [f"ECB FX rate refresh failed (XML parse): {cause}"]
    assert await _stored(db_session) == {}


async def test_a_feed_whose_cubes_left_the_ecb_vocabulary_says_so_and_reads_none_of_them(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A feed that changed its structure is a failure that says so, not a guess. Its one cube
    carries a currency and a rate, but outside the ECB's namespace, so it is not read."""
    moved = (
        "<Envelope><Cube><Cube time='2026-09-25'>"
        "<Cube currency='USD' rate='1.25'/>"
        "</Cube></Cube></Envelope>"
    )
    monkeypatch.setattr(fx.httpx, "AsyncClient", _Feed(text=moved))

    with (
        caplog.at_level(logging.WARNING, logger=fx.logger.name),
        pytest.raises(fx.FxRefreshError) as raised,
    ):
        await fx.refresh_rates(db_session)

    assert str(raised.value) == "The ECB rate feed held no rates."
    assert _warnings(caplog) == [
        "ECB FX rate refresh returned no rates — XML may have changed structure."
    ]
    assert await _stored(db_session) == {}


# ── Which cubes are rates ────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "cube",
    [
        pytest.param('<Cube rate="1.5"/>', id="no-currency"),
        pytest.param('<Cube currency="CHF"/>', id="no-rate"),
        pytest.param('<Cube currency="CHF" rate="n/a"/>', id="rate-not-a-number"),
    ],
)
async def test_a_cube_without_a_currency_or_a_readable_rate_is_passed_over(
    cube: str, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Passed over, not fatal: it stands before a good cube, and the good one is still written."""
    monkeypatch.setattr(fx.httpx, "AsyncClient", _Feed(text=_ecb_feed(cube, _cube("USD", "1.25"))))

    assert await fx.refresh_rates(db_session) == 1
    assert sorted(await _stored(db_session)) == ["USD"]


# ── Which rates are written ──────────────────────────────────────────────────────


async def test_a_rate_of_zero_or_below_is_passed_over_and_the_rates_after_it_written(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The feed says how many units one euro buys. Zero or less is no rate, and one over zero is no
    number: both are passed over, and the rates after them are still written. A rate below one is
    a currency worth more than a euro, not a bad rate. The count is every rate written."""
    feed = _ecb_feed(
        _cube("ISK", "0"), _cube("HUF", "-3"), _cube("GBP", "0.85"), _cube("USD", "1.25")
    )
    monkeypatch.setattr(fx.httpx, "AsyncClient", _Feed(text=feed))

    assert await fx.refresh_rates(db_session) == 2

    stored = await _stored(db_session)
    assert sorted(stored) == ["GBP", "USD"]
    assert stored["GBP"][0] == 1 / 0.85
    assert stored["USD"][0] == 0.8


# ── What a written row says ──────────────────────────────────────────────────────


async def test_a_new_currency_is_added_and_a_known_one_replaced_both_as_the_ecbs(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A currency without a row gets one; a currency whose row was typed in by hand gets the ECB's
    rate in it. Either way the row holds euros per unit, one over what the feed says a euro buys,
    under the upper-case code every reader looks it up by, and names the ECB as its source."""
    db_session.add(ExchangeRate(currency="GBP", rate=1.17, source="manual"))
    await db_session.commit()
    monkeypatch.setattr(
        fx.httpx, "AsyncClient", _Feed(text=_ecb_feed(_cube("usd", "1.25"), _cube("GBP", "0.85")))
    )

    assert await fx.refresh_rates(db_session) == 2

    stored = await _stored(db_session)
    assert sorted(stored) == ["GBP", "USD"]
    assert stored["USD"][0] == 0.8
    assert stored["GBP"][0] == 1 / 0.85
    assert {code: source for code, (_, source) in stored.items()} == {"GBP": "ecb", "USD": "ecb"}
