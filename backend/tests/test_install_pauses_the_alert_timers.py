"""An update pauses the checks that alert while Balance is stopped, and starts them at the end (#2190, item 10).

Since #2189 an update stops both services from step 3 to step 6's restart. `balance-health.timer`
(every fifteen minutes) and the weekly `balance-backup-verify.timer` kept running through that
window, found Balance down and failed: a false alarm on every update that ran long enough. Each one that runs is now stopped with the services, on both routes that stop them (step 3's
stop of an update, step 5's stop on a low-memory box), and started again at the end of the run, a
failed run's too, when Balance may really be down. Step 6 enables the health check without starting
it, so it is not run against a backend that is still starting.

These run install.sh's real `main` with the real steps 3 and 4 through the harness of
test_install_stops_balance_before_the_hand_over.py, whose `systemctl` writes every call into a log.
"""

from __future__ import annotations

import re
import subprocess
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests import installer_screen_harness as h
from tests.test_install_stops_balance_before_the_hand_over import _first, _prepare, _real, _stub
from tests.test_installer_failed_restart import _restart_block

TIMERS = ("balance-health.timer", "balance-backup-verify.timer")


@pytest.fixture
def tmp() -> Iterator[Path]:
    """A short directory, so the log's path is as long as the real one (/var/log/balance/…)."""
    with tempfile.TemporaryDirectory(prefix="b", dir="/tmp") as d:
        yield Path(d)


def _calls(log: Path) -> list[str]:
    return log.read_text(encoding="utf-8").splitlines()


def _named(calls: list[str], verb: str, timer: str) -> list[int]:
    return [i for i, c in enumerate(calls) if re.fullmatch(rf"systemctl {verb} (\S+ )*{re.escape(timer)}( \S+)*", c)]


def test_an_update_stops_the_timers_with_balance_and_starts_them_after_the_restart(tmp: Path) -> None:
    """The issue's proof: the stop and the start name the timers too."""
    install_dir = tmp / h.INSTALL
    steps = _real(h.STEPS_UPDATE, "step_download", "step_database")
    steps += "\nstep_start() {\n" + "\n".join(_restart_block()) + "\n}\n"
    script, env, log = _prepare(tmp, steps)

    code, out = h.run_pipe(script, env)

    assert code == 0, out
    calls = _calls(log)
    hand_over = _first(calls, "that hands the tree over", rf"chown -R \S+ {re.escape(str(install_dir))}")
    restart = _first(calls, "that starts it again", r"systemctl restart (\S+ )*balance\.service( \S+)*")
    for timer in TIMERS:
        stops, starts = _named(calls, "stop", timer), _named(calls, "start", timer)
        assert stops and stops[0] < hand_over, f"{timer} kept running through the update:\n" + "\n".join(calls)
        assert starts and starts[-1] > restart, f"{timer} was not started again at the end:\n" + "\n".join(calls)


def test_a_failed_update_starts_the_timers_again(tmp: Path) -> None:
    """Step 4 failed after the stop: Balance may be down, and an alert about it is a true one."""
    steps = _real(h.STEPS_UPDATE, "step_download")
    steps += '\nstep_database() { echo "INFO  [alembic.runtime.migration] Running upgrade"; MIGRATED=1; false; }\n'
    script, env, log = _prepare(tmp, steps)

    code, out = h.run_pipe(script, env)

    assert code == 1, out
    calls = _calls(log)
    for timer in TIMERS:
        stops, starts = _named(calls, "stop", timer), _named(calls, "start", timer)
        assert stops and starts and starts[-1] > stops[0], f"{timer}:\n" + "\n".join(calls)


def test_a_timer_that_was_not_running_is_not_started(tmp: Path) -> None:
    """The restore drill is set up by hand (backup-and-recovery.md): where it is off it stays off."""
    steps = _real(h.STEPS_UPDATE, "step_download", "step_database")
    steps += "\nstep_start() {\n" + "\n".join(_restart_block()) + "\n}\n"
    script, env, log = _prepare(tmp, steps)
    _stub(
        tmp / "stubs" / "systemctl",
        f'echo "$(basename "$0") $*" >> "{log}"\n'
        '[[ "$*" == *"is-active"*"balance-backup-verify.timer"* ]] && exit 3\n'
        '[[ "${1:-}" == list-unit-files ]] && echo "balance.service enabled enabled"\nexit 0\n',
    )

    code, out = h.run_pipe(script, env)

    assert code == 0, out
    calls = _calls(log)
    assert not _named(calls, "start", "balance-backup-verify.timer"), "\n".join(calls)
    assert _named(calls, "start", "balance-health.timer"), "\n".join(calls)


def test_the_stop_on_a_low_memory_box_stops_the_timers_too(tmp_path: Path) -> None:
    """Step 5's stop on a box under the memory floor, cut from install.sh with what it calls."""
    lines = h.INSTALL_SH.read_text(encoding="utf-8").splitlines()
    start = lines.index('if [ "${usable_mb:-0}" -lt 2800 ]; then', lines.index("step_build() {"))
    block = "\n".join(lines[start : lines.index("fi", start) + 1])
    pause = ""
    if "pause_alert_timers() {" in lines:
        at = lines.index("pause_alert_timers() {")
        pause = "\n".join(lines[at : lines.index("}", at) + 1]) + "\n"
    log = tmp_path / "calls.log"
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    _stub(stubs / "systemctl", f'echo "systemctl $*" >> "{log}"\nexit 0\n')
    script = "set -euo pipefail\nSUDO=''\nusable_mb=2000\nALERT_TIMERS=()\nlog_step() { :; }\n" + pause + block + "\n"

    # From a file, as the harness runs the installer: the suite refuses a command line naming `systemctl stop`.
    (tmp_path / "block.sh").write_text(script, encoding="utf-8")
    done = subprocess.run(["bash", str(tmp_path / "block.sh")], env={"PATH": f"{stubs}:/usr/bin:/bin"},
                          capture_output=True, text=True, timeout=60, check=False)

    assert done.returncode == 0, done.stderr
    calls = _calls(log)
    services = _first(calls, "that stops the services", r"systemctl stop (\S+ )*balance\.service( \S+)*")
    for timer in TIMERS:
        stops = _named(calls, "stop", timer)
        assert stops and stops[0] < services, f"{timer}:\n" + "\n".join(calls)
