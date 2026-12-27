"""`accounts.closed_on` and `accounts.counts_in` arrive open and counted, keep the triggers, arrive
together or not at all, and leave with the downgrade (#1078, F21 and F41).

Runs the real migration chain on a throwaway file DB in a subprocess with an explicit
`DATABASE_URL`, as `test_migration_hidden_on_and_kept_pot_moves.py` does: in-process, alembic would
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
BEFORE = "5a3c9e7b1d24"
THIS = "c4e81d2b7a90"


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
        return {row[1] for row in conn.execute('PRAGMA table_info("accounts")')}


def _triggers(db: pathlib.Path) -> set[str]:
    with sqlite3.connect(db) as conn:
        return {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'")}


@pytest.fixture(scope="module")
def before_db(tmp_path_factory: pytest.TempPathFactory) -> pathlib.Path:
    db = tmp_path_factory.mktemp("closed-on-before") / "before.db"
    database_at(db, BEFORE)  # the run's template: the same upgrade, built once
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO accounts (id, iban, name, balance, currency, is_active, hidden_by_user,"
            " is_manual, is_own_account) VALUES ('acc_m', 'NL91MIG0000010781', 'Spaar', 5000, 'EUR',"
            " 1, 0, 1, 1)"
        )
    return db


@pytest.fixture
def db(before_db: pathlib.Path, tmp_path: pathlib.Path) -> pathlib.Path:
    copy = tmp_path / "copy.db"
    shutil.copy(before_db, copy)
    return copy


def test_an_existing_account_is_open_and_counted(db: pathlib.Path) -> None:
    triggers = _triggers(db)
    _ok(db, "upgrade", THIS)

    with sqlite3.connect(db) as conn:
        account = conn.execute(
            "SELECT id, balance, balance_minor, closed_on, counts_in FROM accounts"
        ).fetchone()
        # A row the code before this revision writes, naming neither column, is counted too.
        conn.execute(
            "INSERT INTO accounts (id, iban, name, balance, currency, is_active, hidden_by_user,"
            " is_manual, is_own_account) VALUES ('acc_n', 'NL91MIG0000010782', 'Nieuw', 10, 'EUR',"
            " 1, 0, 1, 1)"
        )
        added = conn.execute("SELECT closed_on, counts_in FROM accounts WHERE id = 'acc_n'").fetchone()
    assert account == ("acc_m", 5000.0, 500000, None, 1)
    assert added == (None, 1)
    # The money twins' triggers are all still there, and still write.
    assert triggers and _triggers(db) == triggers


def test_both_columns_arrive_or_neither_does(db: pathlib.Path) -> None:
    """The second ALTER fails on a column already there; the first is rolled back with it, so the
    run after the repair is not refused on a duplicate column."""
    with sqlite3.connect(db) as conn:
        conn.execute("ALTER TABLE accounts ADD COLUMN counts_in BOOLEAN")

    assert _alembic(db, "upgrade", THIS).returncode != 0
    assert "closed_on" not in _columns(db)

    with sqlite3.connect(db) as conn:
        conn.execute("ALTER TABLE accounts DROP COLUMN counts_in")
    _ok(db, "upgrade", THIS)
    assert {"closed_on", "counts_in"} <= _columns(db)


def test_the_downgrade_takes_both_columns_away(db: pathlib.Path) -> None:
    triggers = _triggers(db)
    _ok(db, "upgrade", THIS)
    _ok(db, "downgrade", BEFORE)
    assert {"closed_on", "counts_in"} & _columns(db) == set()
    assert _triggers(db) == triggers
