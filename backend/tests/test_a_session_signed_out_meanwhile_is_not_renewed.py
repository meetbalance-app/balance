"""A session that ended while its request ran is not renewed (#2142, item 2).

A passed re-confirmation revokes the session the request ran in and issues a new one
(`auth_service.reissue_session`, #1767). It never asked whether that session was still live. Since
#2102 the backup downloads and the restore renew it once the act is done, after the snapshot, the
encryption or the upload, so "sign out everywhere" on another device in that window was undone for
this one: it came back with a fresh, valid session. The reissue now ends the old session only while
it is live, in one conditional UPDATE, and otherwise issues nothing.

The race itself runs on a database FILE in WAL mode with the production engine's pragmas and a
connection per session: there the request holds the session row it loaded at the start, and the
revocation is another connection's commit, which that loaded row does not show.
"""
from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import pytest_asyncio
import time_machine
from sqlalchemy import event, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core import database
from app.core.config import get_settings
from app.models.auth import AuthSession, AuthUser
from app.services import auth_service
from tests.schema_template import create_schema

pytestmark = pytest.mark.asyncio

NOW = datetime(2026, 10, 6, 9, 0, 0, tzinfo=UTC)


async def _sessions_in(db: AsyncSession) -> tuple[int, int]:
    """(every session row, the rows not revoked)."""
    every = (await db.execute(select(func.count()).select_from(AuthSession))).scalar_one()
    live = (
        await db.execute(
            select(func.count()).select_from(AuthSession).where(AuthSession.revoked_at.is_(None))
        )
    ).scalar_one()
    return every, live


async def _account_with_a_session(db: AsyncSession) -> tuple[AuthUser, AuthSession, str]:
    user = AuthUser(username="beheerder", password_hash="not-a-hash", totp_enabled=True)
    db.add(user)
    await db.flush()
    token, session = await auth_service.create_session(db, user, "192.0.2.10", "test")
    await db.commit()
    return user, session, token


async def test_a_session_signed_out_everywhere_is_refused_and_nothing_is_written(
    db_session: AsyncSession,
) -> None:
    """The issue's proof: a session, every session revoked, then the reissue with its id."""
    with time_machine.travel(NOW, tick=False):
        user, session, _token = await _account_with_a_session(db_session)
        await auth_service.revoke_all_sessions(db_session, user)
        await db_session.commit()

        renewed = await auth_service.reissue_session(db_session, user, session.id, "192.0.2.10", "test")

        assert renewed is None
        assert await _sessions_in(db_session) == (1, 0)


@pytest.mark.parametrize("ended", ["absolute", "idle", "gone"])
async def test_an_expired_or_missing_session_is_refused_too(db_session: AsyncSession, ended: str) -> None:
    settings = get_settings()
    with time_machine.travel(NOW, tick=False) as clock:
        user, session, _token = await _account_with_a_session(db_session)
        session_id = session.id
        if ended == "absolute":
            clock.shift(timedelta(minutes=settings.SESSION_ABSOLUTE_TIMEOUT_MINUTES, seconds=1))
        elif ended == "idle":
            clock.shift(timedelta(minutes=settings.SESSION_IDLE_TIMEOUT_MINUTES, seconds=1))
        else:
            await db_session.delete(session)
            await db_session.commit()
        before = await _sessions_in(db_session)

        renewed = await auth_service.reissue_session(db_session, user, session_id, None, None)

        assert renewed is None
        assert await _sessions_in(db_session) == before


async def test_a_live_session_is_still_renewed(db_session: AsyncSession) -> None:
    """The reissue #1767 asks for: the old session revoked, a new live one with its CSRF token."""
    with time_machine.travel(NOW, tick=False):
        user, session, _token = await _account_with_a_session(db_session)

        renewed = await auth_service.reissue_session(db_session, user, session.id, "192.0.2.10", "test")
        await db_session.commit()

        assert renewed is not None
        _token, fresh = renewed
        assert fresh.id != session.id
        assert fresh.csrf_token == session.csrf_token
        assert session.revoked_at is not None
        assert await _sessions_in(db_session) == (2, 1)


@pytest_asyncio.fixture
async def on_a_file(tmp_path: Path) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{tmp_path / 'balance.db'}",
        connect_args={"check_same_thread": False, "timeout": 30},
        poolclass=NullPool,
    )
    event.listen(engine.sync_engine, "connect", database._configure_sqlite_pragmas)
    async with engine.begin() as conn:
        await conn.run_sync(create_schema)
    try:
        yield async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    finally:
        await engine.dispose()


async def test_a_sign_out_another_device_committed_during_the_request_is_not_undone(
    on_a_file: async_sessionmaker[AsyncSession],
) -> None:
    """The request loads its session at the start (`require_user`), the other device signs out
    everywhere and commits, then the request renews: refused, though the row it holds says live."""
    with time_machine.travel(NOW, tick=False):
        async with on_a_file() as setup:
            _user, _session, token = await _account_with_a_session(setup)
        async with on_a_file() as request, on_a_file() as other_device:
            # What `require_user` does first: the session from the cookie, read and touched.
            held = await auth_service.get_valid_session(request, token)
            assert held is not None
            user = await auth_service.get_user(request)
            assert user is not None

            everyone = await auth_service.get_user(other_device)
            assert everyone is not None
            await auth_service.revoke_all_sessions(other_device, everyone)
            await other_device.commit()

            renewed = await auth_service.reissue_session(request, user, held.id, "192.0.2.10", "test")
            await request.commit()

            assert renewed is None
        async with on_a_file() as check:
            assert await _sessions_in(check) == (1, 0)
