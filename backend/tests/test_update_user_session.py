"""The in-app self-update must launch via a systemd USER-session unit
(`systemd-run --user`) on a hardened (non-root) install, never via a sudoers grant
for the system-wide launcher -- see ADR-0014 in docs/decisions.md for why a sudoers
grant here would be a privilege escalation."""
from __future__ import annotations

from unittest.mock import patch

import pytest

from app.api.v1.endpoints import system as system_endpoint

pytestmark = pytest.mark.asyncio


class _FakeProc:
    def __init__(self, returncode: int = 0, output: bytes = b"ok") -> None:
        self.returncode = returncode
        self._output = output

    async def communicate(self) -> tuple[bytes, None]:
        return self._output, None


async def test_run_update_uses_user_session_when_not_root(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    script = tmp_path / "apply_update.sh"
    script.write_text("#!/bin/bash\n")
    monkeypatch.setattr(system_endpoint, "_UPDATE_SCRIPT", script)
    monkeypatch.setattr(system_endpoint.shutil, "which", lambda _name: "/usr/bin/systemd-run")
    monkeypatch.setattr(system_endpoint.os, "geteuid", lambda: 1000)  # non-root ('balance')

    captured: dict[str, tuple[str, ...]] = {}

    async def _fake_exec(*args: str, **kwargs: object) -> _FakeProc:
        captured["args"] = args
        return _FakeProc()

    with patch.object(
        system_endpoint.asyncio, "create_subprocess_exec", side_effect=_fake_exec
    ):
        await system_endpoint._run_update()

    args = captured["args"]
    assert args[0] == "systemd-run"
    assert "--user" in args
    assert "--unit" in args


async def test_run_update_uses_system_wide_when_root(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    script = tmp_path / "apply_update.sh"
    script.write_text("#!/bin/bash\n")
    monkeypatch.setattr(system_endpoint, "_UPDATE_SCRIPT", script)
    monkeypatch.setattr(system_endpoint.shutil, "which", lambda _name: "/usr/bin/systemd-run")
    monkeypatch.setattr(system_endpoint.os, "geteuid", lambda: 0)  # root (legacy install)

    captured: dict[str, tuple[str, ...]] = {}

    async def _fake_exec(*args: str, **kwargs: object) -> _FakeProc:
        captured["args"] = args
        return _FakeProc()

    with patch.object(
        system_endpoint.asyncio, "create_subprocess_exec", side_effect=_fake_exec
    ):
        await system_endpoint._run_update()

    args = captured["args"]
    assert args[0] == "systemd-run"
    assert "--user" not in args
