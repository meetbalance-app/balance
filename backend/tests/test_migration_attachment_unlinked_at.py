"""`transaction_attachments.unlinked_at` arrives stamped on the receipts already in the inbox, NULL on
the ones a transaction holds, keeps the triggers, and leaves with the downgrade (#1973).

Runs the real migration chain on a throwaway file DB in a subprocess with an explicit
`DATABASE_URL`, as `test_migration_hidden_on_and_kept_pot_moves.py` does. The chain to the revision
before this one runs once; each test works on a copy of that file.
"""

from __future__ import annotations

import os
import pathlib
import shutil
import sqlite3
import subprocess
import sys
from datetime import UTC, datetime, timedelta

import pytest

from tests.alembic_template import database_at

BACKEND_DIR = pathlib.Path(__file__).resolve().parents[1]
BEFORE = "77dbe0b419fe"
THIS = "baf6fcf69c55"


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


def _columns(db: pathlib.Path) -> set[str]:
    with sqlite3.connect(db) as conn:
        return {row[1] for row in conn.execute('PRAGMA table_info("transaction_attachments")')}


def _triggers(db: pathlib.Path) -> set[str]:
    with sqlite3.connect(db) as conn:
        return {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'")}


@pytest.fixture(scope="module")
def before_db(tmp_path_factory: pytest.TempPathFactory) -> pathlib.Path:
    db = tmp_path_factory.mktemp("unlinked-at-before") / "before.db"
    database_at(db, BEFORE)  # the run's template: the same upgrade, built once
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO accounts (id, iban, name, balance, currency, is_active, hidden_by_user,"
            " is_manual, is_own_account) VALUES ('acc_r', 'NL91MIG0000019731', 'Rekening', 0, 'EUR',"
            " 1, 0, 0, 1)"
        )
        conn.execute(
            "INSERT INTO transactions (id, account_id, booking_date, amount, currency,"
            " is_internal_transfer, is_manual_override, excluded_from_reports) VALUES"
            " ('t_r', 'acc_r', '2024-05-20', -12.5, 'EUR', 0, 0, 0)"
        )
        for name, txn in (("held.jpg", "'t_r'"), ("inbox.jpg", "NULL")):
            conn.execute(
                "INSERT INTO transaction_attachments (transaction_id, filename, storage_path,"
                f" content_type, file_size, ocr_status, created_at) VALUES ({txn}, '{name}',"
                f" 'data/attachments/{name}', 'image/jpeg', 3, 'unmatched', '2024-05-20 10:00:00')"
            )
    return db


@pytest.fixture
def db(before_db: pathlib.Path, tmp_path: pathlib.Path) -> pathlib.Path:
    copy = tmp_path / "copy.db"
    shutil.copy(before_db, copy)
    return copy


@pytest.mark.wall_clock("the migration runs in a child process on the real clock, the test reads the travelled one")
def test_a_receipt_in_the_inbox_gets_the_moment_and_a_held_one_none(db: pathlib.Path) -> None:
    triggers = _triggers(db)
    before = datetime.now(tz=UTC).replace(tzinfo=None, microsecond=0)
    _ok(db, "upgrade", THIS)

    with sqlite3.connect(db) as conn:
        rows = dict(conn.execute("SELECT filename, unlinked_at FROM transaction_attachments"))
        uploads = conn.execute(
            "SELECT count(*) FROM transaction_attachments WHERE created_at = '2024-05-20 10:00:00'"
        ).fetchone()
    assert rows["held.jpg"] is None
    stamped = datetime.fromisoformat(rows["inbox.jpg"])
    assert before - timedelta(seconds=1) <= stamped <= before + timedelta(minutes=5), stamped
    assert uploads == (2,), "the upload stays what it was"
    assert triggers and _triggers(db) == triggers


def test_the_downgrade_takes_the_column_away(db: pathlib.Path) -> None:
    triggers = _triggers(db)
    _ok(db, "upgrade", THIS)
    assert "unlinked_at" in _columns(db)
    _ok(db, "downgrade", BEFORE)
    assert "unlinked_at" not in _columns(db)
    assert _triggers(db) == triggers
