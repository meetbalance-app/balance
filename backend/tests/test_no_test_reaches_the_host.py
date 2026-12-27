"""No process started by the test session may act on the host — proved from the inside.

The net lives in `conftest.py` (`_install_host_net`, installed at import so it covers the
controller, every xdist worker, app start-up and a direct function call alike). Every probe here
is harmless on its own: `sudo -n /bin/true`, `systemd-run --version`, `systemctl restart` of a
unit that does not exist, an empty script named like the updater. Without the net each of them
RUNS — that is the red this file had on main a43e9865 — and with it each is refused before a
process exists, through `subprocess.run`, through asyncio and through `os.system` alike, while
the commands the suite legitimately starts (git, python, `systemctl show`) still run.
"""

from __future__ import annotations

import asyncio
import os
import shlex
import subprocess
from pathlib import Path

import pytest

from app.api.v1.endpoints import system as system_endpoint
from tests.conftest import HostReachRefused, _host_command_refused

pytestmark = pytest.mark.asyncio

UPDATER = "apply_" + "update.sh"  # the name, not a path into this tree


@pytest.mark.parametrize(
    "argv",
    [
        ["sudo", "-n", "/bin/true"],
        ["systemd-run", "--version"],
        ["systemctl", "restart", "balance-probe-does-not-exist.service"],
        ["bash", "-c", "echo probe; $SUDO systemctl restart balance-probe-does-not-exist.service"],
        ["pkill", "-0", "balance-probe-does-not-exist"],
    ],
    ids=["sudo", "systemd-run", "systemctl-restart", "bash-c-script", "pkill"],
)
async def test_a_host_command_is_refused_before_a_process_exists(argv: list[str]) -> None:
    with pytest.raises(HostReachRefused):
        subprocess.run(argv, capture_output=True, timeout=5)
    with pytest.raises(HostReachRefused):
        await asyncio.create_subprocess_exec(*argv, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
    # The service's loop starts a process in libuv: its own net judges argv in bytes and a shell line (#2266).
    with pytest.raises(HostReachRefused):
        await asyncio.create_subprocess_exec(*map(os.fsencode, argv), stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
    with pytest.raises(HostReachRefused):
        await asyncio.create_subprocess_shell(shlex.join(argv), stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)


async def test_the_deploy_scripts_are_refused_by_name_wherever_they_are(tmp_path: Path) -> None:
    script = tmp_path / UPDATER
    script.write_text("#!/bin/bash\nexit 0\n")
    script.chmod(0o755)
    with pytest.raises(HostReachRefused):
        subprocess.run(["bash", str(script)], timeout=5)
    with pytest.raises(HostReachRefused):
        subprocess.run([str(script)], timeout=5)
    with pytest.raises(HostReachRefused):
        os.system(f"bash {script}")


async def test_a_refusal_is_not_an_exception_a_handler_can_swallow() -> None:
    """`_do_restart` and `_run_update` end in `except Exception: logger.exception(...)`; a refusal
    that those catch would turn a blocked restart into a log line. It is a BaseException."""
    assert not issubclass(HostReachRefused, Exception)
    swallowed = False
    try:
        try:
            subprocess.run(["sudo", "-n", "/bin/true"], timeout=5)
        except Exception:  # the shape the handlers use
            swallowed = True
    except HostReachRefused:
        pass
    assert swallowed is False


async def test_what_the_suite_legitimately_starts_still_runs() -> None:
    assert subprocess.run(["git", "--version"], capture_output=True, timeout=5).returncode == 0
    assert subprocess.run(["bash", "-c", 'echo "sudo systemctl restart" >/dev/null; true'], timeout=5).returncode == 0
    assert _host_command_refused(["systemctl", "show", "balance.service", "--property=ActiveState"]) is None
    assert _host_command_refused(["journalctl", "-u", "balance.service", "-n", "5"]) is None
    assert _host_command_refused(["bash", "-c", "# sudo systemctl restart balance.service\ngit init -q"]) is None


async def test_the_update_launcher_is_refused_even_when_called_directly_without_its_mock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`test_update_user_session.py` calls `_run_update()` with the launch mocked. This is that
    call WITHOUT the mock: the function is real, the script exists (an empty one, in tmp — the
    net judges the name), `systemd-run` is on this box, and the launch is refused by the net
    rather than by a test author remembering. The handler's own `except Exception` does not
    catch the refusal, which is the point of it being a BaseException."""
    script = tmp_path / UPDATER
    script.write_text("#!/bin/bash\nexit 0\n")
    monkeypatch.setattr(system_endpoint, "_UPDATE_SCRIPT", script)
    monkeypatch.setattr(system_endpoint.shutil, "which", lambda _name: "/usr/bin/systemd-run")
    with pytest.raises(HostReachRefused):
        await system_endpoint._run_update()
