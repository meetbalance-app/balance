"""The update's status names the command that reads its journal on this host (#2227, item 3).

When Balance stops answering during an update, Settings tells the operator where to look. The note
named one fixed command, `journalctl _SYSTEMD_USER_UNIT=balance-self-update.service`, while the
update runs under `SELF_UPDATE_UNIT_NAME`, and a legacy root install launches it as a system unit,
whose journal `journalctl -u <unit>` reads. Such an installation was sent to an empty journal. The
status response now carries the command, built the way the launcher names the unit, and the page
keeps the last answer it had when the backend goes silent.
"""

from __future__ import annotations

import os
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from httpx import AsyncClient

from app.api.v1.endpoints import system as system_endpoint
from app.core.config import get_settings

pytestmark = pytest.mark.asyncio

_UNIT = "balance-self-update@customer37"


@pytest.fixture(autouse=True)
def _renamed_unit(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[None]:
    monkeypatch.setenv("SELF_UPDATE_UNIT_NAME", _UNIT)
    monkeypatch.setattr(system_endpoint, "_UPDATE_STATUS_FILE", tmp_path / "update_status.json")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


async def test_a_hardened_install_reads_the_user_unit_by_its_configured_name(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(system_endpoint.os, "geteuid", lambda: 1000)

    response = await client.get("/api/v1/system/update/status")

    assert response.status_code == 200
    assert response.json()["journal_command"] == f"journalctl _SYSTEMD_USER_UNIT={_UNIT}.service"


async def test_a_legacy_root_install_reads_the_system_unit(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(system_endpoint.os, "geteuid", lambda: 0)

    response = await client.get("/api/v1/system/update/status")

    assert response.status_code == 200
    assert response.json()["journal_command"] == f"journalctl -u {_UNIT}"


async def test_a_running_update_carries_the_command_too(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The page needs it from an answer BEFORE the silence, which is one of a running update."""
    monkeypatch.setattr(system_endpoint.os, "geteuid", lambda: 1000)
    system_endpoint._UPDATE_STATUS_FILE.write_text(
        '{"stage": "restart", "status": "in-progress", "started_at": "20990101T000000Z"}'
    )
    # Moved just now by the clock the app reads, which `--travel-to` moves and the filesystem's stamp does not.
    os.utime(system_endpoint._UPDATE_STATUS_FILE, (time.time(), time.time()))

    response = await client.get("/api/v1/system/update/status")

    assert response.json()["status"] == "in-progress"
    assert response.json()["journal_command"] == f"journalctl _SYSTEMD_USER_UNIT={_UNIT}.service"
