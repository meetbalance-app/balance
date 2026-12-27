"""`accounts.hidden_by_user` arrives as false on every existing row, and the model matches (#579).

Runs the real migration chain on a throwaway file DB in a subprocess with an explicit
`DATABASE_URL` — in-process, alembic would resolve the database from settings. A row goes in at
the revision before this one; after the upgrade it reads `hidden_by_user = 0` and nothing else
about it moved.
"""

from __future__ import annotations

import os
import pathlib
import sqlite3
import subprocess
import sys

from tests.alembic_template import database_at

BACKEND_DIR = pathlib.Path(__file__).resolve().parents[1]
BEFORE = "a1f0c3e9b2d4"
THIS = "ffffc42d8a84"


def _alembic(db: pathlib.Path, *args: str) -> None:
    result = subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=str(BACKEND_DIR),
        env={**os.environ, "DATABASE_URL": f"sqlite+aiosqlite:///{db}"},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, f"alembic {' '.join(args)} failed:\n{result.stderr or result.stdout}"


def test_existing_accounts_read_not_hidden_after_the_upgrade(tmp_path: pathlib.Path) -> None:
    db = tmp_path / "hidden_by_user.db"
    database_at(db, BEFORE)  # the run's template: the same upgrade, built once
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO accounts (id, iban, name, balance, currency, is_active, is_manual, is_own_account)"
            " VALUES ('acc_m', 'NL91MIG0000000001', 'Betaal', 12.5, 'EUR', 1, 0, 1)"
        )

    _alembic(db, "upgrade", THIS)

    with sqlite3.connect(db) as conn:
        row = conn.execute(
            "SELECT id, name, balance, is_active, hidden_by_user FROM accounts"
        ).fetchone()
    assert row == ("acc_m", "Betaal", 12.5, 1, 0)
