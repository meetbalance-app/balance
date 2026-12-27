"""A credential that is not ASCII is refused, not a 500 (#1379).

`security.constant_time_equals` handed its two strings to `hmac.compare_digest`, which raises
`TypeError` on a `str` that is not ASCII, and every caller compares something a request sent. A
header arrives decoded as latin-1, so one byte above 0x7f in `X-CSRF-Token` or `Authorization`, or
one such character in the login challenge, reached the exception handler instead of a refusal. The
`/metrics` bearer was mended on its own (`test_metrics_endpoint.py`); these are the others.
"""
from __future__ import annotations

import pytest
from httpx import AsyncClient

from app.api.v1.endpoints import auth as auth_endpoints
from app.core.config import get_settings
from tests.test_auth_flow import _complete_setup

pytestmark = pytest.mark.asyncio

NOT_ASCII = "\xe9".encode("latin-1")


@pytest.fixture(autouse=True)
def _reset_login_state() -> None:
    auth_endpoints._login_history.clear()
    auth_endpoints._spent_challenges.clear()
    auth_endpoints._challenge_fail_counts.clear()


async def test_a_csrf_token_that_is_not_ascii_is_a_403(client: AsyncClient) -> None:
    await _complete_setup(client)
    resp = await client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": NOT_ASCII})
    assert resp.status_code == 403
    # The gate's own comparison too: logout is open and compares the token itself (#2013).
    resp = await client.delete("/api/v1/auth/sessions/999999", headers={"X-CSRF-Token": NOT_ASCII})
    assert resp.status_code == 403
    assert (await client.get("/api/v1/auth/me")).status_code == 200, "the session is untouched"


async def test_a_bearer_that_is_not_ascii_is_a_401(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _complete_setup(client)
    client.cookies.clear()
    monkeypatch.setattr(get_settings(), "API_TOKEN", "m" * 40)
    resp = await client.get("/api/v1/accounts", headers={"Authorization": b"Bearer " + NOT_ASCII})
    assert resp.status_code == 401


async def test_a_login_challenge_that_is_not_ascii_is_a_401(client: AsyncClient) -> None:
    resp = await client.post(
        "/api/v1/auth/login/totp", json={"challenge": "abc.é", "code": "123456"}
    )
    assert resp.status_code == 401
