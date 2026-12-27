"""Phase-3 auditable-numbers D3: a stale FX rate is disclosed on the figures that folded it.

A held currency whose rate has missed ``fx.FX_MAX_MISSED_PUBLICATIONS`` ECB publications (two missed
daily refreshes) is stale. ``fx.stale_currencies`` detects it and the money aggregates (net worth,
income/expenses, buffer, budget available) self-declare ``stale_fx_rate``. Disclosure only — the
number is unchanged; an all-EUR install never trips it, and neither does a weekend, an ECB holiday
or a rate nobody holds (#1626).
"""
from datetime import date, datetime, timedelta

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import local_tz
from app.models.account import Account
from app.models.exchange_rate import ExchangeRate
from app.schemas.figure_trace import FLAG_STALE_FX_RATE, FigureTrace
from app.services import fx, fx_disclosure


def _old(hours: int) -> datetime:
    return datetime.utcnow() - timedelta(hours=hours)


def _held(db_session: AsyncSession, code: str) -> None:
    """A rate counts only when this install holds its currency (#1626), so each case holds its own."""
    db_session.add(
        Account(id=f"acc_held_{code.lower()}", iban=f"NL00HELD{code}0000000001", name=code,
                balance=100.0, currency=code, is_active=True, is_manual=True, is_own_account=True)
    )


def test_mark_stale_fx_appends_flag_idempotently():
    trace = FigureTrace(
        figure_id="x", result=1.0, currency="EUR", computed_at=datetime(2026, 1, 1), spec_version="v1",
        steps=[], flags=[],
    )
    fx_disclosure.mark_stale_fx([trace, None], set())  # no stale currency → no-op
    assert trace.flags == []
    fx_disclosure.mark_stale_fx([trace, None], {"USD"})
    fx_disclosure.mark_stale_fx([trace], {"USD"})  # idempotent, and tolerates None entries
    assert trace.flags == [FLAG_STALE_FX_RATE]


@pytest.mark.asyncio
async def test_stale_currencies_detects_only_old_non_eur_rates(db_session: AsyncSession):
    _held(db_session, "USD")
    _held(db_session, "GBP")
    db_session.add(ExchangeRate(currency="USD", rate=1.1, source="ecb", updated_at=_old(24 * 10)))
    db_session.add(ExchangeRate(currency="GBP", rate=1.2, source="ecb", updated_at=_old(1)))
    await db_session.commit()
    stale = await fx.stale_currencies(db_session)
    assert "USD" in stale  # ten days unchanged → at least two publications missed
    assert "GBP" not in stale  # fresh
    assert "EUR" not in stale  # synthetic, never stored


@pytest.mark.asyncio
async def test_net_worth_discloses_stale_fx_rate(client: AsyncClient, db_session: AsyncSession):
    db_session.add(
        Account(id="acc_stale_usd", iban="US00STALEFX000001", name="USD savings", balance=200.0,
                currency="USD", is_active=True, is_manual=True, is_own_account=True)
    )
    # The inverse of an ECB quote, so net worth converts at it: a rate of 1.1 is the inverse of
    # none, converts nothing, and is named missing rather than stale (#2150).
    db_session.add(
        ExchangeRate(currency="USD", rate=1.0 / 1.1, quote="1.1", source="ecb", updated_at=_old(24 * 10))
    )
    await db_session.commit()

    body = (await client.get("/api/v1/dashboard/summary")).json()
    # net worth folded the USD holding at a stale rate → it self-declares the condition.
    assert FLAG_STALE_FX_RATE in body["net_worth_trace"]["flags"]


@pytest.mark.asyncio
async def test_eur_only_install_never_flags_stale(client: AsyncClient, db_session: AsyncSession):
    db_session.add(
        Account(id="acc_eur_only", iban="NL00EURONLY000001", name="EUR", balance=1000.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True)
    )
    await db_session.commit()
    body = (await client.get("/api/v1/dashboard/summary")).json()
    assert FLAG_STALE_FX_RATE not in body["net_worth_trace"]["flags"]


@pytest.mark.parametrize(
    ("day", "publishes"),
    [
        (date(2026, 9, 25), True),  # a Friday
        (date(2026, 9, 26), False),  # Saturday
        (date(2026, 9, 27), False),  # Sunday
        (date(2026, 1, 1), False),  # New Year's Day
        (date(2026, 4, 3), False),  # Good Friday
        (date(2026, 4, 6), False),  # Easter Monday
        (date(2026, 4, 7), True),
        (date(2026, 5, 1), False),
        (date(2026, 12, 24), True),
        (date(2026, 12, 25), False),
        (date(2029, 12, 26), False),  # 26 December on a Wednesday
        (date(2027, 3, 26), False),  # Good Friday a year on, eight days earlier in the calendar
    ],
)
def test_the_ecb_publishes_on_target_working_days_only(day: date, publishes: bool) -> None:
    assert fx._ecb_publishes_on(day) is publishes


def test_missed_publications_are_counted_up_to_the_ceiling_and_no_further() -> None:
    """Monday 7 to Friday 25 September 2026 holds fifteen working days; the count stops at the
    ceiling, which is all a caller asks (#1745)."""
    ceiling = fx.FX_MAX_MISSED_PUBLICATIONS
    assert fx._publications_missed(date(2026, 9, 7), date(2026, 9, 26)) == ceiling
    # Friday and Monday, with the weekend between them: two, the ceiling itself.
    assert fx._publications_missed(date(2026, 9, 25), date(2026, 9, 29)) == 2
    assert fx._publications_missed(date(2026, 9, 25), date(2026, 9, 28)) == 1


@pytest.mark.asyncio
async def test_a_weekend_is_not_a_missed_refresh(db_session: AsyncSession) -> None:
    """#1626. Friday's rate arrives with Saturday's fetch and nothing can replace it before Tuesday's,
    72 hours later; the old 48-hour ceiling flagged every foreign figure on every Monday. Counted in
    publications, Monday has missed none — and a rate that really stopped moving is still caught."""
    _held(db_session, "USD")
    # Saturday 26 September 2026, 06:05 in Amsterdam (04:05 UTC): the fetch that brought Friday's.
    db_session.add(
        ExchangeRate(currency="USD", rate=0.86, source="ecb", updated_at=datetime(2026, 9, 26, 4, 5))
    )
    await db_session.commit()

    with time_machine.travel(datetime(2026, 9, 28, 10, 0, tzinfo=local_tz()), tick=False):
        assert await fx.stale_currencies(db_session) == set(), "Monday: nothing published since"
    with time_machine.travel(datetime(2026, 9, 29, 5, 0, tzinfo=local_tz()), tick=False):
        assert await fx.stale_currencies(db_session) == set(), "Tuesday before the fetch: one due"
    with time_machine.travel(datetime(2026, 9, 30, 10, 0, tzinfo=local_tz()), tick=False):
        # Wednesday and still Friday's rate: Monday's and Tuesday's publications both went unfetched.
        assert await fx.stale_currencies(db_session) == {"USD"}


@pytest.mark.asyncio
async def test_an_ecb_holiday_is_not_a_missed_refresh(db_session: AsyncSession) -> None:
    """Easter 2027: Good Friday (26 March) and Easter Monday (29 March) are TARGET closing days, so
    the rate Friday's fetch brought is still the newest there is on Tuesday, four days on."""
    _held(db_session, "GBP")
    # Friday 26 March 2027, 06:05 in Amsterdam (05:05 UTC, still winter time): Thursday's rate.
    db_session.add(
        ExchangeRate(currency="GBP", rate=1.15, source="ecb", updated_at=datetime(2027, 3, 26, 5, 5))
    )
    await db_session.commit()

    with time_machine.travel(datetime(2027, 3, 30, 10, 0, tzinfo=local_tz()), tick=False):
        assert await fx.stale_currencies(db_session) == set()
    with time_machine.travel(datetime(2027, 4, 1, 10, 0, tzinfo=local_tz()), tick=False):
        # Thursday, and still the rate from before Easter: Tuesday's and Wednesday's both missed.
        assert await fx.stale_currencies(db_session) == {"GBP"}


@pytest.mark.asyncio
async def test_a_rate_nobody_holds_never_flags_a_figure(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """#1626. A dollar rate left behind by a deleted account and the bitcoin row of a removed wallet:
    both refreshes have parked, both rows age, and neither is folded into anything. Each used to put
    a stale-rate warning on every figure in the app."""
    db_session.add(
        Account(id="acc_eur_left", iban="NL00EURLEFT000001", name="EUR", balance=1000.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True)
    )
    db_session.add(ExchangeRate(currency="USD", rate=0.86, source="ecb", updated_at=_old(24 * 30)))
    db_session.add(
        ExchangeRate(currency="BTC", rate=60000.0, source="coingecko", updated_at=_old(24 * 30))
    )
    await db_session.commit()

    assert await fx.stale_currencies(db_session) == set()
    body = (await client.get("/api/v1/dashboard/summary")).json()
    assert FLAG_STALE_FX_RATE not in body["net_worth_trace"]["flags"]
