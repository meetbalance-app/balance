"""The two indexes of #1530 and #1378 arrive with the upgrade and leave with the downgrade, and the
planner reads each of them.

Runs the real migration chain on a throwaway file DB in a subprocess with an explicit
`DATABASE_URL`, as `test_migration_transactions_account_iban_description.py` does: in-process,
alembic would resolve the database from settings. The IBAN question is the app's own, compiled from
`normalized_counterparty_iban()`, so an index and a query that spell the expression differently
fail here instead of scanning `transactions` on an installed database.
"""

from __future__ import annotations

import os
import pathlib
import sqlite3
import subprocess
import sys

from sqlalchemy import select
from sqlalchemy.dialects import sqlite

from app.models.transaction import Transaction, normalized_counterparty_iban
from tests.alembic_template import database_at

BACKEND_DIR = pathlib.Path(__file__).resolve().parents[1]
BEFORE = "c8d2e5f1a947"
THIS = "5d2f8a1c7e30"
IBAN_INDEX = "ix_transactions_counterparty_iban_normalized"
ALIAS_INDEX = "ix_merchant_aliases_merchant_id"
ALIAS_QUESTION = "SELECT id FROM merchant_aliases WHERE merchant_id = 1"


def _alembic(db: pathlib.Path, *args: str) -> None:
    result = subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=str(BACKEND_DIR),
        env={**os.environ, "DATABASE_URL": f"sqlite+aiosqlite:///{db}"},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, f"alembic {' '.join(args)} failed:\n{result.stderr or result.stdout}"


def _iban_question() -> str:
    """The shared-IBAN count as `merchant_lookup.distinct_merchants_on_iban` asks it, value inline."""
    question = (
        select(Transaction.counterparty_name)
        .where(normalized_counterparty_iban() == "NL91ABNA0417164300")
        .distinct()
    )
    return str(question.compile(dialect=sqlite.dialect(), compile_kwargs={"literal_binds": True}))


def _read(db: pathlib.Path) -> tuple[set[str], str, str]:
    """The indexes on the two tables, and the plans of the IBAN and the alias question."""
    with sqlite3.connect(db) as conn:
        indexes = {
            row[1]
            for table in ("transactions", "merchant_aliases")
            for row in conn.execute(f"PRAGMA index_list('{table}')")
        }
        iban_plan = " ".join(str(r[3]) for r in conn.execute(f"EXPLAIN QUERY PLAN {_iban_question()}"))
        alias_plan = " ".join(str(r[3]) for r in conn.execute(f"EXPLAIN QUERY PLAN {ALIAS_QUESTION}"))
    return indexes, iban_plan, alias_plan


def test_the_indexes_arrive_are_read_and_leave(tmp_path: pathlib.Path) -> None:
    db = tmp_path / "iban_and_alias_indexes.db"
    database_at(db, BEFORE)  # the run's template: the same upgrade, built once
    indexes, iban_plan, alias_plan = _read(db)
    assert IBAN_INDEX not in indexes and ALIAS_INDEX not in indexes
    assert IBAN_INDEX not in iban_plan and ALIAS_INDEX not in alias_plan

    _alembic(db, "upgrade", THIS)
    indexes, iban_plan, alias_plan = _read(db)
    assert {IBAN_INDEX, ALIAS_INDEX} <= indexes
    assert IBAN_INDEX in iban_plan, iban_plan
    assert ALIAS_INDEX in alias_plan, alias_plan

    _alembic(db, "downgrade", BEFORE)
    indexes, _, _ = _read(db)
    assert IBAN_INDEX not in indexes and ALIAS_INDEX not in indexes
