"""`accounts.settlement_payee` arrives empty, keeps the triggers, and leaves with the downgrade (#2507).

Runs the real migration chain on a throwaway file DB in a subprocess with an explicit
`DATABASE_URL`, as `test_migration_accounts_closed_on_and_counts_in.py` does.
"""

from __future__ import annotations

import os
import pathlib
import sqlite3
import subprocess
import sys

from tests.alembic_template import database_at

BACKEND_DIR = pathlib.Path(__file__).resolve().parents[1]
BEFORE = "975cf049d1bf"
THIS = "0e0bc04baecf"


def _ok(db: pathlib.Path, *args: str) -> None:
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


def _triggers(db: pathlib.Path) -> set[str]:
    with sqlite3.connect(db) as conn:
        return {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'")}


def test_the_payee_arrives_empty_and_leaves_with_the_downgrade(tmp_path: pathlib.Path) -> None:
    db = tmp_path / "payee.db"
    database_at(db, BEFORE)
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO accounts (id, iban, name, balance, currency, is_active, hidden_by_user,"
            " is_manual, is_own_account, manual_account_kind) VALUES ('acc_c', 'CARD-MIG-2507', 'Card',"
            " -900, 'USD', 1, 0, 1, 1, 'card')"
        )
    triggers = _triggers(db)

    _ok(db, "upgrade", THIS)
    with sqlite3.connect(db) as conn:
        card = conn.execute("SELECT id, balance_minor, settlement_payee FROM accounts").fetchone()
    assert card == ("acc_c", -90000, None)
    # The money twins' triggers are all still there: no table was rebuilt.
    assert triggers and _triggers(db) == triggers

    _ok(db, "downgrade", BEFORE)
    assert "settlement_payee" not in _columns(db)
    assert _triggers(db) == triggers
