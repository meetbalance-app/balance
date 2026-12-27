"""`account_hide_periods` carries over the one hide day on file, arrives with its backfill or not
at all, and leaves with the downgrade (#1974).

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

from app.core.timezone import today_local
from tests.alembic_template import database_at

BACKEND_DIR = pathlib.Path(__file__).resolve().parents[1]
BEFORE = "0e946cf7605d"
THIS = "77dbe0b419fe"

#: (id, hidden_by_user, is_active, hidden_on) as the column of ed9f2d47b0b5 left them.
ACCOUNTS = [
    ("acc_hid", 1, 1, "2026-09-20"),  # hidden now, on a day on file
    ("acc_back", 0, 1, "2026-09-20"),  # restored since
    ("acc_old_back", 0, 1, "0001-01-01"),  # restored from a hide before that column
    ("acc_old_again", 1, 1, "0001-01-01"),  # and hidden again since
    ("acc_old", 1, 1, None),  # hidden before that column
    ("acc_off", 0, 0, None),  # switched off
    ("acc_plain", 0, 1, None),  # counted all along
]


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


def _tables(db: pathlib.Path) -> set[str]:
    with sqlite3.connect(db) as conn:
        return {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


@pytest.fixture(scope="module")
def before_db(tmp_path_factory: pytest.TempPathFactory) -> pathlib.Path:
    db = tmp_path_factory.mktemp("hide-periods-before") / "before.db"
    database_at(db, BEFORE)  # the run's template: the same upgrade, built once
    with sqlite3.connect(db) as conn:
        for n, (account_id, hidden, active, hidden_on) in enumerate(ACCOUNTS):
            conn.execute(
                "INSERT INTO accounts (id, iban, name, balance, currency, is_active,"
                " hidden_by_user, hidden_on, is_manual, is_own_account)"
                " VALUES (?, ?, ?, 5000, 'EUR', ?, ?, ?, 0, 1)",
                (account_id, f"NL91MIG000001974{n}", account_id, active, hidden, hidden_on),
            )
    return db


@pytest.fixture
def db(before_db: pathlib.Path, tmp_path: pathlib.Path) -> pathlib.Path:
    copy = tmp_path / "copy.db"
    shutil.copy(before_db, copy)
    return copy


@pytest.mark.wall_clock("the migration runs in a child process on the real clock, the test reads the travelled one")
def test_the_one_day_on_file_becomes_a_period(db: pathlib.Path) -> None:
    """Hidden now on a day on file: open since that day. Restored since: from that day, or from the
    mark, to the day of the migration. Nothing else has a day, so nothing else has a period."""
    first = today_local().isoformat()
    _ok(db, "upgrade", THIS)
    last = today_local().isoformat()

    with sqlite3.connect(db) as conn:
        periods = conn.execute(
            "SELECT account_id, hidden_on, restored_on FROM account_hide_periods"
            " ORDER BY account_id"
        ).fetchall()
    assert [(account_id, hidden_on) for account_id, hidden_on, _back in periods] == [
        ("acc_back", "2026-09-20"),
        ("acc_hid", "2026-09-20"),
        ("acc_old_back", "0001-01-01"),
    ]
    back = {account_id: restored_on for account_id, _hidden_on, restored_on in periods}
    assert back["acc_hid"] is None
    assert back["acc_back"] == back["acc_old_back"] and back["acc_back"] in {first, last}


def test_the_table_arrives_with_its_backfill_or_not_at_all(db: pathlib.Path) -> None:
    """The index fails on a name already taken; the table made before it goes back with it, so the
    run after the repair is not refused on a table already there."""
    with sqlite3.connect(db) as conn:
        conn.execute("CREATE INDEX ix_account_hide_periods_account_id ON accounts (id)")

    assert _alembic(db, "upgrade", THIS).returncode != 0
    assert "account_hide_periods" not in _tables(db)

    with sqlite3.connect(db) as conn:
        conn.execute("DROP INDEX ix_account_hide_periods_account_id")
    _ok(db, "upgrade", THIS)
    assert "account_hide_periods" in _tables(db)


def test_the_downgrade_takes_the_table_away(db: pathlib.Path) -> None:
    _ok(db, "upgrade", THIS)
    _ok(db, "downgrade", BEFORE)
    assert "account_hide_periods" not in _tables(db)
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT COUNT(*) FROM accounts").fetchone() == (len(ACCOUNTS),)
