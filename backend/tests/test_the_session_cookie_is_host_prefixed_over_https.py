"""Over https the session cookie is `__Host-balance_session`; over plain http it stays `balance_session`.

SEC-AUTH-3 (the security audit of 13 November 2026): a cookie without the `__Host-` prefix can be
set by a sibling host (`Domain=` the parent) or by a plain-http answer, so another host could plant
a `balance_session` that the browser sends beside the real one and sign it out. The rule: the
prefix exactly where the cookie carries `Secure` (`SESSION_COOKIE_SECURE` on and a request that
came over https), since a browser refuses a `__Host-` cookie without `Secure`; a plain-http install
keeps the old name and works as before. The migration asks every https browser to sign in once:
over https a `balance_session` cookie is never believed, the one an earlier version set included,
and the sign-in ends its session and deletes it.
"""
from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request

from app.api import deps
from app.api.deps import SECURE_SESSION_COOKIE_NAME, SESSION_COOKIE_NAME
from app.api.v1.endpoints import auth as auth_endpoints
from app.core.config import get_settings
from app.main import app
from app.models.auth import AuthSession
from tests.test_auth_flow import PASSWORD, USERNAME, _complete_setup

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def _reset_login_state() -> None:
    auth_endpoints._login_history.clear()
    auth_endpoints._spent_challenges.clear()


def _https() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="https://test")


async def _sign_in(device: AsyncClient, recovery_code: str) -> list[str]:
    """Password and a recovery code; the answer's `Set-Cookie` lines."""
    resp = await device.post("/api/v1/auth/login", json={"username": USERNAME, "password": PASSWORD})
    assert resp.status_code == 200, resp.text
    resp = await device.post(
        "/api/v1/auth/login/totp",
        json={"challenge": resp.json()["challenge"], "recovery_code": recovery_code},
    )
    assert resp.status_code == 200, resp.text
    return resp.headers.get_list("set-cookie")


def _named(lines: list[str], name: str) -> str:
    found = [line for line in lines if line.startswith(f"{name}=")]
    assert len(found) == 1, lines
    return found[0]


def _request(scheme: str) -> Request:
    return Request(
        {"type": "http", "scheme": scheme, "server": ("test", 443), "path": "/", "headers": [],
         "client": ("192.0.2.9", 1)}
    )


@pytest.mark.parametrize(
    ("scheme", "secure_setting", "name"),
    [
        ("https", True, SECURE_SESSION_COOKIE_NAME),
        ("http", True, SESSION_COOKIE_NAME),
        ("https", False, SESSION_COOKIE_NAME),
        ("http", False, SESSION_COOKIE_NAME),
    ],
)
async def test_the_prefix_goes_exactly_where_secure_does(
    scheme: str, secure_setting: bool, name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "SESSION_COOKIE_SECURE", secure_setting)
    assert deps.session_cookie_name(_request(scheme)) == name


async def test_over_https_the_sign_in_sets_the_host_cookie_and_it_signs_in(client: AsyncClient) -> None:
    _, recovery = await _complete_setup(client)
    async with _https() as device:
        cookie = _named(await _sign_in(device, recovery[0]), SECURE_SESSION_COOKIE_NAME)
        attributes = [part.strip().lower() for part in cookie.split(";")[1:]]
        assert {"secure", "httponly", "path=/", "samesite=strict"} <= set(attributes), cookie
        assert not [a for a in attributes if a.startswith("domain")], cookie
        assert device.cookies.get(SESSION_COOKIE_NAME) is None
        assert (await device.get("/api/v1/auth/me")).status_code == 200


async def test_over_plain_http_the_cookie_keeps_its_name_without_secure(client: AsyncClient) -> None:
    """A self-hosted plain-http install: a `__Host-` cookie there would be dropped by the browser."""
    _, recovery = await _complete_setup(client)
    client.cookies.clear()
    cookie = _named(await _sign_in(client, recovery[0]), SESSION_COOKIE_NAME)
    assert "secure" not in [part.strip().lower() for part in cookie.split(";")[1:]], cookie
    assert (await client.get("/api/v1/auth/me")).status_code == 200


async def test_over_https_the_old_cookie_is_not_believed_and_the_sign_in_ends_it(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The migration: the cookie an earlier version set over https asks for one sign-in, which
    revokes that cookie's session and deletes the cookie."""
    _, recovery = await _complete_setup(client)
    old = client.cookies[SESSION_COOKIE_NAME]
    async with _https() as device:
        device.cookies.set(SESSION_COOKIE_NAME, old)
        assert (await device.get("/api/v1/auth/me")).status_code == 401

        lines = await _sign_in(device, recovery[0])
        _named(lines, SECURE_SESSION_COOKIE_NAME)
        assert 'max-age=0' in _named(lines, SESSION_COOKIE_NAME).lower(), lines
    sessions = (await db_session.execute(select(AuthSession))).scalars().all()
    for session in sessions:
        await db_session.refresh(session)
    assert len([s for s in sessions if s.revoked_at is None]) == 1, "the old session lives on"


async def test_a_planted_old_cookie_beside_the_host_one_signs_nobody_out(client: AsyncClient) -> None:
    """What a sibling host can still set, `balance_session`, is not read over https."""
    _, recovery = await _complete_setup(client)
    async with _https() as device:
        await _sign_in(device, recovery[0])
        device.cookies.set(SESSION_COOKIE_NAME, "planted-by-a-sibling-host")
        assert (await device.get("/api/v1/auth/me")).status_code == 200
        # A sign-out without the session's CSRF token, which a planting host cannot read, ends
        # nothing and clears nothing.
        resp = await device.post("/api/v1/auth/logout")
        assert resp.status_code == 403, resp.text
        assert "clear-site-data" not in resp.headers
        assert (await device.get("/api/v1/auth/me")).status_code == 200


async def test_signing_out_over_https_deletes_both_names(client: AsyncClient) -> None:
    _, recovery = await _complete_setup(client)
    async with _https() as device:
        await _sign_in(device, recovery[0])
        csrf = (await device.get("/api/v1/auth/me")).json()["csrf_token"]
        resp = await device.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf})
        assert resp.status_code == 204, resp.text
        lines = resp.headers.get_list("set-cookie")
        host = _named(lines, SECURE_SESSION_COOKIE_NAME)
        assert "secure" in host.lower() and "max-age=0" in host.lower(), host
        assert "max-age=0" in _named(lines, SESSION_COOKIE_NAME).lower(), lines
        assert (await device.get("/api/v1/auth/me")).status_code == 401


async def test_signing_out_with_only_a_planted_old_cookie_leaves_the_host_session_signed_in(
    client: AsyncClient,
) -> None:
    """A sign-out request that carries a planted `balance_session` and no `__Host-` cookie (the
    browser sent only what the sibling host planted, here without the real one) expires that cookie
    alone: no Clear-Site-Data, no deletion of the `__Host-` cookie, and the real session lives on."""
    _, recovery = await _complete_setup(client)
    async with _https() as device:
        await _sign_in(device, recovery[0])
        real = device.cookies[SECURE_SESSION_COOKIE_NAME]
        async with _https() as planted_only:
            planted_only.cookies.set(SESSION_COOKIE_NAME, "planted-by-a-sibling-host")
            resp = await planted_only.post("/api/v1/auth/logout")
        assert resp.status_code == 204, resp.text
        assert "clear-site-data" not in resp.headers
        lines = resp.headers.get_list("set-cookie")
        assert "max-age=0" in _named(lines, SESSION_COOKIE_NAME).lower(), lines
        assert not [line for line in lines if line.startswith(SECURE_SESSION_COOKIE_NAME)], lines
        assert device.cookies[SECURE_SESSION_COOKIE_NAME] == real
        assert (await device.get("/api/v1/auth/me")).status_code == 200
