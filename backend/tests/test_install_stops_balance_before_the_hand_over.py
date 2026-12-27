"""An update stops Balance before step 3 hands the tree over, and step 6 starts it again (#2189).

From step 3's `chown -R` of the install directory to step 6's restart the tree is the installer's
owner's, but for what step 4 lends the service user, and step 4 moves the database to the new
schema. The old backend ran through all of it: on the development box on 6 October 2026, two minutes
of its scheduled jobs failing on `Permission denied` (the sync on the Enable Banking key, the
places, the OCR backfill) and 500s on the API; on production the same 500s.

These run install.sh's real `main` through installer_screen_harness.py with the real steps 3 and 4,
pointed at a directory of the test's own. `git`, `chown`, `systemctl`, `uv`, `id` and `runuser` are
stand-ins that write each call into one log, in order. Step 6 is its restart, cut out of install.sh
as test_installer_failed_restart.py cuts it.
"""

from __future__ import annotations

import re
import shutil
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests import installer_screen_harness as h
from tests.test_installer_failed_restart import _restart_block

ENV = (
    "SECRET_KEY=real\nAPI_TOKEN=real\nEXPOSE_HOST=0.0.0.0\nENVIRONMENT=production\nLOG_FORMAT=json\n"
    "CORS_ORIGINS=x\nENABLE_BANKING_REDIRECT_URL=http://192.0.2.35:3000/api/v1/sync/callback\n"
)


@pytest.fixture
def tmp() -> Iterator[Path]:
    """A short directory, so the log's path is as long as the real one (/var/log/balance/…)."""
    with tempfile.TemporaryDirectory(prefix="b", dir="/tmp") as d:
        yield Path(d)


def _stub(path: Path, body: str) -> None:
    path.write_text("#!/bin/bash\n" + body, encoding="utf-8")
    path.chmod(0o755)


def _prepare(
    tmp: Path, steps: str, *, branch: str = "main", stop_fails: bool = False
) -> tuple[Path, dict[str, str], Path]:
    """The installer with `steps`, an installation that has run before, and the stand-ins.

    `branch`: what git says the installation's checkout is on. `stop_fails`: systemctl fails a stop
    as it does for a unit it does not know."""
    install_dir = tmp / h.INSTALL
    backend = install_dir / "backend"
    (install_dir / ".git").mkdir(parents=True)
    (backend / "data").mkdir(parents=True)
    (backend / ".env-backups").mkdir()
    (backend / ".env.example").write_text("SECRET_KEY=\n", encoding="utf-8")
    (backend / ".env").write_text(ENV, encoding="utf-8")
    for folder in (install_dir, backend, backend / "data"):
        folder.chmod(0o755)
    (backend / ".env-backups").chmod(0o700)
    text = h.INSTALL_SH.read_text(encoding="utf-8").replace("${SUDO} mkdir -p /opt\n", "")
    script, env = h.prepare(tmp, steps, update=True, script_text=text)
    stubs = tmp / "stubs"
    calls = tmp / "calls.log"
    record = f'echo "$(basename "$0") $*" >> "{calls}"\n'
    _stub(
        stubs / "git",
        record + 'case "$*" in\n'
        '  config*--get-all*) exit 1 ;;\n'
        f'  *"rev-parse --abbrev-ref HEAD"*) echo {branch} ;;\n'
        "esac\nexit 0\n",
    )
    _stub(stubs / "chown", record)
    _stub(stubs / "uv", record)
    refuse = 'if [[ "${1:-}" == stop ]]; then echo "Failed to stop balance.service: Unit balance.service not loaded." >&2; exit 5; fi\n'
    _stub(
        stubs / "systemctl",
        record
        + (refuse if stop_fails else "")
        + '[[ "${1:-}" == list-unit-files ]] && echo "balance.service enabled enabled"\nexit 0\n',
    )
    _stub(stubs / "id", f'[[ "$*" == "-u balance" ]] && exit 0\nexec "{shutil.which("id") or "/usr/bin/id"}" "$@"\n')
    _stub(stubs / "runuser", '[ "$1" = -u ] && [ "$3" = -- ] || exit 2\nshift 3\nexec "$@"\n')
    return script, env, calls


def _real(steps: str, *names: str) -> str:
    """`steps` with the stand-ins for `names` renamed, so the real steps of install.sh run. Git here is
    a stand-in with no commits, so root's anchor of #2220 (test_install_anchors_the_code_root_builds.py)
    has a stand-in too: it takes none, and the tree is not compared."""
    for name in names:
        steps = steps.replace(f"{name}() {{", f"{name}_stand_in() {{")
    return steps + "\nanchor_remote_tip() { :; }\nanchor_read() { :; }\n"


def _first(calls: list[str], test: str, pattern: str) -> int:
    for i, line in enumerate(calls):
        if re.fullmatch(pattern, line):
            return i
    raise AssertionError(f"no call {test} in:\n" + "\n".join(calls))


def test_an_update_stops_balance_before_the_hand_over_and_the_migration_and_starts_it_after(tmp: Path) -> None:
    install_dir = tmp / h.INSTALL
    steps = _real(h.STEPS_UPDATE, "step_download", "step_database")
    steps += "\nstep_start() {\n" + "\n".join(_restart_block()) + "\n}\n"
    script, env, calls_log = _prepare(tmp, steps)

    code, out = h.run_pipe(script, env)

    assert code == 0, out
    calls = calls_log.read_text(encoding="utf-8").splitlines()
    stop = _first(calls, "that stops the backend", r"systemctl stop (\S+ )*balance\.service( \S+)*")
    hand_over = _first(calls, "that hands the tree over", rf"chown -R \S+ {re.escape(str(install_dir))}")
    migrate = _first(calls, "that migrates", r"uv run alembic upgrade head")
    restart = _first(calls, "that starts it again", r"systemctl restart (\S+ )*balance\.service( \S+)*")
    assert stop < hand_over < migrate < restart, "\n".join(calls)
    # Nothing between the stop and the restart starts the old one again.
    assert not [c for c in calls[stop + 1 : restart] if re.match(r"systemctl (start|restart|reload)", c)], calls


@pytest.mark.parametrize(
    ("stop_fails", "balance_now"),
    [
        (False, "Stopped for the update. It starts again when a run completes."),
        (True, "Still running the version from before, on a database already moved to the new one."),
    ],
    ids=["stopped", "a-stop-that-failed"],
)
def test_a_run_that_fails_after_the_stop_says_what_runs(tmp: Path, stop_fails: bool, balance_now: str) -> None:
    """Step 4 moved the database and then failed. The box says Balance is stopped only when the stop
    took; a stop that failed is in the log, and the old version is still running."""
    steps = _real(h.STEPS_UPDATE, "step_download")
    steps += '\nstep_database() { echo "INFO  [alembic.runtime.migration] Running upgrade"; MIGRATED=1; false; }\n'
    script, env, _calls = _prepare(tmp, steps, stop_fails=stop_fails)

    code, out = h.run_pipe(script, env)

    flat = re.sub(r"\s+", " ", out)
    assert code == 1, out
    assert "Stopped at step 4 of 6" in flat, out
    assert f"Balance now {balance_now}" in flat, out
    other = "Still running the version from before" if not stop_fails else "Stopped for the update"
    assert other not in flat, out
    [log] = (tmp / "log").glob("*.log")
    assert ("Failed to stop balance.service" in log.read_text(encoding="utf-8")) is stop_fails


def test_a_run_refused_before_anything_moves_leaves_balance_running(tmp: Path) -> None:
    """Run from inside its own install on another branch, step 3 refuses before it builds or migrates
    anything (#1362), and the old version keeps running: the stop comes after that refusal."""
    steps = _real(h.STEPS_UPDATE, "step_download")
    script, env, calls_log = _prepare(tmp, steps, branch="feature")
    # From inside its own install: the script stands in the install directory.
    inside = tmp / h.INSTALL / script.name
    script.rename(inside)

    code, out = h.run_pipe(inside, env)

    flat = re.sub(r"\s+", " ", out)
    calls = calls_log.read_text(encoding="utf-8").splitlines()
    assert code == 1, out
    assert "NOT UPDATING (on branch 'feature', not main)" in flat, out
    assert not [c for c in calls if c.startswith(("systemctl stop", "chown -R"))], calls
    assert "Balance now Still running the version from before this run." in flat, out
