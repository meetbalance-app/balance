"""#2170 item 1 — a rollback's long steps show the forward run's heartbeat.

`recover_to_previous` rebuilt the previous frontend (and the landing page) for minutes with no line
between its begin and its end, while every forward step had install.sh's spinner in a terminal and a
heartbeat every half minute without one: a rollback looked hung. These tests run the REAL
`recover_to_previous` with apply_update.sh's own progress section, in a sandbox git tree whose
install.sh beats every second and whose `npm` takes a few seconds to build, and read the journal
the button's run writes (no terminal).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.test_progress_during_long_steps import (
    EVERY,
    INSTALL_TEXT,
    PROGRESS_SECTION,
    _line,
    _rising,
)
from tests.test_update_stops_on_a_branch import _block

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")

STEP = "Putting the previous frontend back"
BEAT = re.compile(rf"^\[update\] {STEP}… still running \((\d+)s\)$", re.M)


def _git(*args: str, cwd: Path) -> str:
    env = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_TERMINAL_PROMPT": "0"}
    return subprocess.run(["git", *args], cwd=cwd, env=env, check=True, capture_output=True, text=True).stdout.strip()


def _rollback(tmp_path: Path, npm: str) -> tuple[subprocess.CompletedProcess[str], dict[str, str]]:
    """A smoke check failed after the update built the frontend from source: the code moved one
    commit on, and the rollback puts it back. `npm` is the stand-in's body."""
    tree = tmp_path / "install"
    (tree / "backend" / "data").mkdir(parents=True)
    (tree / "frontend").mkdir()
    (tree / "install.sh").write_text(INSTALL_TEXT.replace(EVERY, "PROGRESS_BEAT_EVERY=1"), encoding="utf-8")
    (tree / ".gitignore").write_text("backend/data/\n", encoding="utf-8")
    _git("init", "-q", cwd=tree)
    _git("add", "-A", cwd=tree)
    _git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "before", cwd=tree)
    before = _git("rev-parse", "HEAD", cwd=tree)
    _git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "the update", cwd=tree)
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    (stubs / "npm").write_text(f"#!/bin/bash\n{npm}\n", encoding="utf-8")
    (stubs / "uv").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    for stub in stubs.iterdir():
        stub.chmod(0o755)
    script = (
        _line("set -")
        + f'REPO_ROOT="{tree}"\n'
        + f'cd "{tree}"\n'
        + f'PREV_COMMIT="{before}"\nSTAMP="20261009T000000Z"\n'
        + 'UPDATE_STATUS_FILE="$REPO_ROOT/backend/data/update_status.json"\nCURRENT_STAGE="smoke"\n'
        + "FRONTEND_BUILT_FORWARD=1\nFRONTEND_ROUTE=source\nLANDING_ROUTE=off\n"
        + 'restart_services() { echo "RESTARTED"; }\nrestore_units() { :; }\nensure_playwright_browser() { :; }\n'
        + _block("json_escape() {", "}")
        + _block("write_status() {", "}")
        + _block(PROGRESS_SECTION, "fi")
        + 'PREV_UNIT_DIR="$(mktemp -d)"\n'
        + _line("trap '")
        + _block("recover_to_previous() {", "}")
        + 'write_status "in-progress"\n'
        + 'recover_to_previous "smoke check failed"\n'
    )
    # Not under the updater's own name: the suite refuses to start a process that names it.
    path = tmp_path / "rollback-under-test.sh"
    path.write_text(script, encoding="utf-8")
    env = {"PATH": f"{stubs}:/usr/local/bin:/usr/bin:/bin", "HOME": str(tmp_path), "LANG": "C.UTF-8",
           "GIT_CONFIG_GLOBAL": "/dev/null"}
    proc = subprocess.run(["bash", str(path)], cwd=tree, env=env, capture_output=True, text=True, timeout=60)
    status = json.loads((tree / "backend" / "data" / "update_status.json").read_text(encoding="utf-8"))
    return proc, status


def test_the_rollbacks_rebuild_beats_while_it_runs_and_ends_with_its_time(tmp_path: Path) -> None:
    proc, status = _rollback(tmp_path, '[ "$1" = run ] && sleep 3.5; exit 0')
    out = proc.stdout
    assert proc.returncode == 0, out + proc.stderr
    beats = BEAT.findall(out)
    assert len(beats) >= 2 and _rising(beats), out
    begin = out.index(f"[update] {STEP}…\n")
    took = re.search(rf"^\[update\] {STEP}: done \((\d+)s\)$", out, re.M)
    assert took and int(took.group(1)) >= 3, out
    assert begin < out.index("still running", begin) < took.start()
    assert re.search(r"^\[update\] Restarting the services: done \(\d+s\)$", out, re.M), out
    assert "RESTARTED" in out
    assert status["stage"] == "rolled-back" and status["status"] == "failed", status
    assert status["detail"] == "smoke check failed", "no rollback step failed"


def test_a_rollback_step_that_fails_says_so_and_the_status_names_it(tmp_path: Path) -> None:
    proc, status = _rollback(tmp_path, '[ "$1" = run ] && exit 1; exit 0')
    out = proc.stdout
    assert proc.returncode == 0, out + proc.stderr
    assert re.search(rf"^\[update\] {STEP}: failed \(\d+s\)$", out, re.M), out
    assert f"{STEP}: done" not in out
    assert "recovery steps that failed: frontend-build" in status["detail"], status
    assert "RESTARTED" in out, "the restart still runs"
