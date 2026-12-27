"""A holding of kind crypto becomes a holding of kind other, and nothing else about it moves (#1221).

Runs the real migration chain on a throwaway file DB, in a subprocess with an explicit
`DATABASE_URL` — in-process, alembic would resolve the database from settings, which
`test_schema_matches_migrations.py` measured to be the real one. The rows go in at the revision
before this one, through plain SQL, because the model can no longer write the kind being migrated.
"""
from __future__ import annotations

import os
import pathlib
import sqlite3
import subprocess
import sys

from tests.alembic_template import database_at

BACKEND_DIR = pathlib.Path(__file__).resolve().parents[1]
BEFORE = "d4e6f8a0b2c4"
THIS = "8bda7471009d"


def _alembic(db: pathlib.Path, *args: str) -> None:
    result = subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=str(BACKEND_DIR),
        env={**os.environ, "DATABASE_URL": f"sqlite+aiosqlite:///{db}"},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, f"alembic {' '.join(args)} failed:\n{result.stderr or result.stdout}"


def test_a_crypto_holding_becomes_other_with_everything_else_intact(tmp_path: pathlib.Path) -> None:
    db = tmp_path / "crypto_kind.db"
    database_at(db, BEFORE)  # the run's template: the same upgrade, built once
    with sqlite3.connect(db) as conn:
        conn.executemany(
            "INSERT INTO investments (id, name, kind, quantity, current_value, currency, isin)"
            " VALUES (?, ?, ?, ?, ?, 'EUR', ?)",
            [
                ("inv_btc", "Bitcoin", "crypto", 0.21, 4850.0, None),
                ("inv_world", "World ETF", "etf", 112.0, 15680.0, "IE00B3RBWM25"),
                ("inv_gold", "Gold", "other", None, 900.0, None),
            ],
        )

    _alembic(db, "upgrade", THIS)

    with sqlite3.connect(db) as conn:
        rows = {
            row[0]: row[1:]
            for row in conn.execute(
                "SELECT id, name, kind, quantity, current_value, isin FROM investments"
            )
        }
    assert rows == {
        "inv_btc": ("Bitcoin", "other", 0.21, 4850.0, None),
        "inv_world": ("World ETF", "etf", 112.0, 15680.0, "IE00B3RBWM25"),
        "inv_gold": ("Gold", "other", None, 900.0, None),
    }
