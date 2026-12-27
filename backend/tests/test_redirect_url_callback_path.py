"""The redirect URL is checked for the callback path, not only for `http(s)://` (#1105).

A typo in the path used to surface only on the way back from the bank, as a 404 on the reader's
own frontend, with nothing pointing at the setting — the help said so itself: "checked by the
other side, at the worst possible moment". The `PUT /system/config` now refuses an address that
does not end in `/api/v1/sync/callback`, and the 422 names the expected shape.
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
@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/callback",
        "https://example.com/api/v1/sync/callback/",
        "https://example.com/api/v1/sync",
        "https://example.com",
    ],
)
async def test_an_address_without_the_callback_path_is_refused(client: AsyncClient, url: str) -> None:
    response = await client.put("/api/v1/system/config", json={"enable_banking_redirect_url": url})
    assert response.status_code == 422
    assert "/api/v1/sync/callback" in response.json()["detail"]
    assert "ENABLE_BANKING_REDIRECT_URL" not in system_endpoint.ENV_FILE.read_text(encoding="utf-8")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/api/v1/sync/callback",
        "http://192.0.2.10:3000/api/v1/sync/callback",
        "HTTPS://Balance.Example.com/api/v1/sync/callback",
    ],
)
async def test_an_address_ending_in_the_callback_path_is_saved(client: AsyncClient, url: str) -> None:
    response = await client.put("/api/v1/system/config", json={"enable_banking_redirect_url": url})
    assert response.status_code == 200, response.text
    assert f"ENABLE_BANKING_REDIRECT_URL={url}" in system_endpoint.ENV_FILE.read_text(encoding="utf-8")
