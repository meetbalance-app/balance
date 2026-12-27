"""#1847 — apply_update.sh stops before the pull and the migration when its pre-update snapshot fails.

The exact-money migration changes how every amount is stored, and the snapshot taken just before
the update is the way back from a migration that went wrong. A failed snapshot used to print a
warning and go on to pull and migrate. These tests run the REAL snapshot block of apply_update.sh,
with `write_status` and `json_escape` from the script itself, against a sandbox tree whose `uv`
is a stub, and read the exit code, the status file and whether the line after the block was reached.
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
APPLY_UPDATE = REPO_ROOT / "scripts" / "apply_update.sh"
STAMP = "20260930T000000Z"


def _block(start_marker: str, end_line: str) -> str:
    """The lines of apply_update.sh from the line holding `start_marker` to the next line equal to `end_line`."""
    lines = APPLY_UPDATE.read_text(encoding="utf-8").splitlines()
    start = next(i for i, line in enumerate(lines) if start_marker in line)
    end = next(i for i in range(start + 1, len(lines)) if lines[i] == end_line)
    return "\n".join(lines[start : end + 1]) + "\n"


def _run(tmp_path: Path, *, backup_works: bool) -> tuple[subprocess.CompletedProcess[str], Path]:
    tree = tmp_path / "install"
    (tree / "backend" / "data").mkdir(parents=True)
    with sqlite3.connect(tree / "backend" / "data" / "balance.db") as conn:
        conn.execute("CREATE TABLE ledger (amount REAL)")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    uv = bin_dir / "uv"
    # The updater calls `uv run python - <stamp>`: here that is this interpreter, or a failure.
    body = f'shift 2\nexec "{sys.executable}" "$@"\n' if backup_works else "echo 'disk full' >&2\nexit 1\n"
    uv.write_text("#!/bin/sh\n" + body, encoding="utf-8")
    uv.chmod(0o755)
    # The block finds the database through this helper (#1930), as the tree's own copy.
    (tree / "scripts").mkdir()
    shutil.copy(REPO_ROOT / "scripts" / "database_path.sh", tree / "scripts" / "database_path.sh")
    env = {k: v for k, v in os.environ.items() if k not in ("DATABASE_URL", "BALANCE_DATA_DIR")}
    script = (
        "set -Eeuo pipefail\n"
        f'REPO_ROOT="{tree}"\n'
        f'cd "{tree}"\n'
        'PREV_COMMIT="abc"\n'
        f'STAMP="{STAMP}"\n'
        'UPDATE_STATUS_FILE="$REPO_ROOT/backend/data/update_status.json"\n'
        'CURRENT_STAGE="starting"\n'
        + _block("json_escape() {", "}")
        + _block("write_status() {", "}")
        + _block("# Consistent pre-update database snapshot", "fi")
        + 'echo "REACHED-THE-PULL"\n'
    )
    proc = subprocess.run(
        ["bash", "-c", script],
        cwd=tree,
        env={**env, "PATH": f"{bin_dir}:{os.environ['PATH']}"},
        capture_output=True,
        text=True,
        timeout=60,
    )
    return proc, tree


def test_a_failed_snapshot_stops_the_update_before_the_pull(tmp_path: Path) -> None:
    proc, tree = _run(tmp_path, backup_works=False)

    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "REACHED-THE-PULL" not in proc.stdout
    assert "backup failed, so nothing was pulled or migrated" in proc.stderr
    status = json.loads((tree / "backend" / "data" / "update_status.json").read_text(encoding="utf-8"))
    assert status["status"] == "failed"
    assert status["stage"] == "backup"
    assert "nothing was pulled, migrated or restarted" in status["detail"]


def test_a_snapshot_that_works_goes_on_to_the_pull(tmp_path: Path) -> None:
    proc, tree = _run(tmp_path, backup_works=True)

    assert proc.returncode == 0, proc.stderr
    assert "REACHED-THE-PULL" in proc.stdout
    assert len(list((tree / "backend" / "data" / "backups" / "pre-update").glob(f"balance_{STAMP}*.db"))) == 1
