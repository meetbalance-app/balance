"""A failing passkey unlock is braked like the other credential routes (#2146, item 7).

Every failed unlock writes `passkey_unlock_refused` to the login audit and a security line
(#2103), but `POST /webauthn/authenticate/verify` never spent from the login's per-address brake,
so a signed-in client could write refusal rows without end. The route now spends from it first,
as `/webauthn/login/options` and the step-ups do: past the brake's limit it answers 429 before
anything is checked or written.
"""
from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import auth as auth_endpoints
from app.models.auth import LoginAudit
from tests.test_auth_flow import _complete_setup

pytestmark = pytest.mark.asyncio


async def _refusals(db: AsyncSession) -> int:
    query = select(func.count()).select_from(LoginAudit).where(
        LoginAudit.event == "passkey_unlock_refused"
    )
    return (await db.execute(query)).scalar_one()


async def test_failing_unlocks_stop_at_the_brake_and_write_no_more(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _complete_setup(client)
    headers = {"X-CSRF-Token": (await client.get("/api/v1/auth/me")).json()["csrf_token"]}
    auth_endpoints._login_history.clear()
    limit = auth_endpoints._LOGIN_RATE_LIMIT
    body = {"challenge_id": "wa_not_issued", "credential": {"id": "cred2146"}}

    answers = [
        (
            await client.post("/api/v1/auth/webauthn/authenticate/verify", json=body, headers=headers)
        ).status_code
        for _ in range(limit + 3)
    ]

    assert answers == [400] * limit + [429] * 3, answers
    assert await _refusals(db_session) == limit
