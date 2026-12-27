"""rule_suggestion_dismissals goes, a release after #1313, and only from a database that release ran on (#1320).

#1313 took away the row prompt that wrote the table, and it shipped in v0.3.0. The drop could not go in
the same deploy: the code before it still read the table, and the updater's code-only rollback puts
the previous code back on the new schema. An update fetches `main`, so an installation last migrated
before #1313 could jump straight to the drop, with code that reads the table as its rollback target.

So the drop migration names a floor: the first revision written after #1313's change (`7c4e2a9f1b36`,
which v0.3.0 carries). A database that comes from before it stops the run before its first migration,
with a message that says to update to v0.3.0 first, and is left as it was; a database at the floor or
later drops the table; a new database never has it; the downgrade puts it back.

Every database here is built by the test through Alembic, the way an installation upgrades. The
empty database a test starts from is a copy of the run's template (`tests/alembic_template.py`),
which the same upgrade built once; every upgrade the tests assert on runs here, and a new
database's own upgrade to the head too.
"""

from __future__ import annotations

import os
import pathlib
import sqlite3
import subprocess
import sys

from tests.alembic_template import database_at

BACKEND = pathlib.Path(__file__).resolve().parents[1]
TABLE = "rule_suggestion_dismissals"
DROP = "0e946cf7605d"
BEFORE_DROP = "ed9f2d47b0b5"  # #1743's pot-move columns, built the same night
FLOOR = "7c4e2a9f1b36"  # the first revision written after #1313's change
BEFORE_FLOOR = "3e8b5c1a9d42"  # the head of #1313's own commit, and of the code before it
V030 = "c3a1f7e5b208"  # the head v0.3.0 shipped with
# v0.4.0's head: past this drop and short of #1911's, whose own floor refuses every database here
# that comes from before v0.4.0 (test_migration_drop_scenario_tables.py).
UP_TO = "5a3c9e7b1d24"


def _alembic(db: pathlib.Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=BACKEND,
        env={**os.environ, "DATABASE_URL": f"sqlite+aiosqlite:///{db}"},
        capture_output=True, text=True, check=False,
    )


def _at(db: pathlib.Path, revision: str) -> None:
    """A database at `revision` with one dismissal in the table, as an installation there has it.
    The empty database at `revision` is the run's template, built by this file's own upgrade."""
    database_at(db, revision)
    with sqlite3.connect(db) as conn:
        conn.execute(f"INSERT INTO {TABLE} (counterparty_name, dismissed_at) VALUES ('Bakker', '2026-09-01 12:00:00')")  # noqa: S608 — a constant table name


def _tables(db: pathlib.Path) -> set[str]:
    with sqlite3.connect(db) as conn:
        return {name for (name,) in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


def _revision(db: pathlib.Path) -> str:
    with sqlite3.connect(db) as conn:
        return str(conn.execute("SELECT version_num FROM alembic_version").fetchone()[0])


def _head(db: pathlib.Path) -> str:
    """The script head, not the drop: a revision written after it (#1974) moves the head on."""
    return _alembic(db, "heads").stdout.split()[0]


def _columns(db: pathlib.Path, table: str) -> set[str]:
    with sqlite3.connect(db) as conn:
        return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


def test_a_database_v030_ran_on_drops_the_table(tmp_path: pathlib.Path) -> None:
    db = tmp_path / "v030.db"
    _at(db, V030)
    done = _alembic(db, "upgrade", UP_TO)
    assert done.returncode == 0, done.stderr or done.stdout
    assert TABLE not in _tables(db)
    assert _revision(db) == UP_TO


def test_the_first_revision_after_1313_is_enough(tmp_path: pathlib.Path) -> None:
    db = tmp_path / "floor.db"
    _at(db, FLOOR)
    done = _alembic(db, "upgrade", UP_TO)
    assert done.returncode == 0, done.stderr or done.stdout
    assert TABLE not in _tables(db)


def test_a_database_from_before_1313_stops_before_its_first_migration(tmp_path: pathlib.Path) -> None:
    db = tmp_path / "before.db"
    _at(db, BEFORE_FLOOR)
    done = _alembic(db, "upgrade", UP_TO)
    said = done.stderr + done.stdout
    assert done.returncode != 0, said
    assert "older than v0.3.0" in said and "Update to v0.3.0 first" in said, said
    assert "the database is unchanged" in said, said
    # Unchanged indeed: the revision, the table and its row, and the next migration's column.
    assert _revision(db) == BEFORE_FLOOR
    with sqlite3.connect(db) as conn:
        assert conn.execute(f"SELECT counterparty_name FROM {TABLE}").fetchall() == [("Bakker",)]  # noqa: S608 — a constant table name
    assert "kind" not in _columns(db, "categories"), "the first migration after the floor ran"
    # What only reads, or goes down, is never refused.
    assert _alembic(db, "current").returncode == 0
    assert _alembic(db, "upgrade", FLOOR).returncode == 0, "a run that stops short of the drop"


def test_through_v030_first_the_same_database_drops_it(tmp_path: pathlib.Path) -> None:
    db = tmp_path / "hop.db"
    _at(db, BEFORE_FLOOR)
    assert _alembic(db, "upgrade", UP_TO).returncode != 0
    first = _alembic(db, "upgrade", V030)
    assert first.returncode == 0, first.stderr or first.stdout
    then = _alembic(db, "upgrade", UP_TO)
    assert then.returncode == 0, then.stderr or then.stdout
    assert TABLE not in _tables(db)


def test_a_new_database_never_has_the_table(tmp_path: pathlib.Path) -> None:
    db = tmp_path / "new.db"
    done = _alembic(db, "upgrade", "head")
    assert done.returncode == 0, done.stderr or done.stdout
    assert TABLE not in _tables(db)
    assert _revision(db) == _head(db)


def test_the_downgrade_puts_the_table_back_and_the_upgrade_takes_it_again(tmp_path: pathlib.Path) -> None:
    db = tmp_path / "down.db"
    _at(db, V030)
    assert _alembic(db, "upgrade", UP_TO).returncode == 0
    down = _alembic(db, "downgrade", BEFORE_DROP)
    assert down.returncode == 0, down.stderr or down.stdout
    assert _columns(db, TABLE) == {"id", "counterparty_name", "dismissed_at"}
    with sqlite3.connect(db) as conn:
        conn.execute(f"INSERT INTO {TABLE} (counterparty_name, dismissed_at) VALUES ('Bakker', '2026-09-01 12:00:00')")  # noqa: S608 — a constant table name
        try:
            conn.execute(f"INSERT INTO {TABLE} (counterparty_name, dismissed_at) VALUES ('Bakker', '2026-09-02 12:00:00')")  # noqa: S608 — a constant table name
        except sqlite3.IntegrityError:
            pass
        else:
            raise AssertionError("the counterparty is unique again, as e5f6a7b8c9d0 made it")
    up = _alembic(db, "upgrade", UP_TO)
    assert up.returncode == 0, up.stderr or up.stdout
    assert TABLE not in _tables(db)
