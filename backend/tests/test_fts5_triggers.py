"""Regression: the transactions FTS5 sync triggers must exist at head.

Migration 037's ``batch_alter_table("transactions")`` recreated the table and
silently dropped the ``transactions_fts_ai/_ad/_au`` triggers (restored by
``a820038179d6``). Without them, newly-synced transactions stop being indexed for
search. This guards against any future ``batch_alter_table("transactions")`` doing
the same — the migration that adds the column must also re-create these triggers.

Runs the real migration chain on a throwaway file DB (the in-memory test DB never
creates the FTS table, which is raw-SQL migration state, not ORM metadata).
"""
from __future__ import annotations

import os
import pathlib
import sqlite3
import subprocess

import pytest

from tests.alembic_template import database_at

BACKEND_DIR = pathlib.Path(__file__).resolve().parents[1]
_FTS_TRIGGERS = ["transactions_fts_ad", "transactions_fts_ai", "transactions_fts_au"]


def test_fts5_triggers_present_at_head(tmp_path: pathlib.Path) -> None:
    db = tmp_path / "fts_migtest.db"
    env = {**os.environ, "DATABASE_URL": f"sqlite+aiosqlite:///{db}"}
    result = subprocess.run(
        ["uv", "run", "alembic", "upgrade", "head"],
        cwd=str(BACKEND_DIR),
        env=env,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, f"alembic upgrade head failed:\n{result.stderr or result.stdout}"

    conn = sqlite3.connect(db)
    try:
        has_fts = conn.execute(
            "SELECT count(*) FROM sqlite_master WHERE type='table' AND name='transactions_fts'"
        ).fetchone()[0]
        if not has_fts:
            pytest.skip("FTS5 not available in this SQLite build")
        triggers = sorted(
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='trigger' AND name LIKE 'transactions_fts%'"
            )
        )
    finally:
        conn.close()

    assert triggers == _FTS_TRIGGERS, (
        f"FTS sync triggers missing at head (got {triggers}). A "
        "batch_alter_table('transactions') migration likely dropped them without "
        "re-creating — transaction search will silently miss newly-synced rows."
    )


def test_fts5_index_survives_insert_update_delete(tmp_path: pathlib.Path) -> None:
    """A text-column UPDATE must keep the FTS index consistent — not raise "SQL logic
    error". (The 032 triggers used the external-content 'delete' command on a content
    table, which errored on every update/delete; fixed to delete-by-rowid.)"""
    db = tmp_path / "fts_writetest.db"
    # `uv run alembic upgrade head` on an empty database, as the test above runs it: the run's
    # template (`tests/alembic_template.py`), built by that command once.
    database_at(db, "head", command=("uv", "run", "alembic"))

    conn = sqlite3.connect(db)
    try:
        has_fts = conn.execute(
            "SELECT count(*) FROM sqlite_master WHERE type='table' AND name='transactions_fts'"
        ).fetchone()[0]
        if not has_fts:
            pytest.skip("FTS5 not available in this SQLite build")

        def search(term: str) -> list[str]:
            return [
                r[0]
                for r in conn.execute(
                    "SELECT id FROM transactions_fts WHERE transactions_fts MATCH ?", (term,)
                )
            ]

        conn.execute(
            "INSERT INTO transactions (id, account_id, booking_date, amount, currency, "
            "counterparty_name, description, is_internal_transfer, created_at, updated_at) "
            "VALUES ('t1', 1, '2026-06-01', -10.0, 'EUR', 'Akboga via Tikkie', 'SEPA iDEAL', 0, "
            "'2026-06-01T00:00:00', '2026-06-01T00:00:00')"
        )
        conn.commit()
        assert search("Akboga") == ["t1"]  # indexed on insert

        # The operation that used to raise "SQL logic error":
        conn.execute("UPDATE transactions SET counterparty_name='Vinted' WHERE id='t1'")
        conn.commit()
        assert search("Vinted") == ["t1"]  # re-indexed to the new name
        assert search("Tikkie") == []  # old text dropped from the index

        conn.execute("DELETE FROM transactions WHERE id='t1'")
        conn.commit()
        assert search("Vinted") == []  # delete removes it from the index
    finally:
        conn.close()
