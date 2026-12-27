"""The composite index for the double-import scan exists after the upgrade, and the planner uses it (#847).

Runs the real migration chain on a throwaway file DB in a subprocess with an explicit
`DATABASE_URL` — in-process, alembic would resolve the database from settings. A row goes in at
the revision before this one; after the upgrade the row is untouched, the index is listed, and
`EXPLAIN QUERY PLAN` for the IBAN half of the scan names it — which is the whole reason it exists.
"""

from __future__ import annotations

import os
import pathlib
import sqlite3
import subprocess
import sys

from tests.alembic_template import database_at

BACKEND_DIR = pathlib.Path(__file__).resolve().parents[1]
BEFORE = "ffffc42d8a84"
THIS = "c847a1b2d3e4"
INDEX = "ix_transactions_account_iban_description"

IBAN_HALF = """
    SELECT t1.id, t2.id FROM transactions AS t1 JOIN transactions AS t2
      ON t1.account_id = t2.account_id
     AND t1.counterparty_iban = t2.counterparty_iban
     AND t1.description = t2.description
     AND t1.id < t2.id
"""


def _alembic(db: pathlib.Path, *args: str) -> None:
    result = subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=str(BACKEND_DIR),
        env={**os.environ, "DATABASE_URL": f"sqlite+aiosqlite:///{db}"},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, f"alembic {' '.join(args)} failed:\n{result.stderr or result.stdout}"


def test_the_index_arrives_and_the_scan_reads_it(tmp_path: pathlib.Path) -> None:
    db = tmp_path / "account_iban_description.db"
    database_at(db, BEFORE)  # the run's template: the same upgrade, built once
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO accounts (id, iban, name, balance, currency, is_active, is_manual, is_own_account)"
            " VALUES ('acc_m', 'NL91MIG0000000001', 'Betaal', 12.5, 'EUR', 1, 0, 1)"
        )
        conn.execute(
            "INSERT INTO transactions (id, account_id, booking_date, amount, currency, counterparty_iban,"
            " description, is_internal_transfer, is_manual_override, created_at, updated_at)"
            " VALUES ('txn_m', 'acc_m', '2018-04-12', -25.0, 'EUR', 'NL91ABNA0417164300', 'Krant',"
            " 0, 0, '2026-06-13 11:00:00', '2026-06-13 11:00:00')"
        )

    _alembic(db, "upgrade", THIS)

    with sqlite3.connect(db) as conn:
        row = conn.execute("SELECT id, account_id, amount, description FROM transactions").fetchone()
        indexes = {r[1] for r in conn.execute("PRAGMA index_list('transactions')")}
        plan = " ".join(str(r[3]) for r in conn.execute(f"EXPLAIN QUERY PLAN {IBAN_HALF}"))
    assert row == ("txn_m", "acc_m", -25.0, "Krant")
    assert INDEX in indexes
    assert INDEX in plan, plan
