"""Huisdieren and Kinderopvang exist after the upgrade — a top-level and a leaf under Vaste
lasten — and running the revision twice changes nothing (the owner's two leaves of 21 September
2026, which the places fixture points at).

Runs the real migration chain on a throwaway file DB in a subprocess with an explicit
`DATABASE_URL` — in-process, alembic would resolve the database from settings.
"""
from __future__ import annotations

import os
import pathlib
import sqlite3
import subprocess
import sys

from tests.alembic_template import database_at

BACKEND_DIR = pathlib.Path(__file__).resolve().parents[1]
BEFORE = "d4e7f1a2b3c9"
THIS = "8a2f4c6e9b1d"


def _alembic(db: pathlib.Path, *args: str) -> None:
    result = subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=str(BACKEND_DIR),
        env={**os.environ, "DATABASE_URL": f"sqlite+aiosqlite:///{db}"},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, f"alembic {' '.join(args)} failed:\n{result.stderr or result.stdout}"


def _rows(db: pathlib.Path) -> list[tuple]:
    with sqlite3.connect(db) as conn:
        return conn.execute(
            "SELECT id, name, parent_id, is_system, is_archived FROM categories"
            " WHERE id IN ('cat_pets', 'cat_childcare') ORDER BY id"
        ).fetchall()


def test_the_two_leaves_arrive_where_the_owner_put_them(tmp_path: pathlib.Path) -> None:
    db = tmp_path / "pets_childcare.db"
    database_at(db, BEFORE)  # the run's template: the same upgrade, built once
    assert _rows(db) == []
    _alembic(db, "upgrade", THIS)
    assert _rows(db) == [
        ("cat_childcare", "Kinderopvang", "cat_fixed_costs", 0, 0),
        ("cat_pets", "Huisdieren", None, 0, 0),
    ]


def test_a_second_run_is_a_no_op_and_a_renamed_row_keeps_its_name(tmp_path: pathlib.Path) -> None:
    """INSERT OR IGNORE: an install that already carries the ids keeps what it has."""
    db = tmp_path / "pets_childcare_twice.db"
    database_at(db, THIS)  # the run's template; the upgrade to THIS runs in the test above
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE categories SET name = 'Beesten' WHERE id = 'cat_pets'")
    _alembic(db, "downgrade", BEFORE)
    assert _rows(db) == []
    _alembic(db, "upgrade", THIS)
    assert [r[1] for r in _rows(db)] == ["Kinderopvang", "Huisdieren"]


def test_downgrade_moves_rows_off_the_leaves_before_dropping_them(tmp_path: pathlib.Path) -> None:
    db = tmp_path / "pets_childcare_down.db"
    database_at(db, THIS)  # the run's template; the upgrade to THIS runs in the test above
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO accounts (id, iban, name, balance, currency, is_active, is_manual, is_own_account)"
            " VALUES ('acc_p', 'NL91MIG0000000009', 'Betaal', 0, 'EUR', 1, 0, 1)"
        )
        conn.execute(
            "INSERT INTO transactions (id, account_id, booking_date, amount, currency, description, category_id,"
            " is_internal_transfer, is_manual_override, created_at, updated_at)"
            " VALUES ('tx_p', 'acc_p', '2026-09-21', -12.5, 'EUR', 'Dierenwinkel', 'cat_pets',"
            " 0, 0, '2026-09-21 12:00:00', '2026-09-21 12:00:00')"
        )
    _alembic(db, "downgrade", BEFORE)
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT category_id FROM transactions WHERE id = 'tx_p'").fetchone() == ("cat_uncategorized",)
    assert _rows(db) == []
