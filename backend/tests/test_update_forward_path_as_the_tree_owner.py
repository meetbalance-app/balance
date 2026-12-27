"""Root's update past a legacy run's hardening step runs its forward path as the tree's owner (#2735).

The hardening step gives a legacy install's tree to the service user. Root's update then still ran
that user's `scripts/smoke_check.sh` (a file the user could rewrite between the hand-over and the
smoke step), removed `backend/storage/` and `backend/certs/` with its own `rm -rf`, and, after a
healthy smoke check, removed the two rollback copies and `last-failed-update` as root. Each now runs
as the tree's owner, with no root fallback.

These run the REAL step that sets `AS_TREE_OWNER`, the real smoke step and the real
`cleanup_legacy_write_targets`, without root: the test's own user stands in for root and for the
service user. The folders those commands write in are closed to it (0555), and the `runuser`
stand-in, the one way the update runs a command as the tree's owner, opens them for that command
alone. A command the update runs as itself then fails where root's would have succeeded.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.test_apply_update_legacy_attachments import _database
from tests.test_apply_update_legacy_attachments import _function as _cleanup_function
from tests.test_apply_update_legacy_attachments import _tree as _legacy_tree
from tests.test_update_recovers_inside_a_function import SMOKE_STEP, _line, _tree
from tests.test_update_stops_on_a_branch import _block

OWNER_BLOCK = "# AFTER THAT STEP ROOT'S GIT RUNS AS THE TREE'S OWNER (#2220)."
pytestmark = [
    pytest.mark.skipif(shutil.which("git") is None or shutil.which("setsid") is None, reason="needs git and setsid"),
    pytest.mark.skipif(os.geteuid() == 0, reason="root writes through a closed folder; this stands in for root"),
]
# Root's run past the hardening step: root asks, and the service user owns .git.
ROOT_PAST_THE_STEP = (
    'id() { if [ "$*" = "-u" ]; then echo 0; elif [ "$*" = "-u balance" ]; then command id -u; '
    'else command id "$@"; fi; }\n'
)


def _stub(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/bash\n" + body, encoding="utf-8")
    path.chmod(0o755)


def _runuser(stubs: Path, calls: Path, closed: list[Path]) -> None:
    """The `runuser` stand-in: any user's command runs as the caller and is noted; only the tree's
    owner, balance, gets the closed folders opened for it."""
    folders = ":".join(str(folder) for folder in closed)
    _stub(
        stubs / "runuser",
        '[ "$1" = -u ] && [ "$3" = -- ] || exit 2\nuser="$2"\nshift 3\n'
        f'echo "$user $*" >> "{calls}"\n'
        f'IFS=: read -ra closed <<<"{folders}"\n'
        '[ "$user" = balance ] && chmod u+w "${closed[@]}"\n"$@"\nrc=$?\n'
        '[ "$user" = balance ] && chmod u-w "${closed[@]}"\nexit "$rc"\n',
    )


def _run(script: str, tmp_path: Path, stubs: Path, closed: list[Path]) -> subprocess.CompletedProcess[str]:
    env = {"PATH": f"{stubs}:/usr/local/bin:/usr/bin:/bin", "HOME": str(tmp_path), "LANG": "C.UTF-8",
           "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0"}
    for folder in closed:
        folder.chmod(0o555)
    try:
        return subprocess.run(["bash", "-c", script], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=120)
    finally:
        for folder in closed:
            folder.chmod(0o755)


def _unused_old_tree(tmp_path: Path) -> Path:
    """An old backend/storage/ no row points at, beside a key under data/: the clean-up removes it."""
    (tmp_path / "install").mkdir()
    tree = _legacy_tree(tmp_path / "install", "")
    _database(tree / "backend" / "data" / "balance.db", 0)
    (tree / "backend" / "data" / "certs").mkdir()
    (tree / "backend" / "data" / "certs" / "balance.pem").write_bytes(b"key")
    return tree


def _cleanup_script(tree: Path) -> str:
    """The clean-up after root's run passed the hardening step, DB_PATH by the script's own rule."""
    return (
        "set -Eeuo pipefail\nSERVICE_USER=balance\n"
        + f'REPO_ROOT="{tree}"\ncd "{tree}"\n'
        + 'DB_PATH="$(bash "$REPO_ROOT/scripts/database_path.sh")"\n'
        + ROOT_PAST_THE_STEP
        + _block(OWNER_BLOCK, "fi")
        + "".join(_cleanup_function(name) for name in ("env_value", "used_file_inodes", "shared_inodes", "mounts_below"))
        + _cleanup_function("cleanup_legacy_write_targets")
        + "cleanup_legacy_write_targets\n"
    )


def test_a_healthy_update_smoke_checks_and_tidies_up_as_the_tree_owner(tmp_path: Path) -> None:
    tree, before, _after = _tree(tmp_path, "the-new-version")
    # The smoke check writes into a closed folder: only the owner's command can, so a smoke check
    # root runs itself fails, and the update rolls back.
    _stub(tree / "scripts" / "smoke_check.sh",
          'here="$(cd "$(dirname "$0")/.." && pwd)"\n'
          'echo "$HOME" > "$here/backend/data/smoke-ran" || exit 1\n'
          'echo SMOKE-OUT\necho SMOKE-ERR >&2\nexit 0\n')
    pre_update = tree / "backend" / "data" / "backups" / "pre-update"
    pre_update.mkdir(parents=True)
    (pre_update / "last-failed-update").write_text("an earlier copy\n", encoding="utf-8")
    for kept in ("frontend/.next/standalone.before-update", "landing/dist.before-update"):
        (tree / kept).mkdir(parents=True)
        (tree / kept / "previous").write_text("the previous release\n", encoding="utf-8")
    closed = [tree / "backend" / "data", pre_update, tree / "frontend" / ".next", tree / "landing"]
    calls = tmp_path / "owner-calls.log"
    calls.write_text("", encoding="utf-8")
    stubs = tmp_path / "stubs"
    _runuser(stubs, calls, closed)
    script = (
        _line("set -")
        + _line("SERVICE_USER=")
        + f'REPO_ROOT="{tree}"\ncd "{tree}"\nPREV_COMMIT="{before}"\n'
        + 'UPDATE_STATUS_FILE="$REPO_ROOT/backend/data/update_status.json"\nCURRENT_STAGE="smoke"\n'
        + "FRONTEND_BUILT_FORWARD=1\nFRONTEND_ROUTE=release\nLANDING_ROUTE=release\n"
        + 'PREBUILT_ROLLBACK_DIR="$REPO_ROOT/frontend/.next/standalone.before-update"\n'
        + 'LANDING_ROLLBACK_DIR="$REPO_ROOT/landing/dist.before-update"\n'
        + 'restart_services() { :; }\nrestore_units() { :; }\nensure_playwright_browser() { :; }\n'
        + 'recover_to_previous() { echo "ROLLED BACK: $1"; }\n'
        + _block("json_escape() {", "}")
        + _block("write_status() {", "}")
        + _block("step_done() {", "}")
        + _block("update_step() {", "}")
        + ROOT_PAST_THE_STEP
        + _block(OWNER_BLOCK, "fi")
        + _block(SMOKE_STEP, "fi")
    )

    proc = _run(script, tmp_path, stubs, closed)
    output = proc.stdout + proc.stderr

    assert proc.returncode == 0 and "Done — healthy." in proc.stdout, output
    assert "ROLLED BACK" not in output, output
    assert (tree / "backend" / "data" / "smoke-ran").read_text(encoding="utf-8").strip() == str(tree), output
    # Its output is shown after it ends, each line on its own stream (#2736).
    assert "SMOKE-OUT" in proc.stdout and "SMOKE-ERR" in proc.stderr, output
    assert not (tree / "frontend" / ".next" / "standalone.before-update").exists(), output
    assert not (tree / "landing" / "dist.before-update").exists(), output
    assert not (pre_update / "last-failed-update").exists(), output
    owner_calls = calls.read_text(encoding="utf-8").splitlines()
    assert any(call.startswith("balance ") and "smoke_check.sh" in call for call in owner_calls), owner_calls
    assert any(call.startswith("balance rm -rf ") and "standalone.before-update" in call for call in owner_calls), owner_calls
    assert any(call.startswith("balance rm -f ") and "last-failed-update" in call for call in owner_calls), owner_calls


def test_a_smoke_check_the_owners_command_cannot_run_rolls_back_and_root_never_runs_it(tmp_path: Path) -> None:
    """Fail closed: a `runuser` that fails is a failed smoke check, not root's own run of the file."""
    tree, before, _after = _tree(tmp_path, "the-new-version")
    ran = tmp_path / "smoke-ran-as-root"
    _stub(tree / "scripts" / "smoke_check.sh", f'touch "{ran}"\nexit 0\n')
    stubs = tmp_path / "stubs"
    _stub(stubs / "runuser", "exit 1\n")
    script = (
        _line("set -")
        + _line("SERVICE_USER=")
        + f'REPO_ROOT="{tree}"\ncd "{tree}"\nPREV_COMMIT="{before}"\n'
        + 'write_status() { :; }\nstep_done() { :; }\nupdate_step() { :; }\n'
        + 'recover_to_previous() { echo "ROLLED BACK: $1"; }\n'
        + ROOT_PAST_THE_STEP
        + _block(OWNER_BLOCK, "fi")
        + _block(SMOKE_STEP, "fi")
    )

    proc = _run(script, tmp_path, stubs, [])

    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "ROLLED BACK: smoke check failed" in proc.stdout, proc.stdout + proc.stderr
    assert not ran.exists(), "root ran the smoke check itself"


@pytest.mark.parametrize("old", ["storage", "certs"])
def test_the_old_directories_are_removed_as_the_tree_owner(tmp_path: Path, old: str) -> None:
    tree = _unused_old_tree(tmp_path)
    if old == "certs":
        shutil.rmtree(tree / "backend" / "storage")
        (tree / "backend" / ".env").write_text(
            f"ENABLE_BANKING_CERT_PATH={tree}/backend/data/certs/balance.pem\n", encoding="utf-8"
        )
        (tree / "backend" / "certs").mkdir()
        (tree / "backend" / "certs" / "balance.pem").write_bytes(b"old key")
    (tree / ".git").mkdir()
    # backend/ closed: only the owner's command can remove a folder in it.
    closed = [tree / "backend"]
    calls = tmp_path / "owner-calls.log"
    calls.write_text("", encoding="utf-8")
    stubs = tmp_path / "stubs"
    _runuser(stubs, calls, closed)
    script = _cleanup_script(tree)
    proc = _run(script, tmp_path, stubs, closed)
    output = proc.stdout + proc.stderr

    assert proc.returncode == 0, output
    assert f"removed backend/{old}/" in proc.stdout, output
    assert not (tree / "backend" / old).exists(), output
    owner_calls = calls.read_text(encoding="utf-8").splitlines()
    assert f"balance rm -rf {tree}/backend/{old}" in owner_calls, owner_calls


def test_a_removal_the_owners_command_cannot_make_keeps_the_tree_and_root_never_makes_it(tmp_path: Path) -> None:
    tree = _unused_old_tree(tmp_path)
    (tree / ".git").mkdir()
    stubs = tmp_path / "stubs"
    # The database owner's count still runs; the tree owner's commands all fail.
    _stub(stubs / "runuser", '[ "$2" = balance ] && exit 1\nshift 3\nexec "$@"\n')
    script = _cleanup_script(tree)

    proc = _run(script, tmp_path, stubs, [])
    output = proc.stdout + proc.stderr

    assert proc.returncode == 0, output
    assert "could not remove all of backend/storage/" in proc.stdout, output
    assert (tree / "backend" / "storage" / "attachments" / "receipt-0.pdf").is_file(), output
