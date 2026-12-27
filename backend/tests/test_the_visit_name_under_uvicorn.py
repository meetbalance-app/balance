"""The name a visit came in on, as the real uvicorn hands the request over (#2166, item 10).

`balance.service` runs `uvicorn app.main:app --host 127.0.0.1` with uvicorn's own proxy headers on,
which trust 127.0.0.1: uvicorn replaces the client with the visitor the bundled proxy appended to
`X-Forwarded-For` before the app sees the request. `forwarded_headers_trusted` then judged that
visitor, a LAN address outside `TRUSTED_PROXY_IPS`, and ignored the `X-Forwarded-Host` the bundled
proxy wrote; the name fell back to the Host that proxy rewrote, `127.0.0.1:8000`. Settings -> System
read "Derived from the address you come in on: 127.0.0.1", and a configured name never fit a LAN
visit, so the panel warned that no passkey could be added where one could.

The connection itself still says where it came from: one that arrived on a loopback address came
from this box, the bundled proxy, whatever client uvicorn names. These run the request through
uvicorn's own middleware, as production does.
"""
from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any, cast

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from starlette.requests import Request
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from app.api.v1.endpoints.auth import _request_rp_id
from app.core.client_ip import forwarded_headers_trusted
from app.core.config import get_settings
from app.main import app
from app.services.connection_status import visit_name

LAN_VISITOR = "203.0.113.9"
#: What the bundled proxy sends the backend for a LAN visit on https://box.lan:3000.
FROM_THE_BUNDLED_PROXY = {
    "host": "127.0.0.1:8000",
    "x-forwarded-for": LAN_VISITOR,
    "x-forwarded-host": "box.lan:3000",
    "x-forwarded-proto": "https",
}


async def _as_uvicorn_hands_it_over(server: tuple[str, int], peer: tuple[str, int]) -> Request:
    """The request the app sees after uvicorn's proxy headers, trusting 127.0.0.1 as by default."""
    seen: list[dict[str, Any]] = []

    async def the_app(scope: dict[str, Any], _receive: Any, _send: Any) -> None:
        seen.append(scope)

    scope = {
        "type": "http", "method": "GET", "scheme": "http", "path": "/", "query_string": b"",
        "headers": [(k.encode(), v.encode()) for k, v in FROM_THE_BUNDLED_PROXY.items()],
        "server": server, "client": peer,
    }
    uvicorn_in_front: Any = ProxyHeadersMiddleware(cast(Any, the_app), trusted_hosts="127.0.0.1")
    await uvicorn_in_front(scope, None, None)
    return Request(seen[0])


@pytest.fixture
def no_name_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "TRUSTED_PROXY_IPS", "127.0.0.1,::1")
    monkeypatch.setattr(get_settings(), "WEBAUTHN_RP_ID", "")


async def test_a_lan_visit_through_the_bundled_proxy_is_named_by_the_host_it_came_in_on(
    no_name_configured: None,
) -> None:
    """The issue's proof: uvicorn names the LAN visitor as the client; the name is box.lan, as the
    registration derives it too (the two are one derivation, #2146)."""
    request = await _as_uvicorn_hands_it_over(("127.0.0.1", 8000), ("127.0.0.1", 51234))
    assert request.client is not None and request.client.host == LAN_VISITOR
    assert forwarded_headers_trusted(request) is True
    assert visit_name(request) == "box.lan"
    assert _request_rp_id(request) == "box.lan"


async def test_a_caller_on_a_port_off_loopback_is_still_held_to_the_peer_test(
    no_name_configured: None,
) -> None:
    """A backend listening on a LAN address meets callers that are not this box: their forwarded
    host is not believed, as before (#1116)."""
    request = await _as_uvicorn_hands_it_over(("192.0.2.35", 8000), (LAN_VISITOR, 51234))
    assert forwarded_headers_trusted(request) is False
    assert visit_name(request) == "127.0.0.1"


@pytest_asyncio.fixture
async def through_uvicorn(client: AsyncClient) -> AsyncIterator[AsyncClient]:
    """The app wrapped in uvicorn's proxy headers, on the loopback address the unit listens on;
    `client` set the test database up."""
    async with AsyncClient(
        transport=ASGITransport(
            app=cast(Any, ProxyHeadersMiddleware(cast(Any, app), trusted_hosts="127.0.0.1")),
            client=("127.0.0.1", 51234),
        ),
        base_url="http://127.0.0.1:8000",
    ) as wrapped:
        yield wrapped


@pytest.mark.parametrize(
    ("rp_id", "visit", "notice"),
    [
        # The installer's own choice on a box reached directly: its certificate's name (rule 3).
        ("box.lan", "box.lan", None),
        ("", "box.lan", None),
    ],
)
async def test_settings_names_the_visit_and_warns_of_nothing(
    through_uvicorn: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
    rp_id: str,
    visit: str,
    notice: str | None,
) -> None:
    monkeypatch.setattr(get_settings(), "TRUSTED_PROXY_IPS", "127.0.0.1,::1")
    monkeypatch.setattr(get_settings(), "WEBAUTHN_RP_ID", rp_id)
    monkeypatch.setattr(get_settings(), "WEBAUTHN_ORIGIN", "")
    headers = {k: v for k, v in FROM_THE_BUNDLED_PROXY.items() if k != "host"}
    response = await through_uvicorn.get("/api/v1/system/connection", headers=headers)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["visit_name"] == visit
    assert body["passkey_notice"] == notice
