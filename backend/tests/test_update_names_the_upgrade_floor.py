"""#1997 — an update the upgrade floor refuses says why in the status the app reads.

`alembic/env.py` refuses a run that would apply a contraction to a database from before its floor
(#1320): before the first migration, with a message that says to go through an earlier release first
and that the database is unchanged. The update's status, the one thing the in-app button shows of a failed
run, said only "failed during migrate (line N, exit 255)". These tests run apply_update.sh's REAL
migrate step with its `set` line, ERR trap, `on_error`, `recover_to_previous` and `write_status`,
cut out by their own fences, and a `uv` that runs this tree's real Alembic on a database at the
revision before the newest floor (#1911's, v0.4.0); `git` and the restarts are stand-ins.
"""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from tests.alembic_template import database_at
from tests.test_update_stops_on_a_branch import APPLY_UPDATE, _block

BACKEND = Path(__file__).resolve().parents[1]
BEFORE_FLOOR = "0e946cf7605d"  # as in test_migration_drop_scenario_tables.py
MIGRATE_STEP = 'update_step "Running database migrations"'
NEXT_STEP = 'update_step "Building frontend"'

# `uv run alembic …` is this tree's Alembic on the test's database; anything else (the recovery's
# `uv sync`) does nothing.
_UV = f"""#!/usr/bin/env bash
if [ "$1" = run ] && [ "$2" = alembic ]; then
  shift 2
  cd "{BACKEND}" && exec "{sys.executable}" -m alembic "$@"
fi
exit 0
"""
_GIT = '#!/usr/bin/env bash\n[ "$1" = rev-parse ] && echo before\nexit 0\n'


def _line(prefix: str) -> str:
    lines = APPLY_UPDATE.read_text(encoding="utf-8").splitlines()
    return next(line for line in lines if line.startswith(prefix)) + "\n"


def _migrate_step() -> str:
    """apply_update.sh from the migrate step's first line up to the next step's."""
    lines = APPLY_UPDATE.read_text(encoding="utf-8").splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith(MIGRATE_STEP))
    end = next(i for i in range(start, len(lines)) if lines[i].startswith(NEXT_STEP))
    return "\n".join(lines[start:end]) + "\n"


@pytest.fixture(scope="module")
def below_the_floor(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """`alembic upgrade BEFORE_FLOOR` on an empty database: the run's template (`tests/alembic_template.py`)."""
    return database_at(tmp_path_factory.mktemp("floor") / "before-floor.db", BEFORE_FLOOR)


def _update(tmp_path: Path, db: Path) -> tuple[subprocess.CompletedProcess[str], dict[str, str]]:
    tree = tmp_path / "install"
    (tree / "backend" / "data").mkdir(parents=True)
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    for name, body in (("uv", _UV), ("git", _GIT)):
        (stubs / name).write_text(body, encoding="utf-8")
        (stubs / name).chmod(0o755)
    script = (
        _line("set -")
        + f'REPO_ROOT="{tree}"\n'
        + f'cd "{tree}"\n'
        + 'PREV_COMMIT="before"\n'
        + 'STAMP="20261004T000000Z"\n'
        + 'UPDATE_STATUS_FILE="$REPO_ROOT/backend/data/update_status.json"\n'
        + 'CURRENT_STAGE="starting"\n'
        + "FRONTEND_BUILT_FORWARD=0\n"
        + 'READ_ACCESS="the docs"\n'
        + "restart_services() { :; }\nrestore_units() { :; }\nensure_playwright_browser() { :; }\n"
        + _block("json_escape() {", "}")
        + _block("write_status() {", "}")
        + _block("step_done() {", "}")
        + _block("update_step() {", "}")
        + _block("recover_to_previous() {", "}")
        + _block("on_error() {", "}")
        + _line("trap 'on_error")
        + _migrate_step()
        + 'echo "REACHED-THE-BUILD"\n'
    )
    env = {
        **{k: v for k, v in os.environ.items() if k != "BALANCE_DATA_DIR"},
        "PATH": f"{stubs}{os.pathsep}{os.environ['PATH']}",
        "DATABASE_URL": f"sqlite+aiosqlite:///{db}",
    }
    proc = subprocess.run(["bash", "-c", script], cwd=tree, env=env, capture_output=True, text=True, timeout=300)
    status = json.loads((tree / "backend" / "data" / "update_status.json").read_text(encoding="utf-8"))
    return proc, status


def _revision(db: Path) -> str:
    with sqlite3.connect(db) as conn:
        return str(conn.execute("SELECT version_num FROM alembic_version").fetchone()[0])


def test_a_refusal_by_the_upgrade_floor_is_in_the_status(below_the_floor: Path, tmp_path: Path) -> None:
    db = tmp_path / "ledger.db"
    db.write_bytes(below_the_floor.read_bytes())

    proc, status = _update(tmp_path, db)

    assert proc.returncode != 0, proc.stdout + proc.stderr
    assert "REACHED-THE-BUILD" not in proc.stdout
    assert _revision(db) == BEFORE_FLOOR, "the floor refuses before the first migration"
    assert status["status"] == "failed" and status["stage"] == "rolled-back", status
    detail = status["detail"]
    assert detail.startswith("failed during migrate"), detail
    assert "older than v0.4.0" in detail and "Update to v0.4.0 first" in detail, detail
    assert "the database is unchanged" in detail, detail
    assert "\n" not in detail, "one line, as the card shows it"
    assert "older than v0.4.0" in proc.stdout + proc.stderr, "the run's own output still carries it"


def test_a_migrate_step_that_goes_through_reaches_the_build(tmp_path: Path) -> None:
    """The capture the refusal is read from changes nothing for a run that passes: a database at
    v0.4.0's head goes up, and the step hands on to the build."""
    db = tmp_path / "v040.db"
    database_at(db, "5a3c9e7b1d24")  # the run's template: the same upgrade, built once

    proc, status = _update(tmp_path, db)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "REACHED-THE-BUILD" in proc.stdout
    assert status["status"] == "in-progress" and status["stage"] == "migrate", status
    assert "Running upgrade" in proc.stdout + proc.stderr, "Alembic's own lines still reach the log"
