"""A key made in a session that was signed out meanwhile is not kept (#2166, item 1).

A passed step-up renews the session token (#1767), and a session that ended while the request ran
is not renewed: the route answers 401 (#2142). `create_api_key` committed the key itself, before
the audit row and that renewal, so the 401 rolled back only the audit row and left an active key
in the list that nothing had written down. The key, its audit row and the renewal now commit
together in the route's one commit, or not at all.
"""
from __future__ import annotations

from collections.abc import AsyncGenerator
from typing import Any

import pyotp
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db
from app.api.v1.endpoints import api_keys as api_keys_endpoint
from app.api.v1.endpoints import auth as auth_endpoints
from app.main import app
from app.models.api_key import ApiKey
from app.models.auth import LoginAudit
from app.services import auth_service
from tests.test_auth_flow import PASSWORD, _complete_setup

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def _reset_login_rate() -> None:
    auth_endpoints._login_history.clear()


@pytest.fixture
def _rolls_back_like_the_app(client: AsyncClient, db_session: AsyncSession) -> None:
    """The suite's `get_db` (set by `client`) hands the test's session over and never rolls back;
    the app's rolls back when the route raises, which is what decides here what stays."""

    async def get_db_as_the_app() -> AsyncGenerator[AsyncSession, None]:
        try:
            yield db_session
        except Exception:
            await db_session.rollback()
            raise

    app.dependency_overrides[get_db] = get_db_as_the_app


async def test_a_key_made_as_another_device_signs_out_everywhere_is_not_kept(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    _rolls_back_like_the_app: None,
) -> None:
    """The issue's proof: the step-up passes, then "sign out everywhere" commits on another device
    before the key is made; the renewal refuses, and no key is left behind."""
    secret, _ = await _complete_setup(client)
    csrf = {"X-CSRF-Token": (await client.get("/api/v1/auth/me")).json()["csrf_token"]}
    passes = api_keys_endpoint._step_code_ok

    async def passes_then_signed_out_elsewhere(db: AsyncSession, user: Any, code: str) -> bool:
        ok = await passes(db, user, code)
        await auth_service.revoke_all_sessions(db, user)
        await db.commit()
        return ok

    monkeypatch.setattr(api_keys_endpoint, "_step_code_ok", passes_then_signed_out_elsewhere)
    body = {
        "name": "home-assistant",
        "scopes": ["read"],
        "current_password": PASSWORD,
        "totp_code": pyotp.TOTP(secret).now(),
    }

    resp = await client.post("/api/v1/apikeys", json=body, headers=csrf)

    assert resp.status_code == 401, resp.text
    assert (await db_session.execute(select(ApiKey))).scalars().all() == []
    events = (await db_session.execute(select(LoginAudit.event))).scalars().all()
    assert "api_key_created" not in events
