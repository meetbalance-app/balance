"""A database ahead of the code starts, unless it went through a contraction the code does not
know; one behind it is migrated (#1361, #1953).

The unit runs `scripts.init_db` on every start, and `upgrade head` failed on a revision the code
did not know — so rolling the code back after an update that migrated, the path ADR-0010 calls
safe, left a backend that did not start. The two halves: a stamp this code does not know skips the
upgrade and says so; a stamp it knows (or none) still upgrades.

A REVISION THAT REMOVES IS ANOTHER MATTER (#1953). A migration with `upgrade_floor` takes away what
earlier code read, and the code it is rolled back to cannot see that in migration files it lacks.
The run that applies one writes the newest such revision into the database's `app_settings`
(`alembic/env.py`), and `init_db` refuses a start when that revision is one this code does not
know. Here the newer code is real: this tree's migrations plus one more revision in a second
version location, run through this tree's `env.py` in a child process, the way the updater runs
`alembic upgrade head` before a later step fails and the code goes back.
"""
from __future__ import annotations

import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy.ext.asyncio import create_async_engine

from scripts import init_db
from tests.alembic_template import database_at

BACKEND = Path(__file__).resolve().parents[1]
VERSIONS = BACKEND / "alembic" / "versions"
DROP = "0e946cf7605d"  # the first contraction: rule_suggestion_dismissals goes (#1320)
BEFORE_DROP = "ed9f2d47b0b5"
NEWER = "f00dfeedc0de"  # the revision only the newer code carries
FAILS = "f00dfeedc0df"  # a later revision of the newer code, whose upgrade fails
# Spelled out, not imported: code of one release reads the row another release wrote, so the name
# is a contract between versions and may never change.
KEY = "schema.newest_contraction"

# The newer code's `alembic upgrade head`: this tree's alembic.ini and env.py, with one more version
# location that holds the newer revision.
_NEWER_CODE_MIGRATES = """
import sys
from alembic import command
from alembic.config import Config
cfg = Config("alembic.ini")
cfg.set_main_option("version_locations", sys.argv[1])
command.upgrade(cfg, "head")
"""

_REVISION = '''"""{doc}"""
import sqlalchemy as sa
from alembic import op

revision = "{revision}"
down_revision = "{down}"
branch_labels = None
depends_on = None
{floor}

def upgrade() -> None:
    {upgrade}


def downgrade() -> None:
    pass
'''


def _run(
    monkeypatch: pytest.MonkeyPatch, stamped: set[str], newest_contraction: str | None = None
) -> list[str]:
    calls: list[str] = []

    async def fake_stamped() -> set[str]:
        return stamped

    async def fake_newest_contraction() -> str | None:
        return newest_contraction

    def fake_upgrade(_cfg: Any, target: str) -> None:
        calls.append(target)

    monkeypatch.setattr(init_db, "_stamped_revisions", fake_stamped)
    monkeypatch.setattr(init_db, "_newest_contraction", fake_newest_contraction)
    monkeypatch.setattr(init_db.command, "upgrade", fake_upgrade)
    init_db.run_migrations()
    return calls


def test_a_database_ahead_of_the_code_is_not_migrated(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _run(monkeypatch, {"f00dfeedc0de"}) == []
    out = capsys.readouterr().out
    assert "f00dfeedc0de" in out
    assert "AHEAD of the code" in out


def test_a_database_ahead_past_a_contraction_this_code_knows_starts(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _run(monkeypatch, {"f00dfeedc0de"}, newest_contraction=DROP) == []
    assert "AHEAD of the code" in capsys.readouterr().out


def test_a_database_at_a_known_revision_is_migrated(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _run(monkeypatch, {"7c4e2a9f1b36"}) == ["head"]


def test_a_database_never_migrated_is_migrated(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _run(monkeypatch, set()) == ["head"]


# ── The newer code's run, and this code's start after it ─────────────────────────────────────────


def _alembic(db: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=BACKEND,
        env={**os.environ, "DATABASE_URL": f"sqlite+aiosqlite:///{db}"},
        capture_output=True, text=True, check=False,
    )


def _recorded(db: Path) -> str | None:
    with sqlite3.connect(db) as conn:
        row = conn.execute("SELECT value FROM app_settings WHERE key = ?", (KEY,)).fetchone()
    return None if row is None else str(row[0])


@pytest.fixture(scope="module")
def at_drop(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The run's template (`tests/alembic_template.py`), built by `_alembic`'s upgrade."""
    return database_at(tmp_path_factory.mktemp("ahead") / "at-drop.db", DROP)


@pytest.fixture(scope="module")
def at_head(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The run's template (`tests/alembic_template.py`), built by `_alembic`'s upgrade."""
    return database_at(tmp_path_factory.mktemp("ahead") / "at-head.db", "head")


@pytest.fixture
def db(at_drop: Path, tmp_path: Path) -> Path:
    target = tmp_path / "ledger.db"
    shutil.copy(at_drop, target)
    return target


@pytest.fixture
def current(at_head: Path, tmp_path: Path) -> Path:
    """A database this tree's code migrated to its head, as the update's newer code finds it: the
    newer revisions follow the head and take it as their floor, whatever lands after `DROP`."""
    target = tmp_path / "current.db"
    shutil.copy(at_head, target)
    return target


def _newer_code_migrates(
    db: Path, tmp_path: Path, *, contracts: bool, then_fails: bool = False
) -> None:
    """This tree's migrations plus `NEWER` (and `FAILS`), applied to `db` as the newer code's update would."""
    newer = tmp_path / "newer-versions"
    newer.mkdir()
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "alembic"))
    head = ScriptDirectory.from_config(cfg).get_current_head()
    if contracts:
        fields = {
            "doc": "drop reader_preferences",
            "floor": f'upgrade_floor = "{head}"\nupgrade_floor_refusal = "Update to the release before this one first."',
            "upgrade": 'op.drop_table("reader_preferences")',
        }
    else:
        fields = {
            "doc": "add newer_code_notes",
            "floor": "",
            "upgrade": 'op.create_table("newer_code_notes", sa.Column("id", sa.Integer, primary_key=True))',
        }
    (newer / f"{NEWER}_newer.py").write_text(
        _REVISION.format(revision=NEWER, down=head, **fields), encoding="utf-8"
    )
    if then_fails:
        (newer / f"{FAILS}_fails.py").write_text(
            _REVISION.format(
                doc="fails", revision=FAILS, down=NEWER, floor="", upgrade='raise RuntimeError("no")'
            ),
            encoding="utf-8",
        )
    done = subprocess.run(
        [sys.executable, "-c", _NEWER_CODE_MIGRATES, f"{VERSIONS}{os.pathsep}{newer}"],
        cwd=BACKEND,
        env={**os.environ, "DATABASE_URL": f"sqlite+aiosqlite:///{db}"},
        capture_output=True, text=True, check=False,
    )
    assert (done.returncode != 0) == then_fails, done.stderr or done.stdout
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT version_num FROM alembic_version").fetchall() == [(NEWER,)]


def _this_code_starts(monkeypatch: pytest.MonkeyPatch, db: Path) -> list[str]:
    """`init_db.run_migrations` of THIS tree, which does not carry `NEWER`, against `db`."""
    calls: list[str] = []
    monkeypatch.setattr(init_db, "engine", create_async_engine(f"sqlite+aiosqlite:///{db}"))
    monkeypatch.setattr(init_db.command, "upgrade", lambda _cfg, target: calls.append(target))
    init_db.run_migrations()
    return calls


def test_a_database_ahead_by_a_migration_that_only_adds_starts(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], current: Path, tmp_path: Path
) -> None:
    known = _recorded(current)
    assert known is not None, "this tree's own run recorded its newest contraction"
    _newer_code_migrates(current, tmp_path, contracts=False)
    assert _recorded(current) == known, "the newest contraction is still one this code knows"
    assert _this_code_starts(monkeypatch, current) == []
    out = capsys.readouterr().out
    assert NEWER in out and "AHEAD of the code" in out
    assert "expand-only" not in out


def test_a_database_past_a_contraction_this_code_does_not_know_refuses_to_start(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], current: Path, tmp_path: Path
) -> None:
    _newer_code_migrates(current, tmp_path, contracts=True)
    assert _recorded(current) == NEWER
    with pytest.raises(SystemExit) as refused:
        _this_code_starts(monkeypatch, current)
    assert refused.value.code == 1
    said = capsys.readouterr()
    assert NEWER in said.err and "does not start" in said.err, said.err
    assert "restore_pre_update_snapshot.sh" in said.err, "the way back is named"
    assert "expand-only" not in said.err + said.out
    with sqlite3.connect(current) as conn:
        assert conn.execute("SELECT version_num FROM alembic_version").fetchall() == [(NEWER,)]


def test_an_update_whose_later_migration_fails_after_the_contraction_refuses_too(
    monkeypatch: pytest.MonkeyPatch, current: Path, tmp_path: Path
) -> None:
    """The updater rolls the code back on a migration that fails, and the steps before it stay."""
    _newer_code_migrates(current, tmp_path, contracts=True, then_fails=True)
    assert _recorded(current) == NEWER
    with pytest.raises(SystemExit):
        _this_code_starts(monkeypatch, current)


# ── What env.py writes down ──────────────────────────────────────────────────────────────────────


def test_the_run_that_applies_a_contraction_records_it(tmp_path: Path) -> None:
    db = tmp_path / "fresh.db"
    stops_short = _alembic(db, "upgrade", BEFORE_DROP)
    assert stops_short.returncode == 0, stops_short.stderr or stops_short.stdout
    assert _recorded(db) is None, "no contraction among its revisions yet"
    done = _alembic(db, "upgrade", DROP)
    assert done.returncode == 0, done.stderr or done.stdout
    assert _recorded(db) == DROP


def test_a_downgrade_below_the_contraction_takes_the_record_away(db: Path) -> None:
    down = _alembic(db, "downgrade", BEFORE_DROP)
    assert down.returncode == 0, down.stderr or down.stdout
    assert _recorded(db) is None
    up = _alembic(db, "upgrade", DROP)
    assert up.returncode == 0, up.stderr or up.stdout
    assert _recorded(db) == DROP


def test_a_database_past_the_contraction_before_this_change_gets_the_record_at_its_next_run(
    db: Path,
) -> None:
    with sqlite3.connect(db) as conn:
        conn.execute("DELETE FROM app_settings WHERE key = ?", (KEY,))
    done = _alembic(db, "upgrade", DROP)  # nothing left to apply: no step runs
    assert done.returncode == 0, done.stderr or done.stdout
    assert _recorded(db) == DROP
