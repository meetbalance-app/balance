"""The scenario tables and two report-archive columns go, a release after #1392, and only from a
database that release ran on (#1911).

#1392 took scenario planning out of the app; v0.4.0 carries it. The three tables and
`report_archives.is_scenario`/`scenario_name` stayed one release, because the code before #1392 still
read them and the updater's code-only rollback puts the previous code back on the new schema. An
update fetches `main`, so an installation last migrated before #1392 could jump straight to the drop.

So the drop names a floor, the first revision written after #1392 that v0.4.0 carries
(`77dbe0b419fe`), as `0e946cf7605d` did for #1320. A database from before it stops the run before its
first migration and is left as it was; one at the floor or later loses the tables and the columns
and keeps everything else; a new database never has them; the downgrade puts them back empty.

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
TABLES = ("scenarios", "scenario_events", "scenario_run_cache")
COLUMNS = ("is_scenario", "scenario_name")
DROP = "975cf049d1bf"
BEFORE_DROP = "69ed0036918c"  # #2151's billing-cycle column, the head the drop was written on
FLOOR = "77dbe0b419fe"  # the first revision written after #1392, in v0.4.0
BEFORE_FLOOR = "0e946cf7605d"  # the head of #1392's own commit, and of the code before it
V040 = "5a3c9e7b1d24"  # the head v0.4.0 shipped with


def _alembic(db: pathlib.Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=BACKEND,
        env={**os.environ, "DATABASE_URL": f"sqlite+aiosqlite:///{db}"},
        capture_output=True, text=True, check=False,
    )


def _up(db: pathlib.Path, revision: str) -> None:
    done = _alembic(db, "upgrade", revision)
    assert done.returncode == 0, done.stderr or done.stdout


def _at(db: pathlib.Path, revision: str) -> None:
    """A database at `revision` holding a scenario, its event and cache row, and an archived report
    a schedule's send log points at, as an installation there may have them. The empty database at
    `revision` is the run's template, built by this file's own upgrade."""
    database_at(db, revision)
    with sqlite3.connect(db) as conn:
        conn.execute("INSERT INTO auth_users (id, username, password_hash) VALUES (1, 'owner', 'x')")
        conn.execute("INSERT INTO scenarios (id, user_id, name) VALUES ('sc-1', 1, 'Move')")
        conn.execute(
            "INSERT INTO scenario_events (id, scenario_id, event_date, event_type, amount, currency) "
            "VALUES ('se-1', 'sc-1', '2026-11-01', 'expense', 45.67, 'EUR')"
        )
        conn.execute(
            "INSERT INTO scenario_run_cache (id, scenario_id, from_date, to_date, output_json) "
            "VALUES ('rc-1', 'sc-1', '2026-11-01', '2026-12-01', '{}')"
        )
        conn.execute(
            "INSERT INTO report_archives (id, user_id, filename, storage_path, title) "
            "VALUES ('ar-1', 1, 'october.pdf', 'reports/october.pdf', 'October')"
        )
        conn.execute(
            "INSERT INTO report_subscriptions (id, user_id, name, recipient_email) "
            "VALUES ('rs-1', 1, 'Monthly', 'owner@example.com')"
        )
        conn.execute(
            "INSERT INTO report_subscription_dispatches (id, subscription_id, sent_at, period_from, period_to, archive_id, recipients) "
            "VALUES ('rd-1', 'rs-1', '2026-11-01 08:00:00', '2026-10-01', '2026-10-31', 'ar-1', '[]')"
        )


def _tables(db: pathlib.Path) -> set[str]:
    with sqlite3.connect(db) as conn:
        return {name for (name,) in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


def _columns(db: pathlib.Path, table: str) -> set[str]:
    with sqlite3.connect(db) as conn:
        return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


def _revision(db: pathlib.Path) -> str:
    with sqlite3.connect(db) as conn:
        return str(conn.execute("SELECT version_num FROM alembic_version").fetchone()[0])


def _head(db: pathlib.Path) -> str:
    return _alembic(db, "heads").stdout.split()[0]


def _scenario_schema(db: pathlib.Path) -> list[tuple[str, str, str | None]]:
    """Every table, index and trigger on the three tables, as SQLite keeps their text."""
    with sqlite3.connect(db) as conn:
        return sorted(
            conn.execute(
                "SELECT type, name, sql FROM sqlite_master WHERE tbl_name IN (?, ?, ?)", TABLES
            ).fetchall()
        )


def _assert_gone(db: pathlib.Path) -> None:
    assert not set(TABLES) & _tables(db)
    assert not set(COLUMNS) & _columns(db, "report_archives")
    with sqlite3.connect(db) as conn:
        left = conn.execute("SELECT name FROM sqlite_master WHERE sql LIKE '%scenario%'").fetchall()
    assert left == [], left


def test_a_new_database_never_has_them(tmp_path: pathlib.Path) -> None:
    db = tmp_path / "new.db"
    _up(db, "head")
    _assert_gone(db)
    assert _revision(db) == _head(db)


def test_a_database_v040_ran_on_drops_them_and_keeps_the_archive(tmp_path: pathlib.Path) -> None:
    db = tmp_path / "v040.db"
    _at(db, V040)
    _up(db, "head")
    _assert_gone(db)
    with sqlite3.connect(db) as conn:
        assert conn.execute(
            "SELECT id, user_id, filename, storage_path, title FROM report_archives"
        ).fetchall() == [("ar-1", 1, "october.pdf", "reports/october.pdf", "October")]
        assert conn.execute("SELECT archive_id FROM report_subscription_dispatches").fetchall() == [("ar-1",)]
        names = {row[1] for row in conn.execute("PRAGMA index_list(report_archives)")}
        assert {"ix_report_archives_user_created", "ix_report_archives_template"} <= names
        fks = {(row[2], row[3]) for row in conn.execute("PRAGMA foreign_key_list(report_archives)")}
        assert fks == {("auth_users", "user_id"), ("report_templates", "template_id")}
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


def test_the_first_revision_after_1392_is_enough(tmp_path: pathlib.Path) -> None:
    db = tmp_path / "floor.db"
    _at(db, FLOOR)
    _up(db, "head")
    _assert_gone(db)


def test_a_database_from_before_1392_stops_before_its_first_migration(tmp_path: pathlib.Path) -> None:
    db = tmp_path / "before.db"
    _at(db, BEFORE_FLOOR)
    done = _alembic(db, "upgrade", "head")
    said = done.stderr + done.stdout
    assert done.returncode != 0, said
    assert "older than v0.4.0" in said and "Update to v0.4.0 first" in said, said
    assert "the database is unchanged" in said and "docs/self-hosting/updating.md" in said, said
    # Unchanged indeed: the revision, the scenario's rows, the columns, and the floor's own table.
    assert _revision(db) == BEFORE_FLOOR
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT id FROM scenario_events").fetchall() == [("se-1",)]
        assert conn.execute("SELECT id FROM scenario_run_cache").fetchall() == [("rc-1",)]
    assert set(COLUMNS) <= _columns(db, "report_archives")
    assert "account_hide_periods" not in _tables(db), "the first migration after the floor ran"
    # What only reads, or stops short of the drop, is never refused.
    assert _alembic(db, "current").returncode == 0
    assert _alembic(db, "upgrade", BEFORE_DROP).returncode == 0, "a run that stops short of the drop"


def test_a_database_below_both_floors_is_told_the_older_one_first(tmp_path: pathlib.Path) -> None:
    """#2224 item 4: the floor check read the pending revisions from the head down, so a database
    from before v0.3.0 was told v0.4.0 first, and v0.4.0 then asked for v0.3.0: a step that only led
    to a second refusal. It names the oldest floor not met now, and each step it names goes through
    (docs/self-hosting/updating.md)."""
    db = tmp_path / "older.db"
    database_at(db, "3e8b5c1a9d42")  # the head before #1320's floor
    done = _alembic(db, "upgrade", "head")
    said = done.stderr + done.stdout
    assert done.returncode != 0, said
    assert "Update to v0.3.0 first" in said and "v0.4.0" not in said, said
    assert _revision(db) == "3e8b5c1a9d42"
    _up(db, "c3a1f7e5b208")  # the step it named: v0.3.0's head
    done = _alembic(db, "upgrade", "head")
    said = done.stderr + done.stdout
    assert done.returncode != 0 and "Update to v0.4.0 first" in said, said
    for target in (V040, "head"):
        _up(db, target)
    _assert_gone(db)


def test_through_v040_first_the_same_database_drops_them(tmp_path: pathlib.Path) -> None:
    db = tmp_path / "hop.db"
    _at(db, BEFORE_FLOOR)
    assert _alembic(db, "upgrade", "head").returncode != 0
    _up(db, V040)
    _up(db, "head")
    _assert_gone(db)


def test_the_downgrade_puts_them_back_empty_and_the_upgrade_takes_them_again(tmp_path: pathlib.Path) -> None:
    before = tmp_path / "before-drop.db"
    database_at(before, BEFORE_DROP)
    db = tmp_path / "down.db"
    _at(db, V040)
    _up(db, "head")
    down = _alembic(db, "downgrade", BEFORE_DROP)
    assert down.returncode == 0, down.stderr or down.stdout

    # The tables, their indexes and the money twin's two triggers, as 034 and 4f7a2c9e1b85 made them.
    assert _scenario_schema(db) == _scenario_schema(before)
    with sqlite3.connect(before) as conn:
        archive_before = conn.execute("PRAGMA table_info(report_archives)").fetchall()
    with sqlite3.connect(db) as conn:
        archive_after = conn.execute("PRAGMA table_info(report_archives)").fetchall()
        for table in TABLES:
            assert conn.execute(f"SELECT count(*) FROM {table}").fetchone() == (0,)  # noqa: S608 — names from TABLES
        assert conn.execute("SELECT is_scenario, scenario_name FROM report_archives").fetchall() == [(0, None)]
        # The twin's trigger fires again.
        conn.execute("INSERT INTO scenarios (id, user_id, name) VALUES ('sc-2', 1, 'Again')")
        conn.execute(
            "INSERT INTO scenario_events (id, scenario_id, event_date, event_type, amount, currency) "
            "VALUES ('se-2', 'sc-2', '2026-11-01', 'expense', 1.005, 'EUR')"
        )
        assert conn.execute("SELECT amount_minor FROM scenario_events").fetchall() == [(101,)]
    # Same columns, types, defaults and nullability; the two come back at the end of the table.
    assert sorted(column[1:] for column in archive_after) == sorted(column[1:] for column in archive_before)

    up = _alembic(db, "upgrade", "head")
    assert up.returncode == 0, up.stderr or up.stdout
    _assert_gone(db)


def test_an_upgrade_that_fails_part_way_leaves_the_tables(tmp_path: pathlib.Path) -> None:
    """The drop is one transaction: the first write is a row, so a failure in the archive's rebuild
    after the three tables went takes the drops back with it, and the next run starts clean."""
    db = tmp_path / "fail.db"
    _at(db, V040)
    _up(db, BEFORE_DROP)
    with sqlite3.connect(db) as conn:
        conn.execute("CREATE TABLE _alembic_tmp_report_archives (id INTEGER)")
    failed = _alembic(db, "upgrade", "head")
    assert failed.returncode != 0, failed.stdout
    assert set(TABLES) <= _tables(db)
    assert set(COLUMNS) <= _columns(db, "report_archives")
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT id FROM scenario_run_cache").fetchall() == [("rc-1",)]
        conn.execute("DROP TABLE _alembic_tmp_report_archives")
    assert _revision(db) == BEFORE_DROP
    _up(db, "head")
    _assert_gone(db)
