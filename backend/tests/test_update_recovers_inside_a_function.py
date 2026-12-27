"""#1569 — a failure inside one of apply_update.sh's functions starts the recovery too.

The script ran under `set -euo pipefail`, and without `-E` (errtrace) bash does not run the ERR
trap inside a function: a step that failed INSIDE one (the restart, a status write, the legacy
clean-up) ended the script under `set -e` with no rollback, no restored units and a status left on
`in-progress`, so a new version whose unit refused to start stayed down on that version. These
tests run the REAL `set` line, ERR trap, status writer, on_error and recover_to_previous of
apply_update.sh, extracted by their own fences as in test_update_follows_the_prebuilt_route.py, in
a sandbox git tree. The restart is a stand-in function that fails INSIDE itself while the tree
carries the update's `unit-refuses-to-start`, as `systemctl restart` fails inside the real one when
the new version's ExecStartPre does (the real one cannot run here: the session's host net refuses
a script that restarts units); `uv` only writes down how it was called.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.test_update_stops_on_a_branch import APPLY_UPDATE, _block

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")

DEPS_STEP = 'update_step "Syncing backend dependencies"'
RESTART_STEP = 'update_step "Restarting services"'
SMOKE_STEP = 'update_step "Smoke-checking the new build"'
BANNER = "❌ Update FAILED"


def _line(prefix: str) -> str:
    """The first line of apply_update.sh that starts with `prefix`."""
    lines = APPLY_UPDATE.read_text(encoding="utf-8").splitlines()
    return next(line for line in lines if line.startswith(prefix)) + "\n"


def _git(*args: str, cwd: Path) -> str:
    env = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_TERMINAL_PROMPT": "0"}
    return subprocess.run(["git", *args], cwd=cwd, env=env, check=True, capture_output=True, text=True).stdout.strip()


def _commit(tree: Path, message: str) -> str:
    _git("add", "-A", cwd=tree)
    _git("-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", "commit", "-q", "-m", message, cwd=tree)
    return _git("rev-parse", "HEAD", cwd=tree)


def _tree(tmp_path: Path, marker: str) -> tuple[Path, str, str]:
    """A tree committed once, then an update that adds the file `marker`; returns (tree, before, after)."""
    tree = tmp_path / "install"
    (tree / "backend" / "data").mkdir(parents=True)
    (tree / ".gitignore").write_text("backend/data/\n", encoding="utf-8")
    _git("init", "-q", cwd=tree)
    before = _commit(tree, "before")
    (tree / marker).write_text("the new version\n", encoding="utf-8")
    return tree, before, _commit(tree, "the update")


def _run(tmp_path: Path, tree: Path, before: str, step: str) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    """apply_update.sh's own `set` line, recovery and ERR trap, then `step`; returns the run and every
    `uv` call. `uv` fails while the tree carries `uv-sync-fails`, the restart while it carries
    `unit-refuses-to-start`: the new version fails, the one the recovery rolls back to does not."""
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    uv = stubs / "uv"
    uv.write_text('#!/bin/sh\n[ -f "$REPO/uv-sync-fails" ] && exit 1\necho "uv $*" >> "$CALLS_LOG"\n', encoding="utf-8")
    uv.chmod(0o755)
    log = tmp_path / "calls.log"
    log.write_text("", encoding="utf-8")
    script = (
        _line("set -")
        + f'REPO_ROOT="{tree}"\n'
        + f'cd "{tree}"\n'
        + f'PREV_COMMIT="{before}"\n'
        + 'STAMP="20260926T000000Z"\n'
        + 'UPDATE_STATUS_FILE="$REPO_ROOT/backend/data/update_status.json"\n'
        + 'CURRENT_STAGE="starting"\n'
        + "FRONTEND_BUILT_FORWARD=0\n"
        + 'PREBUILT_ROLLBACK_DIR="$REPO_ROOT/frontend/.next/standalone.before-update"\n'
        + 'LANDING_ROLLBACK_DIR="$REPO_ROOT/landing/dist.before-update"\n'
        + 'restart_services() { test ! -f "$REPO_ROOT/unit-refuses-to-start"; echo "RESTARTED"; }\n'
        + 'restore_units() { echo "UNITS-RESTORED"; }\n'
        + _block("json_escape() {", "}")
        + _block("write_status() {", "}")
        + _block("step_done() {", "}")
        + _block("update_step() {", "}")
        + _block("recover_to_previous() {", "}")
        + _block("on_error() {", "}")
        + _line("trap 'on_error")
        + step
        + 'echo "REACHED-THE-END"\n'
    )
    env = {
        **os.environ,
        "PATH": f"{stubs}:{os.environ['PATH']}",
        "CALLS_LOG": str(log),
        "REPO": str(tree),
        "GIT_CONFIG_GLOBAL": "/dev/null",
    }
    proc = subprocess.run(["bash", "-c", script], cwd=tree, env=env, capture_output=True, text=True)
    return proc, log.read_text(encoding="utf-8").splitlines()


def _status(tree: Path) -> dict[str, str]:
    return json.loads((tree / "backend" / "data" / "update_status.json").read_text(encoding="utf-8"))


def test_a_restart_the_new_version_refuses_rolls_back_restores_the_units_and_says_failed(tmp_path: Path) -> None:
    """The issue's acceptance sentence at harness level: previous code, units restored, status failed."""
    tree, before, _ = _tree(tmp_path, "unit-refuses-to-start")

    proc, calls = _run(tmp_path, tree, before, _block(RESTART_STEP, "restart_services"))

    assert proc.returncode == 1, proc.stderr
    assert "REACHED-THE-END" not in proc.stdout
    assert _git("rev-parse", "HEAD", cwd=tree) == before, "the previous version is back"
    assert "UNITS-RESTORED" in proc.stdout, "the recovery put the units from before back"
    assert proc.stdout.count("RESTARTED") == 1, "and started the previous version"
    assert calls == ["uv sync --frozen"], calls
    status = _status(tree)
    assert status["stage"] == "rolled-back" and status["status"] == "failed"
    assert status["detail"].startswith("failed during restart"), status["detail"]
    assert "recovery steps that failed" not in status["detail"]


def test_a_failing_subshell_step_is_recovered_once_by_the_script_not_by_the_subshell(tmp_path: Path) -> None:
    """errtrace hands the trap to `( cd backend && uv sync --frozen )` as well. Recovering inside the
    subshell too ran the rollback twice, the first time from backend/ (where its own dependency sync
    could not find backend/), and restarted the services twice."""
    tree, before, _ = _tree(tmp_path, "uv-sync-fails")

    proc, calls = _run(tmp_path, tree, before, _block(DEPS_STEP, "( cd backend && uv sync --frozen )"))

    assert proc.returncode == 1, proc.stderr
    assert proc.stdout.count(BANNER) == 1, proc.stdout
    assert proc.stdout.count("RESTARTED") == 1, proc.stdout
    assert calls == ["uv sync --frozen"], "the old dependencies were synced once, from the tree"
    assert _git("rev-parse", "HEAD", cwd=tree) == before
    detail = _status(tree)["detail"]
    assert detail.startswith("failed during deps"), detail
    assert "recovery steps that failed" not in detail


def test_a_status_that_cannot_be_written_does_not_roll_back_a_healthy_update(tmp_path: Path) -> None:
    """Under errtrace a failure inside write_status reaches the trap; the write that records a healthy
    outcome must not undo it. The smoke check passes and takes the status directory with it."""
    tree, before, after = _tree(tmp_path, "the-new-version")
    (tree / "scripts").mkdir()
    (tree / "scripts" / "smoke_check.sh").write_text("rm -rf backend/data\n", encoding="utf-8")

    proc, calls = _run(tmp_path, tree, before, _block(SMOKE_STEP, "fi"))

    assert proc.returncode == 0, proc.stderr
    assert "[update] Done — healthy." in proc.stdout
    assert "REACHED-THE-END" in proc.stdout
    assert BANNER not in proc.stdout
    assert _git("rev-parse", "HEAD", cwd=tree) == after, "the healthy update stays"
    assert not calls
