"""The sync and assistant limits count an IPv6 client by its /48, an IPv4 one by its address (#2835).

Both keyed their per-minute limits on the exact address, so an IPv6 client, which holds a whole /64
and usually a /48, had a fresh budget for every address it stepped to. They now key on the sign-in
brake's network (`network_key`, #2939) with IPv4 left as it was: the address itself.
"""
from __future__ import annotations

import time
import types
from collections import deque
from typing import cast

import pytest
from fastapi import BackgroundTasks, HTTPException, Request

from app.api.v1.endpoints import assistant as assistant_endpoints
from app.api.v1.endpoints import sync as sync_endpoints
from app.core.client_ip import network_key
from app.core.config import get_settings
from app.services import llm_providers


def _request(ip: str) -> Request:
    """A request straight from `ip`, no proxy in between: what the limits read of one."""
    return cast(Request, types.SimpleNamespace(client=types.SimpleNamespace(host=ip), headers={}))


@pytest.mark.parametrize(
    ("address", "sign_in", "per_address"),
    [
        ("2001:db8:1:2:3:4:5:6", "2001:db8:1::/48", "2001:db8:1::/48"),
        ("2001:db8:1:ffff::1", "2001:db8:1::/48", "2001:db8:1::/48"),
        ("2001:db8:2::1", "2001:db8:2::/48", "2001:db8:2::/48"),
        ("::ffff:192.0.2.7", "192.0.2.0/24", "192.0.2.7"),
        ("192.0.2.7", "192.0.2.0/24", "192.0.2.7"),
        ("unknown", "unknown", "unknown"),
    ],
)
def test_the_network_an_address_counts_under(address: str, sign_in: str, per_address: str) -> None:
    assert network_key(address) == sign_in
    assert network_key(address, ipv4_bits=32) == per_address


def _full(history: dict[str, deque[float]], key: str, limit: int) -> None:
    history[key] = deque([time.monotonic()] * limit)


@pytest.mark.asyncio
@pytest.mark.parametrize("route", ["trigger", "force"])
async def test_the_sync_brake_counts_every_address_of_an_ipv6_site_as_one(
    monkeypatch: pytest.MonkeyPatch, route: str
) -> None:
    monkeypatch.setattr(sync_endpoints, "_trigger_history", {})
    _full(sync_endpoints._trigger_history, "2001:db8:1::/48", sync_endpoints._TRIGGER_RATE_LIMIT)
    request = _request("2001:db8:1:beef::7")  # another /64 of the same site
    with pytest.raises(HTTPException) as refused:
        if route == "trigger":
            await sync_endpoints.trigger_sync(request=request, background_tasks=BackgroundTasks())
        else:
            await sync_endpoints.force_sync(
                session_id="s1", request=request, db=None,
                account_uid="uid-1", clear=False, from_date=None,
            )
    assert refused.value.status_code == 429


@pytest.mark.parametrize(
    ("spent", "other"),
    [("2001:db8:1::1", "2001:db8:2::1"), ("203.0.113.5", "203.0.113.6")],
)
def test_the_sync_brake_leaves_another_site_and_an_ipv4_neighbour_alone(
    monkeypatch: pytest.MonkeyPatch, spent: str, other: str
) -> None:
    """The budget is spent through the brake itself, so a key that grouped an IPv4 /24 fails here."""
    monkeypatch.setattr(sync_endpoints, "_trigger_history", {})
    for _ in range(sync_endpoints._TRIGGER_RATE_LIMIT):
        assert sync_endpoints._check_rate_limit(sync_endpoints._client_key(_request(spent)))
    assert not sync_endpoints._check_rate_limit(sync_endpoints._client_key(_request(spent)))
    assert sync_endpoints._check_rate_limit(sync_endpoints._client_key(_request(other)))


def test_the_assistant_limit_counts_every_address_of_an_ipv6_site_as_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(llm_providers, "active_config", lambda: None)
    monkeypatch.setattr(assistant_endpoints, "_chat_rate_history", {})
    limit = get_settings().ASSISTANT_RATE_LIMIT_PER_MINUTE
    assert limit > 0
    _full(assistant_endpoints._chat_rate_history, "2001:db8:1::/48", limit)
    with pytest.raises(HTTPException) as refused:
        assistant_endpoints._enforce_chat_limits(_request("2001:db8:1:9::1"))
    assert refused.value.status_code == 429
    # Another site keeps its own budget.
    assistant_endpoints._enforce_chat_limits(_request("2001:db8:2::1"))


def test_the_assistant_limit_leaves_an_ipv4_neighbour_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    """Spent through the limit itself, so a key that grouped an IPv4 /24 fails here."""
    monkeypatch.setattr(llm_providers, "active_config", lambda: None)
    monkeypatch.setattr(assistant_endpoints, "_chat_rate_history", {})
    for _ in range(get_settings().ASSISTANT_RATE_LIMIT_PER_MINUTE):
        assistant_endpoints._enforce_chat_limits(_request("203.0.113.5"))
    with pytest.raises(HTTPException):
        assistant_endpoints._enforce_chat_limits(_request("203.0.113.5"))
    assistant_endpoints._enforce_chat_limits(_request("203.0.113.6"))
