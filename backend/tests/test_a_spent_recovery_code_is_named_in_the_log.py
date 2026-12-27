"""A recovery code spent on a new authenticator is named in the login audit (#2146, item 6).

The new authenticator's begin takes the current code or, where the old phone is gone, a recovery
code (#1235), and spends that code. Both wrote the same `totp_reenroll_begun`, so the activity log
could not tell a recovery code spent from a code typed. A begin passed with a recovery code now
writes `totp_reenroll_recovery`, as a sign-in passed with one writes `login_recovery` (#2103), and
the log reads it as the begin with its way in beside it (`detail.method`).
"""
from __future__ import annotations

import pyotp
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import auth as auth_endpoints
from app.models.auth import LoginAudit
from tests.test_auth_flow import PASSWORD, _complete_setup

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def _reset_login_state() -> None:
    auth_endpoints._login_history.clear()


async def _begin(client: AsyncClient, **second: str) -> None:
    csrf = (await client.get("/api/v1/auth/me")).json()["csrf_token"]
    resp = await client.post(
        "/api/v1/auth/totp/re-enroll/begin",
        headers={"X-CSRF-Token": csrf},
        json={"current_password": PASSWORD, **second},
    )
    assert resp.status_code == 200, resp.text


async def _events(db: AsyncSession) -> list[str]:
    rows = await db.execute(
        select(LoginAudit.event).where(LoginAudit.success.is_(True)).order_by(LoginAudit.id)
    )
    return [event for (event,) in rows]


async def test_a_begin_passed_with_a_recovery_code_says_so(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    _secret, codes = await _complete_setup(client)

    await _begin(client, recovery_code=codes[0])

    assert (await _events(db_session))[-1] == "totp_reenroll_recovery"
    page = (await client.get("/api/v1/activity", params={"kind": "access"})).json()
    newest = page["items"][0]
    assert newest["event"] == "access.totp_reenroll_begun"
    assert newest["detail"]["method"] == "totp_reenroll_recovery"


async def test_a_begin_passed_with_the_current_code_stays_as_it_was(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    secret, _codes = await _complete_setup(client)

    await _begin(client, totp_code=pyotp.TOTP(secret).now())

    assert (await _events(db_session))[-1] == "totp_reenroll_begun"
    page = (await client.get("/api/v1/activity", params={"kind": "access"})).json()
    newest = page["items"][0]
    assert newest["event"] == "access.totp_reenroll_begun"
    assert newest["detail"]["method"] == "totp_reenroll_begun"
