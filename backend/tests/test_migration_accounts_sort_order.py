"""`accounts.sort_order` arrives as NULL on every existing row, and leaves with the downgrade
(#1078, F40).

Runs the real migration chain on a throwaway file DB in a subprocess with an explicit
`DATABASE_URL`, as `test_migration_accounts_hidden_by_user.py` does: in-process, alembic would
resolve the database from settings. A row goes in at the revision before this one; after the upgrade
its `sort_order` is NULL -- the value that makes the list fall back on the name, so nothing moves
until the reader moves it -- and nothing else about it moved.
"""

from __future__ import annotations

import os
import pathlib
import sqlite3
import subprocess
import sys

from tests.alembic_template import database_at

BACKEND_DIR = pathlib.Path(__file__).resolve().parents[1]
BEFORE = "5d2f8a1c7e30"
THIS = "9b4f1e6a2c37"


def _alembic(db: pathlib.Path, *args: str) -> None:
    result = subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=str(BACKEND_DIR),
        env={**os.environ, "DATABASE_URL": f"sqlite+aiosqlite:///{db}"},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, f"alembic {' '.join(args)} failed:\n{result.stderr or result.stdout}"


def _columns(db: pathlib.Path) -> set[str]:
    with sqlite3.connect(db) as conn:
        return {row[1] for row in conn.execute('PRAGMA table_info("accounts")')}


def test_existing_accounts_have_no_place_until_the_reader_gives_one(tmp_path: pathlib.Path) -> None:
    db = tmp_path / "accounts_sort_order.db"
    database_at(db, BEFORE)  # the run's template: the same upgrade, built once
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO accounts (id, iban, name, balance, currency, is_active, hidden_by_user,"
            " is_manual, is_own_account) VALUES ('acc_m', 'NL91MIG0000000002', 'Betaal', 0, 'EUR',"
            " 1, 0, 0, 1)"
        )

    _alembic(db, "upgrade", THIS)

    with sqlite3.connect(db) as conn:
        row = conn.execute("SELECT id, name, hidden_by_user, sort_order FROM accounts").fetchone()
    assert row == ("acc_m", "Betaal", 0, None)


def test_the_downgrade_takes_the_column_away(tmp_path: pathlib.Path) -> None:
    db = tmp_path / "accounts_sort_order_down.db"
    database_at(db, THIS)  # the run's template; the upgrade to THIS runs in the test above
    assert "sort_order" in _columns(db)

    _alembic(db, "downgrade", BEFORE)
    assert "sort_order" not in _columns(db)
