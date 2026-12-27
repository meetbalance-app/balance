"""Files that hold the ledger are private from the moment they exist (#1596).

The service writes under `UMask=0077`, so what it makes is 0600 (#1352). Three writers run outside
that umask and came out 0644 under the usual one of 022: the updater takes its pre-update snapshot
in whatever process started it (the in-app button starts it in a transient unit without that
umask), `reset_manual_balances.py` writes its audit CSV, with names, IBANs and balances, from the
operator's shell, and a repair run from that shell takes its copy of the database first
(`scripts/_repair_backup.py`).

Every test sets that umask, so the result does not depend on the shell that runs the suite. The
snapshot test runs the REAL block of the updater, cut out from its own comment to the `fi` that
closes it, with `uv run python` standing in as this interpreter. Without the change each file is
0644.
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from app.core.config import get_settings
from app.services import backup_cipher
from scripts import _repair_backup, reset_manual_balances

REPO_ROOT = Path(__file__).resolve().parents[2]
APPLY_UPDATE = REPO_ROOT / "scripts" / "apply_update.sh"
STAMP = "20260926T000000Z"


def _snapshot_block() -> str:
    """The updater from its snapshot comment to the `fi` that closes that block."""
    lines = APPLY_UPDATE.read_text(encoding="utf-8").splitlines()
    start = next(
        i for i, line in enumerate(lines) if line.startswith("# Consistent pre-update database snapshot")
    )
    end = next(i for i in range(start + 1, len(lines)) if lines[i] == "fi")
    return "\n".join(lines[start : end + 1]) + "\n"


def _ledger(path: Path) -> None:
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE ledger (amount REAL)")
    con.commit()
    con.close()


def test_the_pre_update_snapshot_is_private(tmp_path: Path) -> None:
    tree = tmp_path / "install"
    (tree / "backend" / "data").mkdir(parents=True)
    _ledger(tree / "backend" / "data" / "balance.db")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    # The updater calls `uv run python - <stamp>`; here that is this interpreter.
    uv = bin_dir / "uv"
    uv.write_text(f'#!/bin/sh\nshift 2\nexec "{sys.executable}" "$@"\n', encoding="utf-8")
    uv.chmod(0o755)
    # The block finds the database through this helper (#1930), as the tree's own copy.
    (tree / "scripts").mkdir()
    shutil.copy(REPO_ROOT / "scripts" / "database_path.sh", tree / "scripts" / "database_path.sh")
    script = f'set -euo pipefail\numask 022\nREPO_ROOT="{tree}"\nSTAMP={STAMP}\n' + _snapshot_block()
    env = {k: v for k, v in os.environ.items() if k not in ("DATABASE_URL", "BALANCE_DATA_DIR")}

    proc = subprocess.run(
        ["bash", "-c", script],
        cwd=tree,
        env={**env, "PATH": f"{bin_dir}:{os.environ['PATH']}"},
        capture_output=True,
        text=True,
        timeout=60,
    )

    [snapshot] = (tree / "backend" / "data" / "backups" / "pre-update").glob(f"balance_{STAMP}*.db")
    assert proc.returncode == 0, proc.stderr
    assert snapshot.is_file(), proc.stdout + proc.stderr
    assert stat.S_IMODE(snapshot.stat().st_mode) == 0o600


def test_the_audit_csv_is_private(tmp_path: Path) -> None:
    previous = os.umask(0o022)
    try:
        out = reset_manual_balances.write_audit_csv(
            tmp_path / "logs", note="test", run_at_iso="2026-09-26T12:00:00+00:00", account_rows=[]
        )
    finally:
        os.umask(previous)

    assert out.read_text(encoding="utf-8").startswith("run_at_utc,note,account_id")
    assert stat.S_IMODE(out.stat().st_mode) == 0o600


@pytest.mark.parametrize("kind", ["a database", "not a database"])
def test_a_repair_copy_is_private(kind: str, tmp_path: Path) -> None:
    """Both ways the copy is written: SQLite's online backup, and the plain copy of a file that is
    not a database (a test's placeholder), which carried the source's mode across."""
    database = tmp_path / "balance.db"
    if kind == "a database":
        _ledger(database)
    else:
        database.write_bytes(b"placeholder")
    database.chmod(0o644)
    previous = os.umask(0o022)
    try:
        copy = _repair_backup.take_repair_backup(f"sqlite:///{database}", "test")
    finally:
        os.umask(previous)

    assert copy is not None
    assert copy.parent == tmp_path / "backups" / "manual"
    if kind == "not a database":
        # Its bytes, encrypted as every copy is since #2081.
        with backup_cipher.opened(copy, secret_key=get_settings().SECRET_KEY) as plain:
            assert plain.read_bytes() == b"placeholder"
    assert stat.S_IMODE(copy.stat().st_mode) == 0o600
