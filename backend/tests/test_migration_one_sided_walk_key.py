"""`transactions.one_sided_walk_key` arrives empty, moves no byte of a row, keeps every trigger and
index, and leaves with the downgrade (#2924, APP-14).

The real chain on a throwaway file database in a subprocess with an explicit `DATABASE_URL`, as the
updater runs it. The chain to the revision before this one is the run's template; each test works on
a copy. Invented rows only.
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
BEFORE = "6b1e4d9a2f37"
THIS = "ce72d869c538"


def _ok(db: pathlib.Path, *args: str) -> None:
    result = subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=str(BACKEND_DIR),
        env={**os.environ, "DATABASE_URL": f"sqlite+aiosqlite:///{db}"},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, f"alembic {' '.join(args)} failed:\n{result.stderr or result.stdout}"


def _columns(db: pathlib.Path) -> dict[str, tuple[str, int]]:
    with sqlite3.connect(db) as conn:
        return {row[1]: (row[2], row[3]) for row in conn.execute('PRAGMA table_xinfo("transactions")')}


def _schema(db: pathlib.Path) -> set[tuple[str, str]]:
    """The triggers and indexes, by name and text."""
    with sqlite3.connect(db) as conn:
        return set(conn.execute("SELECT name, coalesce(sql, '') FROM sqlite_master WHERE type IN ('trigger', 'index')"))


def _rows(db: pathlib.Path) -> list[tuple[object, ...]]:
    with sqlite3.connect(db) as conn:
        return conn.execute(
            "SELECT id, amount, amount_minor, is_internal_transfer, matched_transfer_id, description, updated_at"
            " FROM transactions ORDER BY id"
        ).fetchall()


@pytest.fixture(scope="module")
def before_db(tmp_path_factory: pytest.TempPathFactory) -> pathlib.Path:
    db = tmp_path_factory.mktemp("one-sided-walk-key") / "before.db"
    database_at(db, BEFORE)
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO accounts (id, iban, name, balance, currency, is_active, hidden_by_user,"
            " is_manual, is_own_account) VALUES ('acc_k', 'NL91MIG0000029241', 'Current', 0, 'EUR', 1, 0, 0, 1)"
        )
        for tid, amount, internal in (("t_one_sided", -300.0, 1), ("t_spend", -12.5, 0)):
            conn.execute(
                "INSERT INTO transactions (id, account_id, booking_date, amount, currency, description,"
                " is_internal_transfer, is_manual_override, excluded_from_reports, created_at, updated_at)"
                " VALUES (?, 'acc_k', '2026-06-01', ?, 'EUR', 'Invented', ?, 0, 0,"
                " '2026-06-01 10:00:00', '2026-06-01 10:00:00')",
                (tid, amount, internal),
            )
    return db


@pytest.fixture
def db(before_db: pathlib.Path, tmp_path: pathlib.Path) -> pathlib.Path:
    copy = tmp_path / "copy.db"
    shutil.copy(before_db, copy)
    return copy


def test_the_column_arrives_empty_and_no_row_moves(db: pathlib.Path) -> None:
    rows, schema = _rows(db), _schema(db)
    assert "one_sided_walk_key" not in _columns(db)
    _ok(db, "upgrade", THIS)
    assert _columns(db)["one_sided_walk_key"] == ("VARCHAR(32)", 0)
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT count(*) FROM transactions WHERE one_sided_walk_key IS NOT NULL").fetchone() == (0,)
    assert _rows(db) == rows
    assert _schema(db) == schema


def test_the_downgrade_takes_the_column_away_and_a_second_upgrade_brings_it_back(db: pathlib.Path) -> None:
    rows, schema, columns = _rows(db), _schema(db), _columns(db)
    _ok(db, "upgrade", THIS)
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE transactions SET one_sided_walk_key = 'k' WHERE id = 't_one_sided'")
    _ok(db, "downgrade", BEFORE)
    assert _columns(db) == columns
    assert _rows(db) == rows
    assert _schema(db) == schema
    _ok(db, "upgrade", THIS)
    assert _columns(db)["one_sided_walk_key"] == ("VARCHAR(32)", 0)
    assert _rows(db) == rows
