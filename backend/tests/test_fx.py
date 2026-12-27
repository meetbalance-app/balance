"""Unit tests for the FX helpers (`app.services.fx`).

These pin the two documented, money-critical contracts that mutation testing found unasserted:
`to_eur`'s unknown-currency fallback (fold at 1.0, never crash / never rescale) and `load_rates`'
positivity guard (a non-positive stored rate must never become a multiplier).

EXACT COMPARISONS (#1848). The float functions here stay float until #1849, and their answers are
compared with `==`: each operand below makes a product or a quotient that lands on the double it
names (100 x 0.9 is 90.0, 90 / 0.9 is 100.0, 1000 + 100 x 1.17 is 1117.0, measured), and an amount
passed through unchanged is the same double. That holds for these operands, not for every one: the
exact conversion is `to_base` (`test_fx_quotes_and_to_base.py`).
"""
from __future__ import annotations

import json
import logging
import math

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.exchange_rate import ExchangeRate
from app.services import fx


def test_to_eur_uses_the_loaded_rate_when_present() -> None:
    rates = {"EUR": 1.0, "USD": 0.9}
    assert fx.to_eur(100.0, "USD", rates) == 90.0
    assert fx.to_eur(100.0, "EUR", rates) == 100.0


def test_to_eur_without_a_rate_yields_not_a_number() -> None:
    """THIS TEST USED TO ASSERT THE OPPOSITE, and its heading was the argument for it: "a currency
    with no loaded rate folds at 1.0 — the amount passes through unchanged … it must never raise
    (that 500s the dashboard) nor rescale by any other factor (that silently corrupts headline
    totals)". Both halves of that were true and the conclusion was still wrong.

    Folding at 1.0 does not leave the amount unchanged in any sense that matters: £ 2.680 enters a
    total as € 2.680, so the TOTAL is corrupted — quietly, and by exactly the factor the test was
    written to prevent. What it really protected against was raising, and NaN is the answer that
    neither raises nor lies: it propagates through every sum on its own, so the figure that
    contains the amount becomes unanswerable while every figure that does not keeps its value.

    Same shape as the two frontend tests rewritten on 13 August, one of which was headed "never
    drops the amount" and pinned the more dangerous thing instead.
    """
    rates = {"EUR": 1.0, "USD": 0.9}
    assert math.isnan(fx.to_eur(100.0, "XYZ", rates))
    # EUR is 1 BY DEFINITION, not by lookup, so a euro-only install never reaches any of this.
    assert fx.to_eur(100.0, None, rates) == 100.0
    assert fx.to_eur(100.0, "EUR", {}) == 100.0


def test_a_sum_containing_one_unconvertible_amount_is_unanswerable() -> None:
    """The property the whole change rests on: NaN composes, so the refusal lands on the figure
    that holds the amount and on no other."""
    rates = {"EUR": 1.0, "GBP": 1.17}
    touched = sum(fx.to_eur(a, c, rates) for a, c in [(1000.0, "EUR"), (100.0, "CHF")])
    untouched = sum(fx.to_eur(a, c, rates) for a, c in [(1000.0, "EUR"), (100.0, "GBP")])
    assert math.isnan(touched)
    assert untouched == 1117.0


def test_a_withheld_figure_never_reaches_a_response_as_nan() -> None:
    """`finite_or_none` is the boundary, and it is not optional: NaN is not valid JSON, so an
    endpoint that forgot it breaks loudly instead of shipping a broken body."""
    assert fx.finite_or_none(math.nan) is None
    assert fx.finite_or_none(math.inf) is None
    assert fx.finite_or_none(None) is None
    assert fx.finite_or_none(0.0) == 0.0, "zero is a measurement and must survive"
    assert fx.finite_or_none(-1234.56) == -1234.56


async def test_load_rates_excludes_non_positive_rates(db_session: AsyncSession) -> None:
    """A stored rate that is negative or zero must never be admitted: a negative multiplier
    would sign-flip money and a zero would erase it. Only strictly-positive rates load, and
    EUR is always the 1.0 base."""
    db_session.add_all([
        ExchangeRate(currency="USD", rate=-0.5, source="test"),
        ExchangeRate(currency="GBP", rate=0.0, source="test"),
        ExchangeRate(currency="CHF", rate=1.05, source="test"),
    ])
    await db_session.commit()

    rates = await fx.load_rates(db_session)
    assert "USD" not in rates
    assert "GBP" not in rates
    assert rates["CHF"] == 1.05
    assert rates["EUR"] == 1.0


def _reset_fx_warn_throttle() -> None:
    """Clear the per-process missing-rate warning throttle so each test starts clean.
    No-op before the fix (the attribute may not exist yet)."""
    getattr(fx, "_warned_missing_rates", set()).clear()


def test_to_eur_warns_once_on_missing_rate(caplog: pytest.LogCaptureFixture) -> None:
    """The refusal is also OBSERVABLE to the operator: one warning per code per process, before
    any response reaches a reader. The number is no longer "unchanged" — it is absent."""
    _reset_fx_warn_throttle()
    rates = {"EUR": 1.0}
    with caplog.at_level(logging.WARNING, logger="app.services.fx"):
        result = fx.to_eur(1000.0, "USD", rates)
    assert math.isnan(result)
    usd_warnings = [r for r in caplog.records if "USD" in r.getMessage()]
    # The words, not only the count: they name the code and say what happens to its figures.
    assert [r.getMessage() for r in usd_warnings] == [
        "FX rate missing for USD — figures containing it are withheld until the next ECB "
        "refresh; they are not estimated."
    ]


def test_to_eur_a_rate_of_zero_is_no_rate() -> None:
    """A rate of nothing converts nothing: the figure is withheld, not folded in as zero euros."""
    assert math.isnan(fx.to_eur(100.0, "USD", {"EUR": 1.0, "USD": 0.0}))
    assert fx.to_eur(100.0, "USD", {"EUR": 1.0, "USD": 0.5}) == 50.0


def test_to_eur_missing_rate_warning_is_throttled(caplog: pytest.LogCaptureFixture) -> None:
    """Five folds of the same missing code emit at most one warning (no per-row log spam)."""
    _reset_fx_warn_throttle()
    rates = {"EUR": 1.0}
    with caplog.at_level(logging.WARNING, logger="app.services.fx"):
        for _ in range(5):
            fx.to_eur(500.0, "GBP", rates)
    gbp_warnings = [r for r in caplog.records if "GBP" in r.getMessage()]
    assert len(gbp_warnings) == 1


def test_to_eur_present_rate_emits_no_warning(caplog: pytest.LogCaptureFixture) -> None:
    """A present rate (and the EUR base) must not warn — no false positives."""
    _reset_fx_warn_throttle()
    with caplog.at_level(logging.WARNING, logger="app.services.fx"):
        eur = fx.to_eur(1000.0, "EUR", {"EUR": 1.0})
        usd = fx.to_eur(1000.0, "USD", {"EUR": 1.0, "USD": 0.9})
    assert eur == 1000.0
    assert usd == 900.0
    assert [r for r in caplog.records if r.levelno >= logging.WARNING] == []


def test_the_dead_converter_is_gone() -> None:
    """`convert_currency` had zero production call sites — only this file and a property test.
    It carried the same 1:1 fallback, so leaving it would have left a second, unused way to
    estimate. Measured before removing: `grep` over `app/` found it nowhere."""
    assert not hasattr(fx, "convert_currency")


class _StubResponse:
    def __init__(self, text: str) -> None:
        self.text = text

    def raise_for_status(self) -> None:
        return None


class _StubClient:
    """Minimal async-context httpx.AsyncClient stand-in for refresh_rates failure paths."""

    def __init__(self, *, text: str | None = None, exc: Exception | None = None) -> None:
        self._text = text
        self._exc = exc

    def __call__(self, *args: object, **kwargs: object) -> _StubClient:
        return self  # constructor stand-in: fx does `httpx.AsyncClient(timeout=...)`

    async def __aenter__(self) -> _StubClient:
        return self

    async def __aexit__(self, *exc_info: object) -> bool:
        return False

    async def get(self, url: str) -> _StubResponse:
        if self._exc is not None:
            raise self._exc
        assert self._text is not None
        return _StubResponse(self._text)


@pytest.mark.asyncio
async def test_refresh_rates_network_failure_raises_and_keeps_the_rates(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A network error refreshes NOTHING, and SAYS so.

    It used to return 0 — which is also what a feed with nothing new returns, so the endpoint
    answered HTTP 200 either way and the screen could not tell "up to date" from "the ECB could not
    be reached". The owner's report of 18 September: pressing Refresh rates gave no feedback at all.
    The DATA contract is the half that does not change, and it is asserted below: nothing is
    written, so the rates on file are still the last good ones.
    """
    import httpx

    db_session.add(ExchangeRate(currency="USD", rate=0.9, source="ecb"))
    await db_session.flush()

    monkeypatch.setattr(fx.httpx, "AsyncClient", _StubClient(exc=httpx.ConnectError("boom")))
    with pytest.raises(fx.FxRefreshError):
        await fx.refresh_rates(db_session)

    kept = await db_session.get(ExchangeRate, "USD")
    assert kept is not None and kept.rate == 0.9


@pytest.mark.asyncio
async def test_refresh_rates_unparseable_xml_raises(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(fx.httpx, "AsyncClient", _StubClient(text="<not-xml"))
    with pytest.raises(fx.FxRefreshError):
        await fx.refresh_rates(db_session)


@pytest.mark.asyncio
async def test_refresh_rates_no_rates_in_feed_raises(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Structurally valid XML with no currency cubes is a failure too, not a phantom update."""
    monkeypatch.setattr(
        fx.httpx, "AsyncClient", _StubClient(text="<Envelope><Cube><Cube time='2026-07-24'/></Cube></Envelope>")
    )
    with pytest.raises(fx.FxRefreshError):
        await fx.refresh_rates(db_session)


def test_no_response_can_ship_a_bare_nan() -> None:
    """The net under the deliberate refusals — and it is not cosmetic.

    ``NaN`` is not valid JSON: Python's encoder emits the bare token and the browser's parser
    throws on it, so a path that forgot the boundary does not show a wrong number, it takes the
    page down. About fifty `to_eur` call sites still live outside the figures repaired so far;
    each is a refusal still to be written, and until then this keeps a missing rate from breaking
    a page.
    """
    from app.main import FiniteJSONResponse

    body = FiniteJSONResponse(
        content={
            "net_worth": math.nan,
            "rows": [{"eur": math.inf}, {"eur": -math.inf}, {"eur": 12.5}],
            "zero": 0.0,
            "text": "unchanged",
        }
    ).body
    parsed = json.loads(body)  # would raise on a bare NaN token

    assert parsed["net_worth"] is None
    assert [row["eur"] for row in parsed["rows"]] == [None, None, 12.5]
    assert parsed["zero"] == 0.0, "zero is a measurement and must survive the net"
    assert parsed["text"] == "unchanged"


def test_convert_goes_through_eur_one_rate_each_way() -> None:
    """#1574: the transfer pass moves a hand-kept pot in its own currency. The same currency comes
    back untouched, even with no rate at all; a foreign amount goes to EUR and out again at the other
    currency's rate; a missing rate on either side is NaN, never a one-to-one fold."""
    rates = {"EUR": 1.0, "USD": 0.9, "GBP": 1.2}
    assert fx.convert(100.0, "USD", "usd", {}) == 100.0
    assert fx.convert(100.0, "usd", "EUR", rates) == 90.0
    assert fx.convert(90.0, "EUR", "USD", rates) == 100.0
    assert fx.convert(120.0, "GBP", "USD", rates) == 160.0
    assert math.isnan(fx.convert(100.0, "USD", "EUR", {"EUR": 1.0}))
    assert math.isnan(fx.convert(100.0, "EUR", "SEK", rates))
    # A rate of nothing on the way out is no rate either: withheld, not a division by zero.
    assert math.isnan(fx.convert(100.0, "EUR", "USD", {"EUR": 1.0, "USD": 0.0}))


def test_convert_names_the_currency_it_cannot_convert_into(caplog: pytest.LogCaptureFixture) -> None:
    """The operator's line names the missing code on the way out as on the way in (#1745)."""
    _reset_fx_warn_throttle()
    with caplog.at_level(logging.WARNING, logger="app.services.fx"):
        assert math.isnan(fx.convert(100.0, "EUR", "SEK", {"EUR": 1.0}))
    assert [r.getMessage() for r in caplog.records if r.name == "app.services.fx"] == [
        "FX rate missing for SEK — figures containing it are withheld until the next ECB "
        "refresh; they are not estimated."
    ]
