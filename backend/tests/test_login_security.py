"""Unit tests: trusted-proxy client-IP resolution and single-use login challenge
helpers. Pure-function level; the endpoint integration lives in
``test_auth_flow.py``."""
from __future__ import annotations

import pytest
from starlette.requests import Request

from app.api.v1.endpoints import auth as auth_endpoints
from app.core.config import get_settings


def _req(peer: str | None, xff: str | None = None) -> Request:
    headers: list[tuple[bytes, bytes]] = []
    if xff is not None:
        headers.append((b"x-forwarded-for", xff.encode()))
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/",
        "headers": headers,
        "client": (peer, 12345) if peer else None,
        "query_string": b"",
    }
    return Request(scope)


# ── S3: client IP behind a trusted reverse proxy ──────────────────────────────

def test_trusted_peer_honours_forwarded_for() -> None:
    assert auth_endpoints._client_ip(_req("127.0.0.1", "9.9.9.9")) == "9.9.9.9"


def test_spoofed_prepended_forwarded_for_takes_rightmost_untrusted_hop() -> None:
    # A client prepends a bogus X-Forwarded-For; the trusted proxy APPENDS the peer it
    # observed to the right. The genuine client is the right-most non-proxy hop, so a
    # spoofed left-most value must be ignored.
    assert auth_endpoints._client_ip(_req("127.0.0.1", "1.1.1.1, 9.9.9.9")) == "9.9.9.9"


def test_untrusted_peer_ignores_forwarded_for() -> None:
    # Direct (non-proxy) peer must never have its X-Forwarded-For trusted.
    assert auth_endpoints._client_ip(_req("203.0.113.7", "9.9.9.9")) == "203.0.113.7"


def test_no_forwarded_for_uses_peer() -> None:
    assert auth_endpoints._client_ip(_req("127.0.0.1")) == "127.0.0.1"


def test_missing_client_returns_unknown() -> None:
    assert auth_endpoints._client_ip(_req(None)) == "unknown"


def test_a_range_of_every_address_trusts_no_forwarded_hop(monkeypatch: pytest.MonkeyPatch) -> None:
    # The login brake parsed TRUSTED_PROXY_IPS with its own copy, which kept a /0 (#1379): with
    # 0.0.0.0/0 every IPv4 peer was a proxy, and the IPv6 hop it forwarded was believed.
    monkeypatch.setattr(get_settings(), "TRUSTED_PROXY_IPS", "127.0.0.1,::1,0.0.0.0/0")
    assert auth_endpoints._client_ip(_req("203.0.113.7", "2001:db8::1")) == "203.0.113.7"


def test_rate_limit_is_keyed_per_resolved_ip() -> None:
    auth_endpoints._login_history.clear()
    ip_a, ip_b = "9.9.9.9", "8.8.8.8"
    for _ in range(auth_endpoints._LOGIN_RATE_LIMIT):
        assert auth_endpoints._check_login_rate(ip_a) is True
    # ip_a is exhausted; a different resolved client IP is unaffected (no shared bucket).
    assert auth_endpoints._check_login_rate(ip_a) is False
    assert auth_endpoints._check_login_rate(ip_b) is True
    auth_endpoints._login_history.clear()


# ── S4: single-use login challenge helpers ────────────────────────────────────

def test_challenge_spent_after_success() -> None:
    auth_endpoints._spent_challenges.clear()
    auth_endpoints._challenge_fail_counts.clear()
    tok = "challenge-success"
    assert auth_endpoints._challenge_is_spent(tok) is False
    auth_endpoints._spend_challenge(tok)
    assert auth_endpoints._challenge_is_spent(tok) is True
    auth_endpoints._spent_challenges.clear()


def test_challenge_invalidated_after_max_failures() -> None:
    auth_endpoints._spent_challenges.clear()
    auth_endpoints._challenge_fail_counts.clear()
    tok = "challenge-brute"
    for _ in range(auth_endpoints._CHALLENGE_MAX_ATTEMPTS - 1):
        auth_endpoints._record_challenge_failure(tok)
    assert auth_endpoints._challenge_is_spent(tok) is False
    auth_endpoints._record_challenge_failure(tok)  # crosses the threshold
    assert auth_endpoints._challenge_is_spent(tok) is True
    auth_endpoints._spent_challenges.clear()
    auth_endpoints._challenge_fail_counts.clear()
