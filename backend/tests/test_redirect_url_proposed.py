"""The settings screen proposes the address the reader reached the install on (her panel 2,
20 September 2026), and only while the stored redirect URL is still the compiled-in default.

The read carries two fields for it: `enable_banking_redirect_url_is_default`, which is the one
fact the screen needs to know whether a proposal is in order, and
`enable_banking_installation_origin`, which is the scheme and host of THIS request — the browser's
`Origin` first, then the forwarded pair from a trusted proxy, then the request line.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from httpx import AsyncClient

from app.api.v1.endpoints import system as system_endpoint
from app.core import config as config_module


@pytest.fixture(autouse=True)
def _isolate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_env = tmp_path / ".env"
    fake_env.write_text("SECRET_KEY=existing\nENABLE_BANKING_APP_ID=test-app-id\n", encoding="utf-8")
    monkeypatch.setattr(system_endpoint, "ENV_FILE", fake_env)
    monkeypatch.setattr(system_endpoint, "CERTS_DIR", tmp_path / "certs")
    monkeypatch.setattr(config_module, "BASE_DIR", tmp_path)


@pytest.mark.asyncio
async def test_the_origin_the_reader_came_in_on_is_offered_while_the_default_stands(
    client: AsyncClient,
) -> None:
    # The test environment's `.env` names no redirect URL, so the compiled default stands.
    response = await client.get(
        "/api/v1/system/config", headers={"origin": "http://192.0.2.10:3000/"}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["enable_banking_redirect_url_is_default"] is True
    # Trailing slash gone: the screen appends the fixed tail itself.
    assert body["enable_banking_installation_origin"] == "http://192.0.2.10:3000"


def test_a_saved_address_ends_the_proposal(monkeypatch: pytest.MonkeyPatch) -> None:
    """Measured on the view rather than through a PUT: in the test environment the save writes the
    fixture's `.env` while `get_settings()` reads another, so a round trip cannot show the flag
    turning. The flag is one comparison, and this is that comparison, both ways."""
    from starlette.requests import Request

    request = Request({"type": "http", "method": "GET", "scheme": "http", "path": "/", "query_string": b"",
                       "headers": [(b"origin", b"http://192.0.2.10:3000")], "client": ("127.0.0.1", 1), "server": ("127.0.0.1", 8000)})
    base = system_endpoint._fresh_settings_view()
    # The threshold and its base come from the database (#1850): beside the view, as a route adds them.
    figures = {"base_currency": "EUR", "low_balance_threshold": None}

    monkeypatch.setattr(system_endpoint, "_fresh_settings_view",
                        lambda: {**base, "enable_banking_redirect_url": "https://balance.example.com/api/v1/sync/callback"})
    saved = system_endpoint._config_view(request, **figures)
    assert saved.enable_banking_redirect_url_is_default is False
    # The origin is still reported — it is a fact about the request — but the flag says not to use it.
    assert saved.enable_banking_installation_origin == "http://192.0.2.10:3000"

    monkeypatch.setattr(system_endpoint, "_fresh_settings_view",
                        lambda: {**base, "enable_banking_redirect_url": "http://localhost:3000/api/v1/sync/callback"})
    assert system_endpoint._config_view(request, **figures).enable_banking_redirect_url_is_default is True


@pytest.mark.asyncio
async def test_without_an_origin_header_the_host_is_read_from_the_request(client: AsyncClient) -> None:
    response = await client.get("/api/v1/system/config")
    assert response.status_code == 200, response.text
    # The test client addresses the app as `http://test`; that is the request line's host.
    assert response.json()["enable_banking_installation_origin"] == "http://test"


def test_a_forwarded_host_is_believed_only_from_a_trusted_proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    from starlette.requests import Request

    def request(headers: dict[str, str]) -> Request:
        scope = {
            "type": "http",
            "method": "GET",
            "scheme": "http",
            "path": "/",
            "query_string": b"",
            "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
            "client": ("203.0.113.9", 1234),
            "server": ("127.0.0.1", 8000),
        }
        return Request(scope)

    forwarded = {"host": "127.0.0.1:8000", "x-forwarded-host": "balance.example.com", "x-forwarded-proto": "https"}

    monkeypatch.setattr(system_endpoint, "forwarded_headers_trusted", lambda _r: False)
    assert system_endpoint._installation_origin(request(forwarded)) == "http://127.0.0.1:8000"

    monkeypatch.setattr(system_endpoint, "forwarded_headers_trusted", lambda _r: True)
    assert system_endpoint._installation_origin(request(forwarded)) == "https://balance.example.com"

    # Nothing to go on at all: empty, and the screen falls back to the stored value.
    assert system_endpoint._installation_origin(request({})) == ""
