"""#2696: the dashboard's first load reads the rates once per transaction and writes the session
once per step, and every figure and every refusal stays what it was.

The rates: `load_quotes`, `load_coin_prices` and `stale_currencies` share one read of
`exchange_rates` per transaction (`fx._rate_rows`); a flush that writes a rate, a commit and a
rollback each make the next call read again.

The session: a request that would move the idle window's end by less than a step writes nothing;
one past the step, one under a shorter idle timeout, and one with a one-minute timeout are written.
"""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
import time_machine
from sqlalchemy import event, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.auth import AuthSession, AuthUser
from app.models.exchange_rate import ExchangeRate
from app.services import auth_service, fx

NOW = datetime(2026, 11, 11, 9, 0, 0, tzinfo=UTC)


@contextmanager
def _statements(db: AsyncSession, table: str) -> Iterator[list[str]]:
    """The statements this session's engine sends that name `table`, while the block runs."""
    seen: list[str] = []
    engine = db.get_bind()

    def note(_conn, _cursor, statement, _params, _context, _many) -> None:  # noqa: ANN001 — a SQLAlchemy cursor-event hook; its arguments are the engine's, untyped there
        if table in statement:
            seen.append(" ".join(statement.split()))

    event.listen(engine, "before_cursor_execute", note)
    try:
        yield seen
    finally:
        event.remove(engine, "before_cursor_execute", note)


async def _rates(db: AsyncSession) -> None:
    db.add_all([
        ExchangeRate(currency="USD", rate=1.0 / 1.08, quote="1.08", source="ecb"),
        ExchangeRate(currency="GBP", rate=1.0 / 0.85, quote="0.85", source="ecb"),
        ExchangeRate(currency="BTC", rate=60000.0, source="coingecko"),
    ])
    await db.commit()


# ── The rates ────────────────────────────────────────────────────────────────


async def test_one_transaction_reads_the_rates_once(db_session: AsyncSession) -> None:
    await _rates(db_session)
    with _statements(db_session, "exchange_rates") as seen:
        quotes = await fx.load_quotes(db_session)
        again = await fx.load_quotes(db_session)
        coins = await fx.load_coin_prices(db_session)
        await fx.stale_currencies(db_session)

    assert len(seen) == 1, seen
    assert quotes == again == {"EUR": Decimal(1), "USD": Decimal("1.08"), "GBP": Decimal("0.85")}
    assert coins == {"BTC": Decimal(60000)}


async def test_a_flush_that_writes_a_rate_reads_again(db_session: AsyncSession) -> None:
    await _rates(db_session)
    assert (await fx.load_quotes(db_session))["USD"] == Decimal("1.08")

    usd = await db_session.get(ExchangeRate, "USD")
    assert usd is not None
    usd.rate, usd.quote = 1.0 / 1.25, "1.25"
    await db_session.flush()

    assert (await fx.load_quotes(db_session))["USD"] == Decimal("1.25")


async def test_a_flush_that_adds_or_deletes_a_rate_reads_again(db_session: AsyncSession) -> None:
    await _rates(db_session)
    assert "CHF" not in await fx.load_quotes(db_session)

    db_session.add(ExchangeRate(currency="CHF", rate=1.0 / 0.94, quote="0.94", source="ecb"))
    await db_session.flush()
    assert (await fx.load_quotes(db_session))["CHF"] == Decimal("0.94")

    gbp = await db_session.get(ExchangeRate, "GBP")
    await db_session.delete(gbp)
    await db_session.flush()
    assert "GBP" not in await fx.load_quotes(db_session)


async def test_a_flush_of_something_else_keeps_the_rows(db_session: AsyncSession) -> None:
    await _rates(db_session)
    await fx.load_quotes(db_session)
    db_session.add(AuthUser(username="owner", password_hash="not-a-hash", totp_enabled=False))
    with _statements(db_session, "exchange_rates") as seen:
        await db_session.flush()
        await fx.load_quotes(db_session)
    assert seen == []


@pytest.mark.parametrize("end", ["commit", "rollback"])
async def test_the_next_transaction_reads_again(db_session: AsyncSession, end: str) -> None:
    """A write no flush of the session saw (a plain UPDATE, as another connection's commit would
    be) is read once the transaction the rows were kept in has ended."""
    await _rates(db_session)
    assert (await fx.load_quotes(db_session))["USD"] == Decimal("1.08")
    await (db_session.commit() if end == "commit" else db_session.rollback())

    await db_session.execute(text("UPDATE exchange_rates SET rate = 1.0 / 1.3, quote = '1.3' WHERE currency = 'USD'"))

    assert (await fx.load_quotes(db_session))["USD"] == Decimal("1.3")


async def test_a_kept_row_cannot_be_changed_by_a_caller(db_session: AsyncSession) -> None:
    await _rates(db_session)
    quotes = await fx.load_quotes(db_session)
    quotes["USD"] = Decimal(99)
    coins = await fx.load_coin_prices(db_session)
    coins["BTC"] = Decimal(1)

    assert (await fx.load_quotes(db_session))["USD"] == Decimal("1.08")
    assert (await fx.load_coin_prices(db_session))["BTC"] == Decimal(60000)
    assert all(isinstance(row, tuple) for row in db_session.info[fx._RATE_ROWS_KEY])


async def test_a_stale_rate_is_still_told(db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    """`stale_currencies` reads `updated_at` from the kept rows as it read it from the table."""
    await _rates(db_session)
    await db_session.execute(text("UPDATE exchange_rates SET updated_at = '2026-10-01 05:00:00' WHERE currency = 'USD'"))
    await db_session.commit()

    async def held(_db: AsyncSession) -> set[str]:
        return {"USD", "GBP"}

    monkeypatch.setattr("app.services.fx_health.foreign_currencies_held", held)
    with time_machine.travel(NOW, tick=False):
        await fx.load_quotes(db_session)  # keeps the rows first
        assert await fx.stale_currencies(db_session) == {"USD"}


# ── The session ──────────────────────────────────────────────────────────────


async def _signed_in(db: AsyncSession) -> tuple[str, int]:
    user = AuthUser(username="owner", password_hash="not-a-hash", totp_enabled=True)
    db.add(user)
    await db.flush()
    token, session = await auth_service.create_session(db, user, "192.0.2.10", "test")
    await db.commit()
    return token, session.id


async def _stored(db: AsyncSession, session_id: int) -> tuple[datetime, datetime]:
    row = (
        await db.execute(
            select(AuthSession.idle_expires_at, AuthSession.last_seen_at)
            .where(AuthSession.id == session_id)
            .execution_options(populate_existing=True)
        )
    ).one()
    return row.idle_expires_at, row.last_seen_at


def _naive(moment: datetime) -> datetime:
    return moment.replace(tzinfo=None)


async def test_a_request_within_the_step_writes_nothing(db_session: AsyncSession) -> None:
    idle = timedelta(minutes=get_settings().SESSION_IDLE_TIMEOUT_MINUTES)
    with time_machine.travel(NOW, tick=False) as clock:
        token, session_id = await _signed_in(db_session)
        clock.shift(timedelta(seconds=59))
        with _statements(db_session, "UPDATE auth_sessions") as writes:
            valid = await auth_service.get_valid_session(db_session, token)

        assert valid is not None and valid.id == session_id
        assert writes == []
        assert await _stored(db_session, session_id) == (_naive(NOW) + idle, _naive(NOW))


async def test_a_request_past_the_step_slides_the_window(db_session: AsyncSession) -> None:
    idle = timedelta(minutes=get_settings().SESSION_IDLE_TIMEOUT_MINUTES)
    with time_machine.travel(NOW, tick=False) as clock:
        token, session_id = await _signed_in(db_session)
        clock.shift(timedelta(seconds=60))
        assert await auth_service.get_valid_session(db_session, token) is not None

        later = _naive(NOW) + timedelta(seconds=60)
        assert await _stored(db_session, session_id) == (later + idle, later)


async def test_the_skipped_touch_still_ends_the_read(db_session: AsyncSession) -> None:
    """As the touch's commit did: the endpoint starts a transaction of its own."""
    with time_machine.travel(NOW, tick=False) as clock:
        token, _session_id = await _signed_in(db_session)
        clock.shift(timedelta(seconds=5))
        assert await auth_service.get_valid_session(db_session, token) is not None
        assert not db_session.in_transaction()


async def test_a_shorter_idle_timeout_is_written_at_once(db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    """A window written under a longer timeout is cut to the shorter one on the next request."""
    with time_machine.travel(NOW, tick=False) as clock:
        token, session_id = await _signed_in(db_session)
        monkeypatch.setattr(get_settings(), "SESSION_IDLE_TIMEOUT_MINUTES", 60)
        clock.shift(timedelta(seconds=1))
        assert await auth_service.get_valid_session(db_session, token) is not None

        later = _naive(NOW) + timedelta(seconds=1)
        assert await _stored(db_session, session_id) == (later + timedelta(minutes=60), later)


async def test_a_window_a_minute_too_long_is_cut_at_once(db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    """A timeout lowered by one minute leaves a window that ends less than a step after now + idle:
    it is written on the next request, never kept, so a skip never leaves a window ending late."""
    idle = get_settings().SESSION_IDLE_TIMEOUT_MINUTES
    with time_machine.travel(NOW, tick=False) as clock:
        token, session_id = await _signed_in(db_session)
        monkeypatch.setattr(get_settings(), "SESSION_IDLE_TIMEOUT_MINUTES", idle - 1)
        clock.shift(timedelta(seconds=1))
        assert await auth_service.get_valid_session(db_session, token) is not None

        later = _naive(NOW) + timedelta(seconds=1)
        assert await _stored(db_session, session_id) == (later + timedelta(minutes=idle - 1), later)


async def test_a_one_minute_timeout_slides_every_six_seconds(db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    """The step is a tenth of the idle timeout where that is shorter, so a one-minute window that is
    used every few seconds never lapses."""
    monkeypatch.setattr(get_settings(), "SESSION_IDLE_TIMEOUT_MINUTES", 1)
    with time_machine.travel(NOW, tick=False) as clock:
        token, session_id = await _signed_in(db_session)
        clock.shift(timedelta(seconds=5))
        assert await auth_service.get_valid_session(db_session, token) is not None
        assert await _stored(db_session, session_id) == (_naive(NOW) + timedelta(minutes=1), _naive(NOW))

        for _ in range(20):  # two minutes of a request every six seconds
            clock.shift(timedelta(seconds=6))
            assert await auth_service.get_valid_session(db_session, token) is not None
        moment = _naive(NOW) + timedelta(seconds=125)
        assert await _stored(db_session, session_id) == (moment + timedelta(minutes=1), moment)


async def test_the_window_never_ends_later_than_a_write_on_every_request(db_session: AsyncSession) -> None:
    """Requests at random-looking moments: the stored end is never past now + idle, and never more
    than a step before it."""
    idle = timedelta(minutes=get_settings().SESSION_IDLE_TIMEOUT_MINUTES)
    with time_machine.travel(NOW, tick=False) as clock:
        token, session_id = await _signed_in(db_session)
        for seconds in (1, 7, 30, 59, 61, 3, 120, 45, 15, 600):
            clock.shift(timedelta(seconds=seconds))
            assert await auth_service.get_valid_session(db_session, token) is not None
            end, _seen = await _stored(db_session, session_id)
            now = _naive(datetime.now(tz=UTC))
            assert now + idle - auth_service.SESSION_TOUCH_STEP < end <= now + idle


async def test_an_ended_session_is_still_refused_within_the_step(db_session: AsyncSession) -> None:
    """Skipping the write skips no check: a session signed out a second ago is refused."""
    with time_machine.travel(NOW, tick=False) as clock:
        token, session_id = await _signed_in(db_session)
        session = await db_session.get(AuthSession, session_id)
        assert session is not None
        await auth_service.revoke_session(db_session, session)
        await db_session.commit()
        clock.shift(timedelta(seconds=1))
        assert await auth_service.get_valid_session(db_session, token) is None
