"""#1116 — `X-Forwarded-Host` and `X-Forwarded-Proto` are believed only from a trusted proxy.

The passkey RP ID and origin (`auth.py::_request_rp_id`, `_request_origin`) and the `Secure` flag
on the session cookie (`deps.py::_request_is_https`) were read from those two headers whatever
the peer. The same test `resolve_client_ip` applies to `X-Forwarded-For` now applies to them:
`client_ip.forwarded_headers_trusted`. A peer outside `TRUSTED_PROXY_IPS` gets the request line
and the `Host` header; a peer on the list (the bundled frontend proxy, an on-box reverse proxy,
the IP a self-hoster listed) is believed as before.

The default install is NOT what these tests reach. There the backend's only peer is the frontend
proxy on loopback, trusted, and it used to pass a visitor's header through verbatim — the visitor
chose the RP ID with a loopback peer in front. That half is closed in `frontend/lib/proxy-headers.mjs`
(the proxy states what it observed unless ITS peer is trusted) and measured on the wire in
`frontend/lib/proxy-headers.test.mjs`; the whole path, through the real proxy, is
`frontend/e2e/proxy-trust.spec.ts`. What is measured here is the backend's own half: a caller on
the backend port directly, and a trusted peer's headers still honoured.
"""

from __future__ import annotations

import time

import pyotp
import pytest
from httpx import ASGITransport, AsyncClient
from starlette.requests import Request

from app.api import deps
from app.api.v1.endpoints import auth as auth_endpoints
from app.core.client_ip import forwarded_headers_trusted
from app.core.config import get_settings
from app.main import app
from tests.test_auth_flow import PASSWORD, USERNAME, _complete_setup

LAN_VISITOR = "203.0.113.9"
BUNDLED_PROXY = "127.0.0.1"


def _req(peer: str | None, *, scheme: str = "http", **headers: str) -> Request:
    raw = [(k.replace("_", "-").encode(), v.encode()) for k, v in headers.items()]
    scope = {
        "type": "http",
        "method": "POST",
        "scheme": scheme,
        "path": "/",
        "headers": raw,
        "client": (peer, 12345) if peer else None,
        "server": ("test", 80),
        "query_string": b"",
    }
    return Request(scope)


# ── the helper ────────────────────────────────────────────────────────────────────────────────


def test_the_bundled_proxy_is_trusted_by_default() -> None:
    assert forwarded_headers_trusted(_req(BUNDLED_PROXY)) is True


def test_a_lan_visitor_is_not() -> None:
    assert forwarded_headers_trusted(_req(LAN_VISITOR)) is False


def test_no_peer_is_not() -> None:
    assert forwarded_headers_trusted(_req(None)) is False


def test_an_empty_list_trusts_nobody(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "TRUSTED_PROXY_IPS", "")
    assert forwarded_headers_trusted(_req(BUNDLED_PROXY)) is False


# ── the RP ID and origin ──────────────────────────────────────────────────────────────────────


@pytest.fixture
def derived_from_headers(monkeypatch: pytest.MonkeyPatch) -> None:
    """The explicit settings off, so the request decides — the case under test."""
    monkeypatch.setattr(get_settings(), "WEBAUTHN_RP_ID", "")
    monkeypatch.setattr(get_settings(), "WEBAUTHN_ORIGIN", "")


def test_rp_id_ignores_a_lan_visitors_forwarded_host(derived_from_headers: None) -> None:
    req = _req(LAN_VISITOR, host="balance.lan:3000", x_forwarded_host="evil.example")
    assert auth_endpoints._request_rp_id(req) == "balance.lan"


def test_rp_id_honours_a_trusted_proxys_forwarded_host(derived_from_headers: None) -> None:
    req = _req(BUNDLED_PROXY, host="127.0.0.1:8000", x_forwarded_host="balance.example")
    assert auth_endpoints._request_rp_id(req) == "balance.example"


def test_origin_ignores_a_lan_visitors_forwarded_host_and_proto(derived_from_headers: None) -> None:
    # No browser Origin header: the fallback that reads the forwarded pair.
    req = _req(
        LAN_VISITOR, host="balance.lan:3000", x_forwarded_host="evil.example", x_forwarded_proto="https"
    )
    # https whatever was said: off a loopback name a passkey has no other scheme (#2020).
    assert auth_endpoints._request_origin(req) == "https://balance.lan:3000"


def test_origin_honours_a_trusted_proxys_forwarded_pair(derived_from_headers: None) -> None:
    req = _req(
        BUNDLED_PROXY, host="127.0.0.1:8000", x_forwarded_host="balance.example", x_forwarded_proto="https"
    )
    assert auth_endpoints._request_origin(req) == "https://balance.example"


# ── the cookie's Secure flag ──────────────────────────────────────────────────────────────────


def test_https_is_not_believed_from_a_lan_visitor() -> None:
    assert deps._request_is_https(_req(LAN_VISITOR, x_forwarded_proto="https")) is False


def test_https_is_believed_from_a_trusted_proxy() -> None:
    assert deps._request_is_https(_req(BUNDLED_PROXY, x_forwarded_proto="https")) is True


def test_the_request_line_decides_when_nothing_is_forwarded() -> None:
    assert deps._request_is_https(_req(LAN_VISITOR, scheme="https")) is True
    assert deps._request_is_https(_req(LAN_VISITOR, scheme="http")) is False


# ── through the endpoint, from a peer the backend does not trust ──────────────────────────────


@pytest.mark.asyncio
async def test_registration_options_from_a_lan_visitor_bind_to_host(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch, derived_from_headers: None
) -> None:
    """The issue's acceptance sentence, plus the trusted peer beside it so the contrast is visible.

    The `client` fixture's peer is 127.0.0.1; a second client on the same app, same session
    cookie, arrives from 203.0.113.9. Both send `X-Forwarded-Host: evil.example`; only the trusted
    one is believed.
    """
    secret, _ = await _complete_setup(client)
    csrf = (await client.get("/api/v1/auth/me")).json()["csrf_token"]
    captured: list[str] = []
    # Adding a passkey asks for the password and a code, each code once (#1353): two steps.
    now = time.time()
    step_up = [
        {"current_password": PASSWORD, "totp_code": pyotp.TOTP(secret).at(now + offset)}
        for offset in (0, 30)
    ]

    async def _begin_registration(db, *, user, rp_id: str, origin: str):
        captured.append(rp_id)
        return {"challenge_id": "reg-1", "options": {"challenge": "abc"}}

    monkeypatch.setattr(auth_endpoints.webauthn_service, "begin_registration", _begin_registration)

    headers = {"X-CSRF-Token": csrf, "X-Forwarded-Host": "evil.example"}
    trusted = await client.post(
        "/api/v1/auth/webauthn/register/options", headers=headers, json=step_up[0]
    )
    assert trusted.status_code == 200, trusted.text

    async with AsyncClient(
        transport=ASGITransport(app=app, client=(LAN_VISITOR, 40000)),
        base_url="http://test",
        cookies=client.cookies,
    ) as visitor:
        untrusted = await visitor.post(
            "/api/v1/auth/webauthn/register/options", headers=headers, json=step_up[1]
        )
    assert untrusted.status_code == 200, untrusted.text

    assert captured[0] == "evil.example"  # the trusted peer: believed, as a listed proxy must be
    # The LAN visitor: the Host header (`test`, from the base URL), whatever it claimed.
    assert captured[1] == "test"


@pytest.mark.asyncio
async def test_login_cookie_is_not_secure_on_a_lan_visitors_say_so(client: AsyncClient) -> None:
    """`X-Forwarded-Proto: https` from an untrusted peer over plain http: no `Secure` flag."""
    secret, _ = await _complete_setup(client)
    async with AsyncClient(
        transport=ASGITransport(app=app, client=(LAN_VISITOR, 40001)), base_url="http://test"
    ) as visitor:
        first = await visitor.post(
            "/api/v1/auth/login",
            json={"username": USERNAME, "password": PASSWORD},
            headers={"X-Forwarded-Proto": "https"},
        )
        assert first.status_code == 200, first.text
        second = await visitor.post(
            "/api/v1/auth/login/totp",
            json={"challenge": first.json()["challenge"], "code": pyotp.TOTP(secret).now()},
            headers={"X-Forwarded-Proto": "https"},
        )
    assert second.status_code == 200, second.text
    set_cookie = "; ".join(second.headers.get_list("set-cookie"))
    assert "balance_session" in set_cookie or "session" in set_cookie.lower(), set_cookie
    assert "secure" not in set_cookie.lower()
