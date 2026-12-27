"""Trusted-proxy client-IP resolution for the shared helper used by public endpoints
(delta audit: the waitlist signup route keyed its rate limit on the raw proxy IP).
Mirrors the auth-endpoint cases in ``test_login_security.py`` — the test settings trust
loopback as a proxy."""
from __future__ import annotations

import pytest
from starlette.requests import Request

from app.core.client_ip import (
    _is_trusted_proxy,
    _parse_trusted_proxies,
    forwarded_headers_trusted,
    resolve_client_ip,
)
from app.core.config import get_settings


def _req(peer: str | None, xff: str | None = None) -> Request:
    headers: list[tuple[bytes, bytes]] = []
    if xff is not None:
        headers.append((b"x-forwarded-for", xff.encode()))
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/",
        "headers": headers,
        "client": (peer, 12345) if peer else None,
        "query_string": b"",
    }
    return Request(scope)


def test_trusted_peer_honours_forwarded_for() -> None:
    assert resolve_client_ip(_req("127.0.0.1", "9.9.9.9")) == "9.9.9.9"


def test_spoofed_prepended_forwarded_for_takes_rightmost_untrusted_hop() -> None:
    # A client prepends a bogus hop; the trusted proxy appends the peer it observed to the
    # right, so the genuine client is the right-most non-proxy hop.
    assert resolve_client_ip(_req("127.0.0.1", "1.1.1.1, 9.9.9.9")) == "9.9.9.9"


def test_untrusted_peer_ignores_forwarded_for() -> None:
    assert resolve_client_ip(_req("203.0.113.7", "9.9.9.9")) == "203.0.113.7"


def test_no_forwarded_for_uses_peer() -> None:
    assert resolve_client_ip(_req("127.0.0.1")) == "127.0.0.1"


def test_missing_client_returns_unknown() -> None:
    assert resolve_client_ip(_req(None)) == "unknown"


# A dual-stack listener hands an IPv4 peer over as `::ffff:a.b.c.d` (#2122, item 6).
_PROXY = "198.51.100.5"


@pytest.fixture
def proxy_trusted(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "TRUSTED_PROXY_IPS", f"127.0.0.1,::1,{_PROXY},198.51.100.6", raising=False)


@pytest.mark.usefixtures("proxy_trusted")
def test_a_trusted_ipv4_proxy_in_its_mapped_form_is_trusted() -> None:
    request = _req(f"::ffff:{_PROXY}", "203.0.113.9")
    assert resolve_client_ip(request) == "203.0.113.9"
    assert forwarded_headers_trusted(request)


@pytest.mark.usefixtures("proxy_trusted")
def test_a_trusted_proxy_hop_in_its_mapped_form_is_skipped() -> None:
    assert resolve_client_ip(_req("127.0.0.1", "203.0.113.9, ::ffff:198.51.100.6")) == "203.0.113.9"


@pytest.mark.usefixtures("proxy_trusted")
def test_an_untrusted_peer_in_its_mapped_form_stays_untrusted() -> None:
    request = _req("::ffff:203.0.113.7", "203.0.113.9")
    assert resolve_client_ip(request) == "::ffff:203.0.113.7"
    assert not forwarded_headers_trusted(request)


# An entry written in the mapped form is the same proxy to an IPv4 peer, as the frontend proxy
# (Node's `BlockList`) already reads it (#2154, item 6).
def test_an_ipv4_peer_matches_an_entry_written_in_its_mapped_form() -> None:
    assert _is_trusted_proxy(_PROXY, _parse_trusted_proxies(f"::ffff:{_PROXY}"))


def test_an_ipv4_peer_matches_a_range_written_in_its_mapped_form() -> None:
    nets = _parse_trusted_proxies("::ffff:198.51.100.0/120")

    assert _is_trusted_proxy("198.51.100.77", nets)
    assert _is_trusted_proxy("::ffff:198.51.100.77", nets)
    assert not _is_trusted_proxy("198.51.101.1", nets)
    assert not _is_trusted_proxy("203.0.113.7", nets)


def test_a_mapped_entry_trusts_the_ipv4_peers_forwarded_headers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(get_settings(), "TRUSTED_PROXY_IPS", f"127.0.0.1,::1,::ffff:{_PROXY}", raising=False)
    request = _req(_PROXY, "203.0.113.9")

    assert resolve_client_ip(request) == "203.0.113.9"
    assert forwarded_headers_trusted(request)
