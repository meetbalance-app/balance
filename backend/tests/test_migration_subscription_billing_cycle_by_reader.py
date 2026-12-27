"""`subscription_profiles.billing_cycle_by_reader` arrives false on every profile already there, keeps
each row's cycle, and leaves with the downgrade (#2151, item 2).

Runs the real migration chain on a throwaway file DB in a subprocess with an explicit
`DATABASE_URL`, as `test_migration_attachment_unlinked_at.py` does. The chain to the revision before
this one runs once; each test works on a copy of that file.
"""

from __future__ import annotations

import os
import pathlib
import shutil
import sqlite3
import subprocess
import sys

import pytest

from tests.alembic_template import database_at

BACKEND_DIR = pathlib.Path(__file__).resolve().parents[1]
BEFORE = "c4e81d2b7a90"
THIS = "69ed0036918c"


def _ok(db: pathlib.Path, *args: str) -> None:
    result = subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=str(BACKEND_DIR),
        env={**os.environ, "DATABASE_URL": f"sqlite+aiosqlite:///{db}"},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, f"alembic {' '.join(args)} failed:\n{result.stderr or result.stdout}"


def _rows(db: pathlib.Path, columns: str) -> list[tuple[object, ...]]:
    with sqlite3.connect(db) as conn:
        return conn.execute(f"SELECT {columns} FROM subscription_profiles ORDER BY key_value").fetchall()


def _columns(db: pathlib.Path) -> set[str]:
    with sqlite3.connect(db) as conn:
        return {row[1] for row in conn.execute('PRAGMA table_info("subscription_profiles")')}


@pytest.fixture(scope="module")
def before_db(tmp_path_factory: pytest.TempPathFactory) -> pathlib.Path:
    db = tmp_path_factory.mktemp("billing-cycle-by-reader") / "before.db"
    database_at(db, BEFORE)  # the run's template: the same upgrade, built once
    with sqlite3.connect(db) as conn:
        for key, cycle in (("a_empty", None), ("b_monthly", "monthly")):
            conn.execute(
                "INSERT INTO subscription_profiles (key_kind, key_value, billing_cycle, status)"
                " VALUES ('name', ?, ?, 'active')",
                (key, cycle),
            )
    return db


@pytest.fixture
def db(before_db: pathlib.Path, tmp_path: pathlib.Path) -> pathlib.Path:
    copy = tmp_path / "copy.db"
    shutil.copy(before_db, copy)
    return copy


def test_every_existing_profile_is_claimed_by_no_reader(db: pathlib.Path) -> None:
    _ok(db, "upgrade", THIS)

    assert _rows(db, "key_value, billing_cycle, billing_cycle_by_reader") == [
        ("a_empty", None, 0),
        ("b_monthly", "monthly", 0),
    ]


def test_a_row_the_previous_code_writes_gets_false(db: pathlib.Path) -> None:
    _ok(db, "upgrade", THIS)
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO subscription_profiles (key_kind, key_value, status) VALUES ('name', 'c_new', 'active')"
        )

    assert _rows(db, "key_value, billing_cycle_by_reader")[-1] == ("c_new", 0)


def test_the_downgrade_takes_the_column_and_keeps_the_rows(db: pathlib.Path) -> None:
    _ok(db, "upgrade", THIS)
    _ok(db, "downgrade", BEFORE)

    assert "billing_cycle_by_reader" not in _columns(db)
    assert _rows(db, "key_value, billing_cycle") == [("a_empty", None), ("b_monthly", "monthly")]
