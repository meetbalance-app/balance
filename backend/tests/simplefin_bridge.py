"""A SimpleFIN Bridge on a fake wire, for the SimpleFIN tests (#1795).

Nothing here reaches a network. `install` points every `httpx.AsyncClient` the client opens at
`FakeBridge.handle` through an `httpx.MockTransport`, and answers the outbound rules' name lookup
from a table: SimpleFIN Bridge's two hosts are public addresses (not a documentation range, which
is not public and is refused since #2344; nothing is ever sent to them), `metadata.test` a
link-local one; the client speaks to no other host (#1993). The bridge speaks protocol 2.0 as
documented: a setup token is the base64 of a claim URL, one POST claims it and answers the access
URL, a second POST is a 403, and `GET /accounts?version=2` wants HTTP Basic auth and answers the
rows posted in [start-date, end-date).
"""
from __future__ import annotations

import base64
import socket
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from app.services import outbound_destination

HOST = "beta-bridge.simplefin.org"
USER, PASSWORD = "user123", "pass456secret"
ACCESS_URL = f"https://{USER}:{PASSWORD}@{HOST}/simplefin"
CLAIM_TOKEN = "claim-for-the-tests"
CLAIM_URL = f"https://{HOST}/simplefin/claim/{CLAIM_TOKEN}"
SETUP_TOKEN = base64.b64encode(CLAIM_URL.encode()).decode()
# Every string that must never reach a log line or a response.
SECRETS = (PASSWORD, f"{USER}:{PASSWORD}", ACCESS_URL, CLAIM_TOKEN, SETUP_TOKEN)

_ADDRESSES = {
    HOST: "34.120.0.7",
    "bridge.simplefin.org": "34.120.0.8",
    "metadata.test": "169.254.169.254",
}


def token_for(url: str) -> str:
    return base64.b64encode(url.encode()).decode()


def epoch(moment: datetime) -> int:
    return int(moment.timestamp())


@dataclass
class FakeBridge:
    """The bridge's state: its accounts and rows, and every request it saw."""

    accounts: list[dict[str, Any]] = field(default_factory=list)
    connections: list[dict[str, Any]] = field(default_factory=list)
    errlist: list[dict[str, Any]] = field(default_factory=list)
    claimed: set[str] = field(default_factory=set)
    revoked: bool = False
    requests: list[httpx.Request] = field(default_factory=list)
    account_requests: list[dict[str, list[str]]] = field(default_factory=list)
    #: A test's own answer to every request, in place of the bridge's.
    answer: Callable[[httpx.Request], httpx.Response] | None = None

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.answer is not None:
            return self.answer(request)
        path = request.url.path
        if request.method == "POST" and path.startswith("/simplefin/claim/"):
            token = path.rsplit("/", 1)[-1]
            if token in self.claimed:
                return httpx.Response(403, text="Forbidden")
            self.claimed.add(token)
            return httpx.Response(200, text=ACCESS_URL)
        if request.method == "GET" and path == "/simplefin/accounts":
            expected = "Basic " + base64.b64encode(f"{USER}:{PASSWORD}".encode()).decode()
            if request.headers.get("authorization") != expected or self.revoked:
                return httpx.Response(403, text="Forbidden")
            params = parse_qs(urlsplit(str(request.url)).query)
            self.account_requests.append(params)
            return httpx.Response(200, json=self._answer(params))
        return httpx.Response(404)

    def _answer(self, params: dict[str, list[str]]) -> dict[str, Any]:
        start = int(params["start-date"][0]) if "start-date" in params else 0
        end = int(params["end-date"][0]) if "end-date" in params else 2**62
        pending = params.get("pending") == ["1"]
        accounts = []
        for account in self.accounts:
            rows = [
                row
                for row in account.get("transactions", [])
                if start <= (row.get("posted") or row.get("transacted_at") or 0) < end
                and (pending or not row.get("pending"))
            ]
            accounts.append({**account, "transactions": rows})
        return {"errlist": list(self.errlist), "connections": self.connections, "accounts": accounts}


def install(monkeypatch: pytest.MonkeyPatch, bridge: FakeBridge) -> None:
    """Every client the SimpleFIN module opens talks to `bridge`; the name lookup is a table."""
    transport = httpx.MockTransport(bridge.handle)

    class OnTheWire(httpx.AsyncClient):
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            kwargs["transport"] = transport
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", OnTheWire)

    def lookup(host: str, *_args: Any, **_kwargs: Any) -> Any:
        # A table, never a resolver: a name outside it does not resolve, and nothing is asked.
        if host in _ADDRESSES:
            address = _ADDRESSES[host]
            family = socket.AF_INET6 if ":" in address else socket.AF_INET
            return [(family, socket.SOCK_STREAM, 6, "", (address, 0))]
        raise socket.gaierror("unknown test host")

    monkeypatch.setattr(outbound_destination.socket, "getaddrinfo", lookup)


def now_utc() -> datetime:
    return datetime.now(tz=UTC)
