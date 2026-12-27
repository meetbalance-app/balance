"""Two requests cannot spend one authenticator code (#1379).

A code works once: the login and every step-up refuse a code whose 30-second step is not newer
than `auth_users.last_totp_step`. That rule was a read of the row the request had loaded, a
comparison and an assignment, so two requests that had both loaded the row before either wrote it
both passed: one code signed in twice, or opened a step-up twice. The check and the write are one
conditional UPDATE now (`auth_service.spend_totp_step`), and the database decides which request
spent the code.

The tests build that moment rather than hope for it. Each request gets a database session of its
own, and a session that has the account row in hand waits there until the other request has it
too; only then does either check its code. Before the fix both requests answered 200.
"""
from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta
from typing import Any

import pyotp
import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.deps import get_db
from app.api.v1.endpoints import auth as auth_endpoints
from app.main import app
from app.models.auth import AuthUser
from app.services import auth_service
from tests.conftest import TestAsyncSessionLocal, test_engine
from tests.test_auth_flow import PASSWORD, USERNAME, _complete_setup

pytestmark = pytest.mark.asyncio

NOW = datetime(2026, 9, 27, 10, 0, 5, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _reset_login_state() -> None:
    auth_endpoints._login_history.clear()
    auth_endpoints._spent_challenges.clear()
    auth_endpoints._challenge_fail_counts.clear()


def _both_requests_load_the_account_before_either_checks() -> None:
    """From here on each request has a session of its own, held once it has the account row.

    The client fixture hands every request the one test session, and one session holds one copy of
    the row: the first request's assignment was the second one's read, and the race could not
    happen. `db.get(AuthUser, ...)` is where the login and `require_user` take the row, which
    `enforce_auth` has loaded before them; no other call on these routes gets it.
    """
    both_loaded = asyncio.Barrier(2)

    class HeldOnceLoaded(AsyncSession):
        async def get(self, entity: Any, ident: Any, **kwargs: Any) -> Any:
            row = await super().get(entity, ident, **kwargs)
            if entity is AuthUser:
                await asyncio.wait_for(both_loaded.wait(), timeout=10)
            return row

    sessions = async_sessionmaker(
        bind=test_engine, class_=HeldOnceLoaded, expire_on_commit=False, autoflush=False
    )

    async def session_per_request() -> AsyncGenerator[AsyncSession, None]:
        async with sessions() as session:
            yield session

    # Set on the dict itself, not through monkeypatch: the client fixture clears the overrides when
    # the test ends, and a monkeypatch undo runs after that clear and would put the shared test
    # session's override back for every later test in the worker.
    app.dependency_overrides[get_db] = session_per_request


async def test_one_code_sent_twice_at_once_signs_in_once(client: AsyncClient) -> None:
    # Two sign-ins, each with a login challenge of its own (a challenge names its second, and one
    # challenge is taken by the first request that carries it, #1721), so the code alone decides.
    challenges = []
    with time_machine.travel(NOW, tick=False):
        secret, _ = await _complete_setup(client)
        client.cookies.clear()
    for moment in (NOW, NOW + timedelta(seconds=2)):
        with time_machine.travel(moment, tick=False):
            resp = await client.post(
                "/api/v1/auth/login", json={"username": USERNAME, "password": PASSWORD}
            )
            assert resp.status_code == 200, resp.text
            challenges.append(resp.json()["challenge"])
    with time_machine.travel(NOW + timedelta(seconds=2), tick=False):
        code = pyotp.TOTP(secret).now()
        _both_requests_load_the_account_before_either_checks()
        answers = await asyncio.gather(
            *(
                client.post("/api/v1/auth/login/totp", json={"challenge": challenge, "code": code})
                for challenge in challenges
            )
        )
    assert sorted(answer.status_code for answer in answers) == [200, 401]


async def test_one_code_sent_twice_at_once_opens_a_step_up_once(client: AsyncClient) -> None:
    with time_machine.travel(NOW, tick=False):
        secret, _ = await _complete_setup(client)
        csrf = {"X-CSRF-Token": (await client.get("/api/v1/auth/me")).json()["csrf_token"]}
        body = {"current_password": PASSWORD, "totp_code": pyotp.TOTP(secret).now()}
        _both_requests_load_the_account_before_either_checks()
        answers = await asyncio.gather(
            *(
                client.post("/api/v1/auth/recovery-codes/regenerate", headers=csrf, json=body)
                for _ in range(2)
            )
        )
    assert sorted(answer.status_code for answer in answers) == [200, 401]


async def test_a_row_loaded_before_a_newer_step_cannot_move_the_mark_back(
    db_session: AsyncSession,
) -> None:
    """The new authenticator's confirm moves the mark and is never refused, so what guards it is
    this: a request that loaded the row before a newer step was spent writes no older one back.
    The loaded row follows a spend without being marked dirty, so no later flush writes it again."""
    user = AuthUser(username=USERNAME, password_hash="not-a-hash", totp_enabled=True)
    db_session.add(user)
    await db_session.commit()
    async with TestAsyncSessionLocal() as first, TestAsyncSessionLocal() as second:
        mine = await first.get(AuthUser, user.id)
        theirs = await second.get(AuthUser, user.id)
        assert mine is not None and theirs is not None
        assert await auth_service.spend_totp_step(first, mine, 101)
        assert mine.last_totp_step == 101
        assert not first.dirty
        await first.commit()
        assert theirs.last_totp_step is None, "the second request still holds the row it loaded"
        assert not await auth_service.spend_totp_step(second, theirs, 101), "the same step again"
        assert not await auth_service.spend_totp_step(second, theirs, 100), "an older step"
        assert theirs.last_totp_step is None
        assert await auth_service.spend_totp_step(second, theirs, 102)
        await second.commit()
    async with TestAsyncSessionLocal() as fresh:
        stored = await fresh.get(AuthUser, user.id)
        assert stored is not None and stored.last_totp_step == 102
