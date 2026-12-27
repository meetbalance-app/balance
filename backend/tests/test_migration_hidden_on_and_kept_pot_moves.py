"""`accounts.hidden_on` and `transactions.moved_manual_minor_units` arrive as NULL, keep the
triggers, arrive together or not at all, and leave with the downgrade (#1743, points 2 and 4).

Runs the real migration chain on a throwaway file DB in a subprocess with an explicit
`DATABASE_URL`, as `test_migration_accounts_hidden_by_user.py` does: in-process, alembic would
resolve the database from settings. The chain to the revision before this one runs once; each test
works on a copy of that file.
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
BEFORE = "4f7a2c9e1b85"
THIS = "ed9f2d47b0b5"


def _alembic(db: pathlib.Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=str(BACKEND_DIR),
        env={**os.environ, "DATABASE_URL": f"sqlite+aiosqlite:///{db}"},
        capture_output=True,
        text=True,
    )


def _ok(db: pathlib.Path, *args: str) -> None:
    result = _alembic(db, *args)
    assert result.returncode == 0, f"alembic {' '.join(args)} failed:\n{result.stderr or result.stdout}"


def _columns(db: pathlib.Path, table: str) -> set[str]:
    with sqlite3.connect(db) as conn:
        return {row[1] for row in conn.execute(f'PRAGMA table_info("{table}")')}


def _triggers(db: pathlib.Path) -> set[str]:
    with sqlite3.connect(db) as conn:
        return {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'")}


@pytest.fixture(scope="module")
def before_db(tmp_path_factory: pytest.TempPathFactory) -> pathlib.Path:
    db = tmp_path_factory.mktemp("hidden-on-before") / "before.db"
    database_at(db, BEFORE)  # the run's template: the same upgrade, built once
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO accounts (id, iban, name, balance, currency, is_active, hidden_by_user,"
            " is_manual, is_own_account) VALUES ('acc_m', 'NL91MIG0000017431', 'Spaar', 5000, 'EUR',"
            " 1, 1, 1, 1)"
        )
        conn.execute(
            "INSERT INTO transactions (id, account_id, booking_date, amount, currency,"
            " is_internal_transfer, is_manual_override, excluded_from_reports,"
            " moved_manual_account_id) VALUES ('t_m', 'acc_m', '2026-05-20', -100, 'USD', 1, 0, 0,"
            " 'acc_m')"
        )
    return db


@pytest.fixture
def db(before_db: pathlib.Path, tmp_path: pathlib.Path) -> pathlib.Path:
    copy = tmp_path / "copy.db"
    shutil.copy(before_db, copy)
    return copy


def test_existing_rows_read_null_and_nothing_else_moved(db: pathlib.Path) -> None:
    triggers = _triggers(db)
    _ok(db, "upgrade", THIS)

    with sqlite3.connect(db) as conn:
        account = conn.execute(
            "SELECT id, balance, balance_minor, hidden_by_user, hidden_on FROM accounts"
        ).fetchone()
        row = conn.execute(
            "SELECT id, amount, amount_minor, moved_manual_account_id, moved_manual_minor_units"
            " FROM transactions"
        ).fetchone()
    # An account hidden before the column has no day; a pot moved before it kept no figure.
    assert account == ("acc_m", 5000.0, 500000, 1, None)
    assert row == ("t_m", -100.0, -10000, "acc_m", None)
    # The money twins' and the search's triggers are all still there.
    assert triggers and _triggers(db) == triggers


def test_both_columns_arrive_or_neither_does(db: pathlib.Path) -> None:
    """The second ALTER fails on a column already there; the first is rolled back with it, so the
    run after the repair is not refused on a duplicate column."""
    with sqlite3.connect(db) as conn:
        conn.execute("ALTER TABLE transactions ADD COLUMN moved_manual_minor_units INTEGER")

    assert _alembic(db, "upgrade", THIS).returncode != 0
    assert "hidden_on" not in _columns(db, "accounts")

    with sqlite3.connect(db) as conn:
        conn.execute("ALTER TABLE transactions DROP COLUMN moved_manual_minor_units")
    _ok(db, "upgrade", THIS)
    assert "hidden_on" in _columns(db, "accounts")


def test_the_downgrade_takes_both_columns_away(db: pathlib.Path) -> None:
    triggers = _triggers(db)
    _ok(db, "upgrade", THIS)
    _ok(db, "downgrade", BEFORE)
    assert "hidden_on" not in _columns(db, "accounts")
    assert "moved_manual_minor_units" not in _columns(db, "transactions")
    assert _triggers(db) == triggers
