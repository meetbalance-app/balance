"""Every wrong password counts toward the account lock, also when several arrive at once (#2142, item 1).

`register_failed_attempt` raised the count on the row the request had loaded and wrote the result
back as a number. Requests that loaded the row before any of them wrote all wrote the same number,
so `LOGIN_MAX_FAILED_ATTEMPTS` wrong passwords at once left a count of one and no lock; and a wrong
password that loaded the row before the owner's sign-in cleared it wrote the old count back after
it, one short of the lock or past it. The database now raises the count, and sets the lock, in one
UPDATE that reads the row as it stands.

These run on a database FILE in WAL mode with the production engine's pragmas and a connection per
session, because that is where two requests are two connections and a write waits for the other's
commit. Each request loads the account and then waits until every other one has loaded it too;
only then does any of them count its failure.
"""
from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
import pytest_asyncio
import time_machine
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core import database
from app.core.config import get_settings
from app.models.auth import AuthUser
from app.services import auth_service
from tests.schema_template import create_schema

pytestmark = pytest.mark.asyncio

NOW = datetime(2026, 10, 6, 9, 0, 0, tzinfo=UTC)


@pytest_asyncio.fixture
async def sessions(tmp_path: Path) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """Sessions on a database file, each on a connection of its own, as `core/database` opens them."""
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{tmp_path / 'balance.db'}",
        connect_args={"check_same_thread": False, "timeout": 30},
        poolclass=NullPool,
    )
    event.listen(engine.sync_engine, "connect", database._configure_sqlite_pragmas)
    async with engine.begin() as conn:
        await conn.run_sync(create_schema)
    factory = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    async with factory() as db:
        db.add(AuthUser(username="beheerder", password_hash="not-a-hash", totp_enabled=True))
        await db.commit()
    try:
        yield factory
    finally:
        await engine.dispose()


async def _stored(sessions: async_sessionmaker[AsyncSession]) -> AuthUser:
    async with sessions() as db:
        return (await db.execute(select(AuthUser))).scalar_one()


async def test_wrong_passwords_that_loaded_the_account_together_each_count(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    """The issue's proof: N failures on N sessions at once leave a count of N, and the lock."""
    limit = get_settings().LOGIN_MAX_FAILED_ATTEMPTS
    all_loaded = asyncio.Barrier(limit)
    seen_locked: list[bool] = []

    async def wrong_password() -> None:
        async with sessions() as db:
            user = await auth_service.get_user(db)
            assert user is not None
            await all_loaded.wait()
            await auth_service.register_failed_attempt(db, user)
            await db.commit()
            # What the sign-in reads to log the lock, from the row it holds.
            seen_locked.append(auth_service.is_locked(user))

    with time_machine.travel(NOW, tick=False):
        await asyncio.gather(*(wrong_password() for _ in range(limit)))
        stored = await _stored(sessions)

        assert stored.failed_attempts == limit
        assert auth_service.is_locked(stored)
        # The request whose failure reached the limit knows it locked the account.
        assert seen_locked.count(True) == 1


async def test_a_wrong_password_loaded_before_a_sign_in_does_not_bring_the_count_back(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    """One failure short of the lock, a wrong password loads the account; the owner then signs in,
    which clears the count; the wrong password counts after that. It is the first of a new run."""
    limit = get_settings().LOGIN_MAX_FAILED_ATTEMPTS
    with time_machine.travel(NOW, tick=False):
        async with sessions() as db:
            user = (await db.execute(select(AuthUser))).scalar_one()
            user.failed_attempts = limit - 1
            await db.commit()

        async with sessions() as wrong, sessions() as sign_in:
            late = await auth_service.get_user(wrong)
            owner = await auth_service.get_user(sign_in)
            assert late is not None and owner is not None
            await auth_service.reset_failed_attempts(sign_in, owner)
            await sign_in.commit()
            await auth_service.register_failed_attempt(wrong, late)
            await wrong.commit()

        stored = await _stored(sessions)
        assert stored.failed_attempts == 1
        assert not auth_service.is_locked(stored)


async def test_a_lock_that_has_passed_starts_the_count_again_in_the_database(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    """#1760 on the one UPDATE: once the lock has passed, two failures at once are a run of two,
    not a count on top of the run that locked the account, and not a run of one."""
    limit = get_settings().LOGIN_MAX_FAILED_ATTEMPTS
    with time_machine.travel(NOW, tick=False) as clock:
        async with sessions() as db:
            user = (await db.execute(select(AuthUser))).scalar_one()
            for _ in range(limit):
                await auth_service.register_failed_attempt(db, user)
            await db.commit()
            assert auth_service.is_locked(user)
        clock.shift(get_settings().LOGIN_LOCKOUT_MINUTES * 60 + 1)

        both_loaded = asyncio.Barrier(2)

        async def wrong_password() -> None:
            async with sessions() as db:
                user = await auth_service.get_user(db)
                assert user is not None
                await both_loaded.wait()
                await auth_service.register_failed_attempt(db, user)
                await db.commit()

        await asyncio.gather(wrong_password(), wrong_password())
        stored = await _stored(sessions)

        assert stored.failed_attempts == 2
        assert stored.locked_until is None


@pytest.mark.parametrize("written_meanwhile", ["a count", "the lock"])
async def test_a_sign_in_clears_what_a_wrong_password_wrote_after_it_loaded_the_account(
    sessions: async_sessionmaker[AsyncSession], written_meanwhile: str
) -> None:
    """#2166, item 2: the sign-in loads the account, a wrong password on another connection counts
    (and, one short of the limit, locks) and commits, then the sign-in clears. A reset written
    through the loaded row left out every column whose new value equalled the loaded one, so the
    count it never saw, or the lock, survived the sign-in."""
    limit = get_settings().LOGIN_MAX_FAILED_ATTEMPTS
    with time_machine.travel(NOW, tick=False):
        if written_meanwhile == "the lock":
            async with sessions() as db:
                user = (await db.execute(select(AuthUser))).scalar_one()
                user.failed_attempts = limit - 1
                await db.commit()

        async with sessions() as sign_in, sessions() as wrong:
            owner = await auth_service.get_user(sign_in)
            late = await auth_service.get_user(wrong)
            assert owner is not None and late is not None
            await auth_service.register_failed_attempt(wrong, late)
            await wrong.commit()
            assert auth_service.is_locked(late) == (written_meanwhile == "the lock")
            await auth_service.reset_failed_attempts(sign_in, owner)
            await sign_in.commit()

        stored = await _stored(sessions)
        assert stored.failed_attempts == 0
        assert stored.locked_until is None
        assert stored.last_login_at == NOW.replace(tzinfo=None)
