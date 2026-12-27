"""A fresh install does not read as "Enable Banking configured" on the placeholder app-id (#1096).

`install.sh` copies `.env.example` in, and that file had `ENABLE_BANKING_APP_ID=your-enable-banking-
app-id-here` — it could not say nothing, because the field's validator refused an empty string (it
no longer does, #2251, but an existing `.env` keeps the placeholder). Every
"is Enable Banking set up?" reader was `bool()` on the value, so the placeholder counted as a real
id in four places: the startup line, the integrations catalogue, the config view and the logpack
snapshot. `eb_app_id_configured` is the one answer; the readers reachable over HTTP are pinned
here in both directions, so the test says what "set" looks like as well as what "not set" does.
"""

from __future__ import annotations

import json

import pytest
from httpx import AsyncClient

from app.core.config import eb_app_id_configured, get_settings

PLACEHOLDER = "your-enable-banking-app-id-here"


@pytest.mark.parametrize("value", ["", "   ", None, PLACEHOLDER, "PLACEHOLDER", "example-app-id", "changeme"])
def test_empty_and_the_placeholder_family_read_as_not_configured(value: str | None) -> None:
    assert eb_app_id_configured(value) is False


@pytest.mark.parametrize("value", ["test-app-id", "00000000-1111-4222-8333-555555555555"])
def test_a_real_id_reads_as_configured(value: str) -> None:
    assert eb_app_id_configured(value) is True


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("app_id", "status", "flag"),
    [(PLACEHOLDER, "off", False), ("", "off", False), ("test-app-id", "in_use", True)],
)
async def test_the_catalogue_and_the_config_view_agree_with_the_helper(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch, app_id: str, status: str, flag: bool
) -> None:
    """The catalogue row (`in_use`/`off`) and `enable_banking_app_id_set` are the two answers a
    screen reads; on the placeholder both said "configured" — today's first row was red."""
    monkeypatch.setattr(get_settings(), "ENABLE_BANKING_APP_ID", app_id)

    catalogue = await client.get("/api/v1/system/integrations")
    assert catalogue.status_code == 200
    eb = next(i for i in catalogue.json()["items"] if i["key"] == "enable_banking")
    assert eb["status"] == status

    config = await client.get("/api/v1/system/config")
    assert config.status_code == 200
    assert config.json()["enable_banking_app_id_set"] is flag


@pytest.mark.asyncio
async def test_the_logpack_snapshot_says_not_configured_on_the_placeholder(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`system/config.json` in the logpack is what a support reader opens to ask whether the
    instance is set up; it answered `true` on a fresh install."""
    import io
    import zipfile

    monkeypatch.setattr(get_settings(), "ENABLE_BANKING_APP_ID", PLACEHOLDER)

    resp = await client.get("/api/v1/system/logpack")
    assert resp.status_code == 200
    with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
        snapshot = json.loads(zf.read("system/config.json"))
    assert snapshot["enable_banking_configured"] is False
