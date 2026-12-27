"""The server holds the app lock (#2270, candidate 20; the maintainer's decision of 16 November 2026).

The lock used to live in the browser alone: under a locked screen the session cookie still answered
every route, so whoever had the device could read and change the ledger from the console. Now the
browser that locks says so (`POST /auth/app-lock`), and until a passkey unlocks it that session gets
423 on every route but the lock screen's own; signing out, the status and the scheduled jobs go on.
"""

from __future__ import annotations

import json
from typing import Any

import pyotp
import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import auth as auth_endpoints
from app.models.app_setting import AppSetting
from app.models.category import Category
from app.models.net_worth_snapshot import NetWorthSnapshot
from app.services import app_lock
from tests.test_auth_flow import PASSWORD, USERNAME, _complete_setup

pytestmark = pytest.mark.asyncio

READS = (
    "/api/v1/accounts",
    "/api/v1/transactions",
    "/api/v1/categories",
    "/api/v1/auth/sessions",
    "/api/v1/auth/webauthn/credentials",
)


async def _signed_in(client: AsyncClient) -> tuple[str, dict[str, str]]:
    secret, _ = await _complete_setup(client)
    csrf = (await client.get("/api/v1/auth/me")).json()["csrf_token"]
    return secret, {"X-CSRF-Token": csrf}


async def _lock(client: AsyncClient, headers: dict[str, str]) -> None:
    answer = await client.post("/api/v1/auth/app-lock", headers=headers)
    assert answer.status_code == 204, answer.text


def _fake_passkey(monkeypatch: pytest.MonkeyPatch) -> None:
    async def begin(db: Any, **_: Any) -> dict[str, Any]:
        return {"challenge_id": "unlock-2270", "options": {"challenge": "c2270"}}

    async def finish(db: Any, **_: Any) -> dict[str, Any]:
        return {"verified": True, "credential_id": "cred-2270"}

    monkeypatch.setattr(auth_endpoints.webauthn_service, "begin_authentication", begin)
    monkeypatch.setattr(auth_endpoints.webauthn_service, "finish_authentication", finish)


async def _unlock(client: AsyncClient, headers: dict[str, str]) -> None:
    auth_endpoints._login_history.clear()
    options = await client.post(
        "/api/v1/auth/webauthn/authenticate/options", json={"credential_id": None}, headers=headers
    )
    assert options.status_code == 200, options.text
    verified = await client.post(
        "/api/v1/auth/webauthn/authenticate/verify",
        json={"challenge_id": "unlock-2270", "credential": {"id": "cred-2270"}},
        headers=headers,
    )
    assert verified.status_code == 200, verified.text


async def _categories(db: AsyncSession) -> int:
    return (await db.execute(select(func.count()).select_from(Category))).scalar_one()


async def test_a_locked_session_reads_nothing_and_writes_nothing(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    _, headers = await _signed_in(client)
    for path in READS:
        assert (await client.get(path)).status_code == 200, path
    before = await _categories(db_session)

    await _lock(client, headers)

    for path in READS:
        refused = await client.get(path)
        assert refused.status_code == 423, path
        assert refused.headers["x-app-locked"] == "1"
        assert refused.json()["detail"]["code"] == "auth.app_locked"
    writes = (
        client.post(
            "/api/v1/categories", json={"id": "cat_2270", "name": "Locked out"}, headers=headers
        ),
        client.post("/api/v1/auth/logout-others", headers=headers),
        client.patch("/api/v1/categories/cat_2270", json={"name": "Still out"}, headers=headers),
        client.delete("/api/v1/auth/webauthn/credentials", headers=headers),
    )
    for write in writes:
        assert (await write).status_code == 423
    assert await _categories(db_session) == before
    assert await db_session.get(Category, "cat_2270") is None


async def test_the_lock_screen_keeps_what_it_needs(client: AsyncClient) -> None:
    _, headers = await _signed_in(client)
    await _lock(client, headers)

    status = await client.get("/api/v1/auth/status")
    assert status.status_code == 200 and status.json()["authenticated"] is True
    me = await client.get("/api/v1/auth/me")
    assert me.status_code == 200 and me.json()["username"] == USERNAME
    # Locking again is no refusal.
    await _lock(client, headers)


async def test_a_passkey_unlocks_and_the_routes_answer_again(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, headers = await _signed_in(client)
    _fake_passkey(monkeypatch)
    await _lock(client, headers)
    assert (await client.get("/api/v1/accounts")).status_code == 423

    await _unlock(client, headers)

    for path in READS:
        assert (await client.get(path)).status_code == 200, path
    created = await client.post(
        "/api/v1/categories", json={"id": "cat_2270", "name": "Unlocked"}, headers=headers
    )
    assert created.status_code in (200, 201), created.text
    # The next lock keeps only the hash of the session it locks: the unlocked one's ended.
    await _lock(client, headers)
    row = await db_session.get(AppSetting, app_lock.LOCKED_KEY)
    assert row is not None
    await db_session.refresh(row)
    assert len(json.loads(row.value)) == 1
    await _unlock(client, headers)
    assert (await client.get("/api/v1/accounts")).status_code == 200


async def test_signing_out_works_under_the_lock_and_a_new_sign_in_is_open(
    client: AsyncClient,
) -> None:
    secret, headers = await _signed_in(client)
    await _lock(client, headers)

    assert (await client.post("/api/v1/auth/logout", headers=headers)).status_code == 204
    client.cookies.clear()
    auth_endpoints._login_history.clear()
    challenge = (
        await client.post("/api/v1/auth/login", json={"username": USERNAME, "password": PASSWORD})
    ).json()["challenge"]
    signed_in = await client.post(
        "/api/v1/auth/login/totp", json={"challenge": challenge, "code": pyotp.TOTP(secret).now()}
    )
    assert signed_in.status_code == 200, signed_in.text
    assert (await client.get("/api/v1/accounts")).status_code == 200


async def test_background_work_is_not_the_session_and_goes_on(
    client: AsyncClient,
    db_session: AsyncSession,
    own_session: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.core.config import get_settings
    from app.main import _scheduled_net_worth_snapshot

    _, headers = await _signed_in(client)
    await _lock(client, headers)

    # A scheduled job runs on a session of its own, not on a request.
    await _scheduled_net_worth_snapshot()
    snapshots = (
        await db_session.execute(select(func.count()).select_from(NetWorthSnapshot))
    ).scalar_one()
    assert snapshots == 1

    # The machine token is no session either: it reads while the reader's session is locked.
    monkeypatch.setattr(get_settings(), "API_TOKEN", "machine-token-2270")
    machine = await client.get(
        "/api/v1/accounts", headers={"Authorization": "Bearer machine-token-2270"}
    )
    assert machine.status_code == 200
    assert (await client.get("/api/v1/accounts")).status_code == 423


async def test_an_unlocked_session_is_unchanged_and_a_setting_that_does_not_read_locks_nobody(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    _, headers = await _signed_in(client)
    assert await db_session.get(AppSetting, app_lock.LOCKED_KEY) is None
    for path in READS:
        assert (await client.get(path)).status_code == 200, path

    db_session.add(AppSetting(key=app_lock.LOCKED_KEY, value="not json"))
    await db_session.commit()
    assert (await client.get("/api/v1/accounts")).status_code == 200
    # The next lock writes the setting anew.
    await _lock(client, headers)
    assert (await client.get("/api/v1/accounts")).status_code == 423


async def test_two_sessions_locking_at_once_both_stay_locked(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The lock is a compare-and-swap: a write that read the setting before another lock landed
    reads again, so neither session is dropped (a lost update would leave one open)."""
    from app.models.auth import AuthUser
    from app.services import auth_service

    _, headers = await _signed_in(client)
    await _lock(client, headers)
    user = (await db_session.execute(select(AuthUser))).scalar_one()
    _, other = await auth_service.create_session(db_session, user, "127.0.0.1", "second device")
    await db_session.commit()

    stored = app_lock._stored
    calls = 0

    async def read_before_the_other_lock(db: AsyncSession) -> str | None:
        nonlocal calls
        calls += 1
        return "[]" if calls == 1 else await stored(db)

    monkeypatch.setattr(app_lock, "_stored", read_before_the_other_lock)
    await app_lock.lock(db_session, other)
    await db_session.commit()
    monkeypatch.setattr(app_lock, "_stored", stored)

    assert calls == 2
    assert await app_lock.is_locked(db_session, other.token_hash)
    assert (await client.get("/api/v1/accounts")).status_code == 423, "the first stays locked"
