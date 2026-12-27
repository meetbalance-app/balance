"""A rollback past a legacy run's hardening step writes in the tree only as its owner (#2262, item 1).

A legacy install's first update runs as root, and its hardening step gives the tree to the service
user; since #2238 the rollback's git, installs and builds run as that owner. Three writes did not:
the status file (`write_status`: root's file in that user's data folder, and root's `chmod` after
the move followed a link the user could put in its place), the record of the database copy
(`last-failed-update`, root's redirect followed such a link too) and the PDF renderer's browser
(`ensure_playwright_browser` ran the tree's own helper as root and left root's browser behind). On
the release route the bundle and the landing page were put back by root's `rm -rf` and `mv`.

These run the REAL `write_status`, `ensure_playwright_browser`, `recover_to_previous` and the step
that sets `AS_TREE_OWNER`, through the harness of test_update_rollback_builds_as_the_tree_owner.py,
without root: the test's own user stands in for root and for the service user. The folders those
writes land in are closed to it (0555), and the `runuser` stand-in, the one way the update runs a
command as the tree's owner, opens them for that command alone. A write the update makes as itself
then fails, where root's would have left a root-owned file, and the rollback says which step
failed.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.test_update_recovers_inside_a_function import SMOKE_STEP, _line, _tree
from tests.test_update_stops_on_a_branch import _block

OWNER_BLOCK = "# AFTER THAT STEP ROOT'S GIT RUNS AS THE TREE'S OWNER (#2220)."
pytestmark = [
    pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed"),
    pytest.mark.skipif(os.geteuid() == 0, reason="root writes through a closed folder; this stands in for root"),
]
CLOSED = ("backend/data", "backend/data/backups/pre-update", "frontend", "frontend/.next", "landing")


def _stub(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/bash\n" + body, encoding="utf-8")
    path.chmod(0o755)


def _rollback(tmp_path: Path, route: str) -> tuple[subprocess.CompletedProcess[str], Path, list[str]]:
    """A legacy root update past its hardening step whose smoke check fails, on the frontend and
    landing route `route`; returns the run, the tree and every command run as the tree's owner."""
    tree, before, _after = _tree(tmp_path, "the-new-version")
    _stub(tree / "scripts" / "smoke_check.sh", "exit 1\n")
    _stub(tree / "scripts" / "install_pdf_renderer_deps.sh",
          'mkdir -p "$PLAYWRIGHT_BROWSERS_PATH/chromium-1" && touch "$PLAYWRIGHT_BROWSERS_PATH/chromium-1/chrome"\n')
    for folder in CLOSED:
        (tree / folder).mkdir(parents=True, exist_ok=True)
    if route == "release":
        for kept in ("frontend/.next/standalone.before-update", "landing/dist.before-update"):
            (tree / kept).mkdir()
            (tree / kept / "previous").write_text("the previous release\n", encoding="utf-8")
        for served in ("frontend/.next/standalone", "landing/dist"):
            (tree / served).mkdir()
            (tree / served / "new").write_text("the new release\n", encoding="utf-8")
    calls = tmp_path / "owner-calls.log"
    calls.write_text("", encoding="utf-8")
    closed = ":".join(str(tree / folder) for folder in CLOSED)
    stubs = tmp_path / "stubs"
    _stub(stubs / "uv", "exit 0\n")
    _stub(stubs / "npm", "exit 0\n")
    # The only way the update runs a command as the tree's owner: the closed folders open for it.
    _stub(stubs / "runuser",
          '[ "$1" = -u ] && [ "$2" = balance ] && [ "$3" = -- ] || exit 2\nshift 3\n'
          f'echo "$*" >> "{calls}"\n'
          f'IFS=: read -ra closed <<<"{closed}"\n'
          'chmod u+w "${closed[@]}"\n"$@"\nrc=$?\nchmod u-w "${closed[@]}"\nexit "$rc"\n')
    script = (
        _line("set -")
        + _line("SERVICE_USER=")
        + f'REPO_ROOT="{tree}"\ncd "{tree}"\nPREV_COMMIT="{before}"\nSTAMP="20261011T000000Z"\n'
        + 'UPDATE_STATUS_FILE="$REPO_ROOT/backend/data/update_status.json"\nCURRENT_STAGE="harden"\n'
        + f"FRONTEND_BUILT_FORWARD=1\nFRONTEND_ROUTE={route}\nLANDING_ROUTE={route}\n"
        + 'PREBUILT_ROLLBACK_DIR="$REPO_ROOT/frontend/.next/standalone.before-update"\n'
        + 'LANDING_ROLLBACK_DIR="$REPO_ROOT/landing/dist.before-update"\n'
        + 'PRE_UPDATE_DIR="$REPO_ROOT/backend/data/backups/pre-update"\nRESTORE_POINT="$PRE_UPDATE_DIR/copy.db"\n'
        + 'DB_PATH="$REPO_ROOT/backend/data/balance.db"\n'
        + 'restart_services() { echo "RESTARTED"; }\nrestore_units() { :; }\n'
        + _block("json_escape() {", "}")
        + _block("write_status() {", "}")
        + _block("step_done() {", "}")
        + _block("update_step() {", "}")
        + _block("ensure_playwright_browser() {", "}")
        + _block("recover_to_previous() {", "}")
        + _block("on_error() {", "}")
        + _line("trap 'on_error")
        # Root's run past the hardening step: root asks, and the service user owns .git.
        + 'id() { if [ "$*" = "-u" ]; then echo 0; elif [ "$*" = "-u balance" ]; then command id -u; else command id "$@"; fi; }\n'
        + f'chmod a-w {" ".join(repr(str(tree / folder)) for folder in CLOSED)}\n'
        + _block(OWNER_BLOCK, "fi")
        + _block(SMOKE_STEP, "fi")
    )
    env = {"PATH": f"{stubs}:/usr/local/bin:/usr/bin:/bin", "HOME": str(tmp_path), "LANG": "C.UTF-8",
           "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0"}
    try:
        proc = subprocess.run(["bash", "-c", script], cwd=tree, env=env, capture_output=True, text=True, timeout=120)
    finally:
        for folder in CLOSED:
            (tree / folder).chmod(0o755)
    return proc, tree, calls.read_text(encoding="utf-8").splitlines()


@pytest.mark.parametrize("route", ["source", "release"])
def test_the_rollback_writes_its_status_record_and_browser_as_the_tree_owner(tmp_path: Path, route: str) -> None:
    proc, tree, calls = _rollback(tmp_path, route)
    output = proc.stdout + proc.stderr

    assert proc.returncode == 1 and "RESTARTED" in proc.stdout, output
    assert "could not" not in output, output
    assert "recovery steps that failed" not in output, output
    status = (tree / "backend" / "data" / "update_status.json").read_text(encoding="utf-8")
    assert '"stage":"rolled-back"' in status and '"status":"failed"' in status, status
    record = (tree / "backend" / "data" / "backups" / "pre-update" / "last-failed-update").read_text(encoding="utf-8")
    assert record.splitlines()[0] == str(tree / "backend" / "data" / "backups" / "pre-update" / "copy.db")
    assert (tree / "frontend" / ".playwright-browsers" / "chromium-1" / "chrome").is_file(), output
    assert any("install_pdf_renderer_deps.sh" in call for call in calls), calls
    assert sum("update_status" in call for call in calls) >= 2, calls
    assert any("last-failed-update" in call for call in calls), calls
    if route == "release":
        assert (tree / "frontend" / ".next" / "standalone" / "previous").is_file(), output
        assert (tree / "landing" / "dist" / "previous").is_file(), output
