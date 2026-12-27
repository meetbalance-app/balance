"""`GET /system/config` masks the Enable Banking app-id (#1095).

The schema promised "masked if set" and the handler sent the whole value. On a self-hosted box
that is the owner's own secret; on a shared host it is a customer's, and every logged-in session
— and every leaked session cookie — could read it in clear. The response now carries `****` and
the last four characters, `enable_banking_app_id_set` says whether one is configured, and a
placeholder value reads as not set.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from httpx import AsyncClient

from app.api.v1.endpoints import system as system_endpoint
from app.core import config as config_module
from app.core.config import get_settings

FULL = "00000000-1111-4222-8333-444444444e5f"


@pytest.fixture(autouse=True)
def _isolate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    fake_env = tmp_path / ".env"
    fake_env.write_text("SECRET_KEY=existing\n", encoding="utf-8")
    monkeypatch.setattr(system_endpoint, "ENV_FILE", fake_env)
    monkeypatch.setattr(system_endpoint, "CERTS_DIR", tmp_path / "certs")
    monkeypatch.setattr(config_module, "BASE_DIR", tmp_path)
    yield
    get_settings.cache_clear()


def _with_app_id(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("ENABLE_BANKING_APP_ID", value)
    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_the_response_carries_the_last_four_and_never_the_whole(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _with_app_id(monkeypatch, FULL)

    response = await client.get("/api/v1/system/config")

    assert response.status_code == 200
    data = response.json()
    assert data["enable_banking_app_id"] == "****4e5f"
    assert data["enable_banking_app_id_set"] is True
    assert FULL not in response.text


@pytest.mark.asyncio
async def test_a_placeholder_reads_as_not_set(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    _with_app_id(monkeypatch, "your-app-id-here")

    data = (await client.get("/api/v1/system/config")).json()

    assert data["enable_banking_app_id"] == ""
    assert data["enable_banking_app_id_set"] is False


def test_the_mask_is_the_last_four_behind_stars() -> None:
    assert system_endpoint._masked_app_id(FULL) == "****4e5f"
    assert system_endpoint._masked_app_id("  " + FULL + " ") == "****4e5f"
    assert system_endpoint._masked_app_id("") == ""
    assert system_endpoint._masked_app_id(None) == ""
