"""The systemd unit names come from config, in every reader (#1114).

`system.py` named `balance.service`, `balance-frontend.service` and `balance-self-update`
literally in nine places. With `SERVICE_UNIT_NAME=balance@x.service` each reader must name that
unit: the restart command, the journal reader behind `/system/logs`, the service status, the
logpack, and the transient unit the self-update launches. None of these reach the host here —
the process calls are captured, and `_do_restart` stays under conftest's net (the command it
would run is read from `_restart_command`).
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from pathlib import Path

import pytest
from httpx import AsyncClient

from app.api.v1.endpoints import system as system_endpoint
from app.core.config import get_settings

pytestmark = pytest.mark.asyncio

SERVICE = "balance@x.service"
FRONTEND = "balance-frontend@x.service"
SELF_UPDATE = "balance-self-update@x"


@pytest.fixture(autouse=True)
def _renamed_units(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    # Through the environment, not by writing on the cached object: a route's request may rebuild
    # the settings (the client fixture clears the cache), and a rebuilt Settings reads the env.
    monkeypatch.setenv("SERVICE_UNIT_NAME", SERVICE)
    monkeypatch.setenv("FRONTEND_UNIT_NAME", FRONTEND)
    monkeypatch.setenv("SELF_UPDATE_UNIT_NAME", SELF_UPDATE)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


class _Proc:
    def __init__(self, returncode: int = 0, stdout: bytes = b"") -> None:
        self.returncode = returncode
        self._stdout = stdout

    async def communicate(self) -> tuple[bytes, bytes]:
        return self._stdout, b""


def _capture_exec(monkeypatch: pytest.MonkeyPatch, *, stdout: bytes = b"") -> list[list[str]]:
    calls: list[list[str]] = []

    async def fake_exec(*args: str, **_: object) -> _Proc:
        calls.append(list(args))
        return _Proc(stdout=stdout)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    return calls


def test_the_restart_command_names_the_configured_unit() -> None:
    assert system_endpoint._restart_command()[-1] == SERVICE
    assert "balance.service" not in system_endpoint._restart_command()


async def test_the_logs_route_reads_the_configured_unit(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[str] = []

    async def fake_read(unit: str, *, lines: int, level: str | None = None) -> list[dict[str, str]]:
        asked.append(unit)
        return []

    monkeypatch.setattr(system_endpoint, "_read_journal_entries", fake_read)

    response = await client.get("/api/v1/system/logs?lines=5")

    assert response.status_code == 200, response.text
    assert asked == [SERVICE]


async def test_the_service_status_asks_systemd_about_both_configured_units(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _capture_exec(monkeypatch, stdout=b"ActiveState=active\n")

    status = await system_endpoint._service_status()

    assert [call[2] for call in calls] == [SERVICE, FRONTEND]
    assert set(status) >= {SERVICE, FRONTEND}


async def test_the_logpack_reads_both_configured_units(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[str] = []

    async def fake_safe_journal(unit: str, *, lines: int) -> list[dict[str, str]]:
        asked.append(unit)
        return [{"message": "x", "priority": "6"}]

    monkeypatch.setattr(system_endpoint, "_safe_journal", fake_safe_journal)
    monkeypatch.setattr(system_endpoint, "_service_status", _no_status)

    response = await client.get("/api/v1/system/logpack?lines=50")

    assert response.status_code == 200, response.text
    assert asked == [SERVICE, FRONTEND]


async def _no_status() -> dict[str, object]:
    return {}


async def test_the_self_update_launches_the_configured_transient_unit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    script = tmp_path / "apply_update.sh"
    script.write_text("#!/bin/bash\n", encoding="utf-8")
    monkeypatch.setattr(system_endpoint, "_UPDATE_SCRIPT", script)
    monkeypatch.setattr(system_endpoint.shutil, "which", lambda name: "/usr/bin/systemd-run")
    calls = _capture_exec(monkeypatch)

    await system_endpoint._run_update()

    assert len(calls) == 1
    args = calls[0]
    assert args[args.index("--unit") + 1] == SELF_UPDATE
    assert "balance-self-update" not in " ".join(args).replace(SELF_UPDATE, "")


async def test_the_journal_reader_hands_a_range_to_journalctl(monkeypatch: pytest.MonkeyPatch) -> None:
    """The activity log's technical kind (19 September 2026) reads a DAY RANGE, newest first:
    `--since`/`--until` spelled in UTC, `-r`, and a ceiling of its own above the system screen's
    five hundred — which stays the default for every other caller."""
    from datetime import UTC, datetime

    calls = _capture_exec(monkeypatch, stdout=b"")
    await system_endpoint._read_journal_entries(
        SERVICE,
        lines=2000,
        since=datetime(2026, 9, 2, 22, 0),
        until=datetime(2026, 9, 3, 22, 0, tzinfo=UTC),
        newest_first=True,
        cap=2000,
    )
    cmd = calls[-1]
    assert cmd[:3] == ["journalctl", "-u", SERVICE]
    assert cmd[cmd.index("-n") + 1] == "6000"
    assert "-r" in cmd
    assert cmd[cmd.index("--since") + 1] == "2026-09-02 22:00:00 UTC"
    assert cmd[cmd.index("--until") + 1] == "2026-09-03 22:00:00 UTC"

    await system_endpoint._read_journal_entries(SERVICE, lines=2000)
    plain = calls[-1]
    assert plain[plain.index("-n") + 1] == "1500", "the default ceiling is still five hundred"
    assert "-r" not in plain and "--since" not in plain
