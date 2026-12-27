"""#1362 — apply_update.sh stops before anything moves when the install is on a named branch, a
detached HEAD, a dirty main, or a main holding commits origin/main does not.

The backend unit refuses to start from a named branch other than main (`scripts.check_live_branch`,
its ExecStartPre). The updater used to pull that branch, migrate the database to its schema and
only then restart into the refusal. These tests run the REAL brake block of apply_update.sh —
extracted by its own fences, with `write_status` and `json_escape` from the script itself —
against a sandbox tree carrying its own copy of the brake, and read the exit code, the status file
and whether the line after the block was reached.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
APPLY_UPDATE = REPO_ROOT / "scripts" / "apply_update.sh"
BRAKE = REPO_ROOT / "backend" / "scripts" / "check_live_branch.py"

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")


def _block(start_marker: str, end_line: str) -> str:
    """The lines of apply_update.sh from the line holding `start_marker` to the next line equal to `end_line`."""
    lines = APPLY_UPDATE.read_text(encoding="utf-8").splitlines()
    start = next(i for i, line in enumerate(lines) if start_marker in line)
    end = next(i for i in range(start + 1, len(lines)) if lines[i] == end_line)
    return "\n".join(lines[start : end + 1]) + "\n"


def _git(*args: str, cwd: Path) -> None:
    env = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_TERMINAL_PROMPT": "0"}
    subprocess.run(["git", *args], cwd=cwd, env=env, check=True, capture_output=True, text=True)


def _tree(tmp_path: Path, *, venv: bool = True) -> Path:
    """A git tree on `main` with the brake at backend/scripts and a venv python beside it."""
    tree = tmp_path / "install"
    (tree / "backend" / "scripts").mkdir(parents=True)
    (tree / "backend" / "data").mkdir()
    shutil.copy(BRAKE, tree / "backend" / "scripts" / "check_live_branch.py")
    (tree / "backend" / "scripts" / "__init__.py").write_text("", encoding="utf-8")
    if venv:
        (tree / "backend" / ".venv" / "bin").mkdir(parents=True)
        (tree / "backend" / ".venv" / "bin" / "python").symlink_to(sys.executable)
    _git("init", "-q", cwd=tree)
    _git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "seed", cwd=tree)
    _git("branch", "-M", "main", cwd=tree)
    return tree


def _run(tree: Path) -> subprocess.CompletedProcess[str]:
    script = (
        "set -euo pipefail\n"
        f'REPO_ROOT="{tree}"\n'
        f'cd "{tree}"\n'
        'PREV_COMMIT="abc"\n'
        'STAMP="20260925T000000Z"\n'
        'UPDATE_STATUS_FILE="$REPO_ROOT/backend/data/update_status.json"\n'
        'CURRENT_STAGE="starting"\n'
        + _block("json_escape() {", "}")
        + _block("write_status() {", "}")
        + _block("# THE BRANCH BRAKE, BEFORE ANYTHING MOVES (#1362)", "fi")
        + 'echo "REACHED-THE-PULL"\n'
    )
    return subprocess.run(["bash", "-c", script], cwd=tree, capture_output=True, text=True)


def test_a_named_branch_stops_the_update_before_the_pull(tmp_path: Path) -> None:
    tree = _tree(tmp_path)
    _git("switch", "-q", "-c", "feature", cwd=tree)
    proc = _run(tree)
    assert proc.returncode == 1, proc.stderr
    assert "REACHED-THE-PULL" not in proc.stdout
    assert "'feature', not main" in proc.stderr, "the brake names the branch"
    status = json.loads((tree / "backend" / "data" / "update_status.json").read_text(encoding="utf-8"))
    assert status["status"] == "failed"
    assert status["stage"] == "branch_brake"
    assert "nothing was pulled, migrated or restarted" in status["detail"]


def test_main_goes_on_to_the_pull(tmp_path: Path) -> None:
    proc = _run(_tree(tmp_path))
    assert proc.returncode == 0, proc.stderr
    assert "REACHED-THE-PULL" in proc.stdout


def test_a_detached_head_stops_the_update_before_the_pull(tmp_path: Path) -> None:
    """A release tag, one checked-out commit. The unit no longer starts from it (#1362, the owner's
    decision of 27 September 2026), so an update that pulled and migrated here would restart into
    the refusal — the migration the rollback cannot take back. It stops first, as for a branch."""
    tree = _tree(tmp_path)
    _git("checkout", "-q", "--detach", cwd=tree)
    proc = _run(tree)
    assert proc.returncode == 1, proc.stderr
    assert "REACHED-THE-PULL" not in proc.stdout
    assert "detached HEAD" in proc.stderr
    status = json.loads((tree / "backend" / "data" / "update_status.json").read_text(encoding="utf-8"))
    assert status["stage"] == "branch_brake"
    assert "nothing was pulled, migrated or restarted" in status["detail"]


def test_a_dirty_main_stops_the_update_before_the_pull(tmp_path: Path) -> None:
    tree = _tree(tmp_path)
    (tree / "tracked.txt").write_text("one\n", encoding="utf-8")
    _git("add", "tracked.txt", cwd=tree)
    _git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "tracked", cwd=tree)
    (tree / "tracked.txt").write_text("two, and longer\n", encoding="utf-8")
    proc = _run(tree)
    assert proc.returncode == 1, proc.stderr
    assert "REACHED-THE-PULL" not in proc.stdout
    assert "uncommitted changes" in proc.stderr


def test_a_main_behind_origin_goes_on_to_the_pull(tmp_path: Path) -> None:
    """The update exists to pull what origin/main has and main does not: behind is its ordinary
    state, and the brake lets it through."""
    tree = _tree(tmp_path)
    old = subprocess.run(["git", "rev-parse", "HEAD"], cwd=tree, capture_output=True, text=True).stdout.strip()
    _git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "newer", cwd=tree)
    _git("update-ref", "refs/remotes/origin/main", "HEAD", cwd=tree)
    _git("reset", "-q", "--hard", old, cwd=tree)
    proc = _run(tree)
    assert proc.returncode == 0, proc.stderr
    assert "REACHED-THE-PULL" in proc.stdout


def test_a_tree_without_its_venv_is_not_braked_here(tmp_path: Path) -> None:
    """The brake's own rule for a tree it cannot read: it does not take the update down."""
    tree = _tree(tmp_path, venv=False)
    _git("switch", "-q", "-c", "feature", cwd=tree)
    proc = _run(tree)
    assert proc.returncode == 0, proc.stderr
    assert "REACHED-THE-PULL" in proc.stdout
