"""The sign-in lock ends with its wait, and the count of failures starts again (#1760).

`LOGIN_MAX_FAILED_ATTEMPTS` failures lock the account until `locked_until`. Once that moment has
passed, the next failure counts as the first of a new run: one wrong attempt does not lock the
account again, and the right password gets in after it. The clock is frozen, so the wait is the
configured one and not a sleep.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pyotp
import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.auth import AuthUser
from app.services import auth_service
from tests.test_auth_flow import PASSWORD, USERNAME, _complete_setup

pytestmark = pytest.mark.asyncio

START = datetime(2026, 9, 28, 10, 0, 0, tzinfo=UTC)


def _after_the_wait() -> datetime:
    return START + timedelta(minutes=get_settings().LOGIN_LOCKOUT_MINUTES, seconds=1)


async def test_a_failure_after_the_wait_counts_as_the_first(db_session: AsyncSession) -> None:
    user = AuthUser(username=USERNAME, password_hash="not-a-hash", totp_enabled=True)
    db_session.add(user)
    await db_session.flush()
    with time_machine.travel(START, tick=False):
        for _ in range(get_settings().LOGIN_MAX_FAILED_ATTEMPTS):
            await auth_service.register_failed_attempt(db_session, user)
        assert auth_service.is_locked(user)
    with time_machine.travel(_after_the_wait(), tick=False):
        assert not auth_service.is_locked(user)
        await auth_service.register_failed_attempt(db_session, user)
        assert user.failed_attempts == 1
        assert not auth_service.is_locked(user)


async def test_the_failures_before_the_wait_still_lock(db_session: AsyncSession) -> None:
    """The count only starts again once a lock has passed; below the limit it keeps counting."""
    user = AuthUser(username=USERNAME, password_hash="not-a-hash", totp_enabled=True)
    db_session.add(user)
    await db_session.flush()
    with time_machine.travel(START, tick=False):
        for _ in range(get_settings().LOGIN_MAX_FAILED_ATTEMPTS - 1):
            await auth_service.register_failed_attempt(db_session, user)
        assert not auth_service.is_locked(user)
    with time_machine.travel(_after_the_wait(), tick=False):
        await auth_service.register_failed_attempt(db_session, user)
        assert auth_service.is_locked(user)


async def test_after_the_wait_one_wrong_code_does_not_lock_and_the_right_one_gets_in(
    client: AsyncClient,
) -> None:
    """Wrong codes after the right password set the lock; wrong passwords never do (SEC-AUTH-1)."""
    right = {"username": USERNAME, "password": PASSWORD}

    async def wrong_code(headers: dict[str, str] | None = None) -> int:
        resp = await client.post("/api/v1/auth/login", json=right, headers=headers)
        assert resp.status_code == 200, resp.text
        resp = await client.post(
            "/api/v1/auth/login/totp",
            json={"challenge": resp.json()["challenge"], "code": "000000"},
            headers=headers,
        )
        return resp.status_code

    with time_machine.travel(START, tick=False):
        secret, _ = await _complete_setup(client)
        client.cookies.clear()
        # Each from an address of its own, as the per-address rate counts both steps.
        for n in range(get_settings().LOGIN_MAX_FAILED_ATTEMPTS):
            assert await wrong_code({"X-Forwarded-For": f"203.0.113.{n + 1}"}) == 401
        assert (await client.post("/api/v1/auth/login", json=right)).status_code == 423
    with time_machine.travel(_after_the_wait(), tick=False):
        assert await wrong_code() == 401
        resp = await client.post("/api/v1/auth/login", json=right)
        assert resp.status_code == 200, resp.text
        resp = await client.post(
            "/api/v1/auth/login/totp",
            json={"challenge": resp.json()["challenge"], "code": pyotp.TOTP(secret).now()},
        )
        assert resp.status_code == 200, resp.text
