"""The preflight's schema stage never advises migrating the live database (#1596).

`alembic: live DB at head` fails on every branch that adds a migration: the live database is on
main's schema and the branch has a newer head. Its advice was `cd backend && uv run alembic
upgrade head`, and in a checkout the live service runs from that migrates the real ledger, to a
revision main does not know. The advice now upgrades a copy in a temporary directory.

This runs the REAL stage body, cut from `scripts/release_preflight.sh` by its own quotes, in a
sandbox holding a database file and a stub `uv` that answers `alembic current` like a database
one revision behind, or at head. Without the change the advice names no copy, and its upgrade
goes to whatever the configured DATABASE_URL points at.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
PREFLIGHT = REPO_ROOT / "scripts" / "release_preflight.sh"
STAGE = "run_stage \"alembic: live DB at head\" bash -c '"


def _stage_body() -> str:
    """The script the stage hands to `bash -c`: the lines between its opening and closing quote."""
    lines = PREFLIGHT.read_text(encoding="utf-8").splitlines()
    start = lines.index(STAGE)
    end = lines.index("'", start + 1)
    return "\n".join(lines[start + 1 : end]) + "\n"


def _run(tmp_path: Path, current: str, status: int = 0) -> subprocess.CompletedProcess[str]:
    tree = tmp_path / "tree"
    (tree / "backend" / "data").mkdir(parents=True)
    (tree / "backend" / "data" / "balance.db").write_bytes(b"")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    uv = bin_dir / "uv"
    uv.write_text(f"#!/bin/sh\nprintf '%s\\n' '{current}'\nexit {status}\n", encoding="utf-8")
    uv.chmod(0o755)
    return subprocess.run(
        ["bash", "-c", _stage_body()],
        cwd=tree,
        env={**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}"},
        capture_output=True,
        text=True,
        timeout=30,
    )


def test_the_advice_upgrades_a_copy_and_never_the_live_database(tmp_path: Path) -> None:
    proc = _run(tmp_path, "abc123def456")

    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "migration drift" in proc.stdout
    assert "backend/data" not in proc.stdout
    assert 'T="$(mktemp -d)"' in proc.stdout, "the advice makes a temporary directory"
    upgrades = [line for line in proc.stdout.splitlines() if "alembic upgrade" in line]
    assert upgrades, "the advice says how to try the migration"
    for line in upgrades:
        assert 'DATABASE_URL="sqlite+aiosqlite:///$T/balance.db"' in line, line


def test_a_database_at_head_passes(tmp_path: Path) -> None:
    proc = _run(tmp_path, "abc123def456 (head)")

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "head" in proc.stdout


def test_a_failing_alembic_current_fails_the_stage(tmp_path: Path) -> None:
    """`alembic current` that cannot run says nothing about the schema (#1973): the stage printed
    "DB at <empty> (head ✓)" and passed."""
    proc = _run(tmp_path, "", status=1)

    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "✓" not in proc.stdout, proc.stdout
    assert "alembic current" in proc.stdout, "it says which command shows why"


def test_an_empty_revision_fails_the_stage(tmp_path: Path) -> None:
    """A database with no revision stamped is not at head either."""
    proc = _run(tmp_path, "")

    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "✓" not in proc.stdout, proc.stdout
