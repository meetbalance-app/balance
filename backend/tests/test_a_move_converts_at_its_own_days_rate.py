"""#1642 — a transfer in another currency converts at the rate of its own day.

The app kept one rate per currency, the ECB's latest. So 100 dollars paid into a hand-kept euro pot
moved it at that day's rate, and hiding the row a day later gave back at the NEXT day's rate: the
difference stayed in the pot for good. The refresh now keeps every publication
(`exchange_rate_history`), and a move, its take-back and its put-back all convert at the last
publication on or before the row's booking day.

The issue's own case: two rates on two days, a transfer on the first day, and after the second rate
is in, the first day's transfer still counts at the first rate.
"""
from __future__ import annotations

from datetime import date, datetime

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.exchange_rate import ExchangeRate, ExchangeRateHistory
from app.models.transaction import Transaction
from app.services import fx
from app.services.transfer_matcher import match_internal_transfers, reverse_pot_move

pytestmark = pytest.mark.asyncio

IBAN_CHK = "NL00FXDCHK0000016421"
IBAN_POT = "NL00FXDPOT0000016422"
DAY_ONE = date(2026, 5, 20)  # a Wednesday
DAY_TWO = date(2026, 5, 21)
SATURDAY = date(2026, 5, 23)
_CREATED = datetime(2026, 1, 1, 12, 0)


async def _history(db: AsyncSession, *rows: tuple[date, float]) -> None:
    db.add_all(ExchangeRateHistory(currency="USD", day=d, rate=r, source="ecb") for d, r in rows)
    await db.flush()


async def test_the_rate_of_a_day_is_the_last_publication_on_or_before_it(
    db_session: AsyncSession,
) -> None:
    db_session.add(ExchangeRate(currency="USD", rate=0.80, source="ecb"))
    await _history(db_session, (DAY_ONE, 0.90), (DAY_TWO, 0.80))

    assert (await fx.rates_on(db_session, DAY_ONE))["USD"] == 0.90
    assert (await fx.rates_on(db_session, DAY_TWO))["USD"] == 0.80
    # No publication on a Saturday: Thursday's stands.
    assert (await fx.rates_on(db_session, SATURDAY))["USD"] == 0.80
    # Before the history begins there is no "last publication before it": the current rate, as
    # every conversion used before the history existed.
    assert (await fx.rates_on(db_session, date(2026, 5, 1)))["USD"] == 0.80
    assert (await fx.rates_on(db_session, DAY_ONE))["EUR"] == 1.0


async def test_a_first_day_transfer_counts_at_the_first_rate_after_the_second_is_in(
    db_session: AsyncSession,
) -> None:
    """100 dollars on day one at the ECB's 1.25 to the euro moves the euro pot 1000 → 1080. Day two's
    1.6 arrives. Hiding the row gives back 80, the day-one amount: 1000. At the latest quote it gave
    back 62.50 and left the pot at 1017.50."""
    db_session.add_all([
        Account(id="chk1642", iban=IBAN_CHK, name="Dollars", balance=0.0, currency="USD",
                is_active=True, is_manual=False, is_own_account=True, created_at=_CREATED),
        Account(id="pot1642", iban=IBAN_POT, name="Savings", balance=1000.0, currency="EUR",
                is_active=True, is_manual=True, is_own_account=True, created_at=_CREATED),
        ExchangeRate(currency="USD", rate=0.80, quote="1.25", source="ecb"),
        ExchangeRateHistory(currency="USD", day=DAY_ONE, rate=0.80, quote="1.25", source="ecb"),
    ])
    db_session.add(Transaction(
        id="d1642", account_id="chk1642", booking_date=DAY_ONE, value_date=DAY_ONE, amount=-100.0,
        currency="USD", counterparty_iban=IBAN_POT, counterparty_name="Savings",
    ))
    await db_session.commit()

    await match_internal_transfers(db_session, timeframe_days=2, adjust_manual_balances=True)
    await db_session.commit()
    pot = await db_session.get(Account, "pot1642")
    # Exact, not within a tolerance: 100 / 1.25 is 80, converted once onto the euro's grid.
    assert pot is not None and pot.balance == 1080.0

    # The second day's rate comes in, both as the current rate and in the history.
    current = await db_session.get(ExchangeRate, "USD")
    assert current is not None
    current.rate, current.quote = 0.625, "1.6"
    db_session.add(ExchangeRateHistory(currency="USD", day=DAY_TWO, rate=0.625, quote="1.6", source="ecb"))
    await db_session.commit()

    row = await db_session.get(Transaction, "d1642")
    assert row is not None
    assert await reverse_pot_move(db_session, row, sign=-1) is True
    assert pot.balance == 1000.0


# ── The refresh keeps each publication, and fills the weeks before it once ─────────────────────

_NS = 'xmlns:gesmes="http://www.gesmes.org/xml/2002-08-01" xmlns="http://www.ecb.int/vocabulary/2002-08-01/eurofxref"'


def _envelope(*days: tuple[str, float]) -> str:
    cubes = "".join(
        f'<Cube time="{d}"><Cube currency="USD" rate="{per_eur}"/></Cube>' for d, per_eur in days
    )
    return f"<gesmes:Envelope {_NS}><Cube>{cubes}</Cube></gesmes:Envelope>"


class _Feeds:
    """An httpx.AsyncClient stand-in that answers the daily and the ninety-day feed by URL."""

    def __init__(self, daily: str, ninety: str | Exception) -> None:
        self.daily, self.ninety = daily, ninety
        self.asked: list[str] = []

    def __call__(self, *args: object, **kwargs: object) -> _Feeds:
        return self

    async def __aenter__(self) -> _Feeds:
        return self

    async def __aexit__(self, *exc: object) -> bool:
        return False

    async def get(self, url: str) -> _Resp:
        self.asked.append(url)
        if url == fx._ECB_HIST_90D_URL:
            if isinstance(self.ninety, Exception):
                raise self.ninety
            return _Resp(self.ninety)
        return _Resp(self.daily)


class _Resp:
    def __init__(self, text: str) -> None:
        self.text = text

    def raise_for_status(self) -> None:
        return None


async def _history_days(db: AsyncSession) -> dict[date, float]:
    from sqlalchemy import select

    rows = await db.execute(select(ExchangeRateHistory.day, ExchangeRateHistory.rate))
    return {row.day: row.rate for row in rows}


async def test_a_refresh_records_its_day_and_fills_ninety_days_once(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    feeds = _Feeds(
        daily=_envelope(("2026-05-21", 1.25)),
        ninety=_envelope(("2026-05-21", 1.25), ("2026-05-20", 1.10)),
    )
    monkeypatch.setattr(fx.httpx, "AsyncClient", feeds)

    assert await fx.refresh_rates(db_session) == 1
    days = await _history_days(db_session)
    assert days[DAY_TWO] == 1 / 1.25
    assert days[DAY_ONE] == 1 / 1.10
    assert feeds.asked == [fx._ECB_URL, fx._ECB_HIST_90D_URL]


async def test_a_failed_backfill_keeps_the_days_rate_and_the_refresh(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    import httpx

    monkeypatch.setattr(
        fx.httpx, "AsyncClient",
        _Feeds(daily=_envelope(("2026-05-21", 1.25)), ninety=httpx.ConnectError("down")),
    )
    assert await fx.refresh_rates(db_session) == 1
    assert (await _history_days(db_session)) == {DAY_TWO: 1 / 1.25}
    current = await db_session.get(ExchangeRate, "USD")
    assert current is not None and current.rate == 1 / 1.25
