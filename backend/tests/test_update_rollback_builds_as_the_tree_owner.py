"""A rollback after a legacy run's hardening step builds as the tree's owner (#2238, item 3).

A legacy install's first update runs as root, and its hardening step gives the tree to the service
user. Since #2220 the rollback's git runs as that owner; its `uv sync`, `npm ci` and `npm run build`
(and the `uv run` that reads the schema the failure left) still ran as root, and left root-owned
files in the venv, node_modules and the build that the service user's next update could not
replace. These run the REAL `recover_to_previous` through the harness of
test_update_git_after_the_hardening_step.py, with `uv` and `npm` stand-ins that write down who ran
them: after the hardening step the service user (`nobody` here) with the update's own HOME, before
it root, whose tree it still is.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.test_update_recovers_inside_a_function import SMOKE_STEP, _line, _tree
from tests.test_update_stops_on_a_branch import APPLY_UPDATE, _block

NOBODY = 65534
OWNER_BLOCK = "# AFTER THAT STEP ROOT'S GIT RUNS AS THE TREE'S OWNER (#2220)."
pytestmark = [
    pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed"),
    pytest.mark.skipif(os.geteuid() != 0, reason="only root runs the legacy update and can give a tree away"),
    pytest.mark.skipif(shutil.which("runuser") is None, reason="needs runuser"),
]


@pytest.fixture
def world() -> Iterator[Path]:
    """A folder `nobody` can walk."""
    root = Path(tempfile.mkdtemp(prefix="balance-rollback-"))
    try:
        root.chmod(0o755)
        yield root
    finally:
        shutil.rmtree(root, ignore_errors=True)


def _stub(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/bash\n" + body, encoding="utf-8")
    path.chmod(0o755)


def _rollback(world: Path, *, hardened: bool) -> tuple[subprocess.CompletedProcess[str], Path, list[str]]:
    """A legacy root update whose smoke check fails, past its hardening step or before it; returns
    the run, the tree and every `uv`/`npm` call as `<uid> <HOME> <tool> <args>`."""
    tree, before, _after = _tree(world, "the-new-version")
    (tree / "scripts").mkdir()
    (tree / "scripts" / "smoke_check.sh").write_text("exit 1\n", encoding="utf-8")
    for folder in ("frontend", "landing", "backend/data/backups/pre-update"):
        (tree / folder).mkdir(parents=True, exist_ok=True)
    calls = world / "calls.log"
    calls.write_text("", encoding="utf-8")
    calls.chmod(0o666)
    stubs = world / "stubs"
    record = f'echo "$(/usr/bin/id -u) $HOME $(basename "$0") $*" >> "{calls}"\n'
    _stub(stubs / "uv", record)
    _stub(stubs / "npm", record)
    _stub(stubs / "id", f'[ "$*" = "-u balance" ] && {{ echo {NOBODY}; exit 0; }}\nexec /usr/bin/id "$@"\n')
    _stub(stubs / "runuser", '[ "$1" = -u ] && [ "$2" = balance ] && [ "$3" = -- ] || exit 2\nshift 3\n'
                             f'exec "{shutil.which("runuser")}" -u nobody -- "$@"\n')
    script = (
        _line("set -")
        + _line("SERVICE_USER=")
        + f'REPO_ROOT="{tree}"\ncd "{tree}"\nPREV_COMMIT="{before}"\nSTAMP="20261011T000000Z"\n'
        + 'UPDATE_STATUS_FILE="$REPO_ROOT/backend/data/update_status.json"\nCURRENT_STAGE="harden"\n'
        + "FRONTEND_BUILT_FORWARD=1\nFRONTEND_ROUTE=source\nLANDING_ROUTE=source\n"
        + 'PREBUILT_ROLLBACK_DIR="$REPO_ROOT/frontend/.next/standalone.before-update"\n'
        + 'LANDING_ROLLBACK_DIR="$REPO_ROOT/landing/dist.before-update"\n'
        + 'PRE_UPDATE_DIR="$REPO_ROOT/backend/data/backups/pre-update"\nRESTORE_POINT="$PRE_UPDATE_DIR/copy.db"\n'
        + 'DB_PATH="$REPO_ROOT/backend/data/balance.db"\n'
        + 'restart_services() { echo "RESTARTED"; }\nrestore_units() { :; }\nensure_playwright_browser() { :; }\n'
        + _block("json_escape() {", "}")
        + _block("write_status() {", "}")
        + _block("step_done() {", "}")
        + _block("update_step() {", "}")
        + _block("recover_to_previous() {", "}")
        + _block("on_error() {", "}")
        + _line("trap 'on_error")
        # The hardening step's do_chown: the whole tree, .git included, is the service user's.
        + (f'chown -R {NOBODY}:{NOBODY} "$REPO_ROOT"\n' + _block(OWNER_BLOCK, "fi") if hardened else "")
        + _block(SMOKE_STEP, "fi")
    )
    env = {"PATH": f"{stubs}:/usr/local/bin:/usr/bin:/bin", "HOME": str(world), "LANG": "C.UTF-8",
           "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0"}
    proc = subprocess.run(["bash", "-c", script], cwd=tree, env=env, capture_output=True, text=True, timeout=120)
    return proc, tree, calls.read_text(encoding="utf-8").splitlines()


def _expected(uid: int, home: Path) -> list[str]:
    return [
        f"{uid} {home} uv sync --frozen",
        f"{uid} {home} npm ci --prefer-offline",
        f"{uid} {home} npm run build",
        f"{uid} {home} npm ci --prefer-offline",
        f"{uid} {home} npm run build",
        f"{uid} {home} uv run python -c " + _schema_read(),
    ]


def _schema_read() -> str:
    """The rollback's own `uv run python -c '…'` program, as the stand-in prints its arguments."""
    line = next(line for line in APPLY_UPDATE.read_text(encoding="utf-8").splitlines() if "uv run python -c 'import sqlite3" in line)
    return line.split("python -c '", 1)[1].split("' \"$DB_PATH\"", 1)[0] + " {db}"


def test_after_the_hardening_step_the_rollback_installs_and_builds_as_the_service_user(world: Path) -> None:
    proc, tree, calls = _rollback(world, hardened=True)

    assert proc.returncode == 1 and "RESTARTED" in proc.stdout, proc.stdout + proc.stderr
    db = tree / "backend" / "data" / "balance.db"
    assert calls == [c.replace("{db}", str(db)) for c in _expected(NOBODY, tree)], proc.stderr
    assert "recovery steps that failed" not in (tree / "backend" / "data" / "update_status.json").read_text(encoding="utf-8")


def test_before_the_hardening_step_the_rollback_builds_as_root_whose_tree_it_is(world: Path) -> None:
    """No hardening step ran: AS_TREE_OWNER was never set, and root still owns the tree."""
    proc, tree, calls = _rollback(world, hardened=False)

    assert proc.returncode == 1 and "RESTARTED" in proc.stdout, proc.stdout + proc.stderr
    db = tree / "backend" / "data" / "balance.db"
    assert calls == [c.replace("{db}", str(db)) for c in _expected(0, world)], proc.stderr
