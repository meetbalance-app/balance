"""#403 — the auth endpoints survive the touch's lock-rollback.

The idle-touch commit inside ``get_current_session`` can collide with any writer that holds the
SQLite lock >15s; its guard rolls back — which expires EVERY instance in the request's
dependency-shared session — retries, and on a second collision skips the touch and returns
normally. ``auth_status`` loaded the user BEFORE that and read ``user.username`` AFTER it: a
sync lazy load on an expired instance, which under the async engine raises MissingGreenlet and
500s exactly the endpoint the frontend's auth gate cannot explain. ``/auth/me`` carries the same
shape around its second ``get_current_session`` call.

The collision is simulated by replacing the touch's commit helper with one that rolls back and
returns — the guard's own worst path, minus the two 15-second waits. The in-tree guard already
refreshes the AuthSession it returns; these tests pin that the USER the endpoint holds does not
become the next casualty.
"""
from __future__ import annotations

import pyotp
import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.services import auth_service

pytestmark = pytest.mark.asyncio

USERNAME = "beheerder"
PASSWORD = "supersecret-pass-123"


async def _provision(client: AsyncClient) -> None:
    resp = await client.post(
        "/api/v1/auth/setup", json={"username": USERNAME, "password": PASSWORD}
    )
    assert resp.status_code == 200, resp.text
    code = pyotp.TOTP(resp.json()["secret"]).now()
    resp = await client.post(
        "/api/v1/auth/setup/confirm",
        json={"username": USERNAME, "password": PASSWORD, "code": code},
    )
    assert resp.status_code == 200, resp.text


def _touch_that_hits_a_lock(monkeypatch: pytest.MonkeyPatch) -> None:
    async def rollback_and_skip(db, **_kwargs) -> None:
        # The guard's failure path in one move: the rollback that expires the identity map,
        # then the silent skip. No waiting, same end state.
        await db.rollback()

    monkeypatch.setattr(auth_service, "_commit_session_touch_with_retry", rollback_and_skip)


async def test_auth_status_survives_a_touch_rollback(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _provision(client)
    _touch_that_hits_a_lock(monkeypatch)

    resp = await client.get("/api/v1/auth/status")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["authenticated"] is True
    assert body["username"] == USERNAME
    assert body["totp_enabled"] is True


async def test_auth_me_survives_a_touch_rollback(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _provision(client)
    _touch_that_hits_a_lock(monkeypatch)

    resp = await client.get("/api/v1/auth/me")

    assert resp.status_code == 200, resp.text
    assert resp.json()["username"] == USERNAME


async def test_listing_sessions_survives_a_touch_rollback(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _provision(client)
    _touch_that_hits_a_lock(monkeypatch)

    resp = await client.get("/api/v1/auth/sessions")

    assert resp.status_code == 200, resp.text
    assert [row["current"] for row in resp.json()] == [True]


async def test_signing_another_device_out_survives_a_touch_rollback(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _provision(client)
    user = await auth_service.get_user(db_session)
    assert user is not None
    _raw, other = await auth_service.create_session(db_session, user, "192.0.2.7", "phone/1")
    await db_session.commit()
    other_id = other.id
    csrf = (await client.get("/api/v1/auth/me")).json()["csrf_token"]
    _touch_that_hits_a_lock(monkeypatch)

    # The revoke is committed before the route's second touch, so a 500 here told the browser that
    # a device it had just signed out was still in.
    resp = await client.delete(f"/api/v1/auth/sessions/{other_id}", headers={"X-CSRF-Token": csrf})

    assert resp.status_code == 204, resp.text
    # Another device: this browser keeps its cookie.
    assert "balance_session" not in resp.headers.get("set-cookie", "")
    rows = (await client.get("/api/v1/auth/sessions")).json()
    assert [row["current"] for row in rows] == [True]
    assert other_id not in [row["id"] for row in rows]
