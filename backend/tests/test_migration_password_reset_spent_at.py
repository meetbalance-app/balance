"""`auth_password_reset_tokens.spent_at` arrives NULL on the links already stored, so none of them
opens setup, and leaves with the downgrade (#2628).

Runs the real migration chain on a throwaway file DB in a subprocess with an explicit
`DATABASE_URL`, as `test_migration_attachment_unlinked_at.py` does. The chain to the revision before
this one runs once; each test works on a copy of that file.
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
BEFORE = "3cf64308e8ee"
THIS = "3d29d02c7a03"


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
        return {row[1] for row in conn.execute('PRAGMA table_info("auth_password_reset_tokens")')}


@pytest.fixture(scope="module")
def before_db(tmp_path_factory: pytest.TempPathFactory) -> pathlib.Path:
    db = tmp_path_factory.mktemp("spent-at-before") / "before.db"
    database_at(db, BEFORE)  # the run's template: the same upgrade, built once
    with sqlite3.connect(db) as conn:
        # A `full` link ended before this revision: whether it was spent or revoked is not stored.
        conn.execute(
            "INSERT INTO auth_password_reset_tokens (token_hash, scope, created_at, expires_at,"
            " ended_at, failures) VALUES ('" + "0" * 64 + "', 'full', '2026-10-30 10:00:00',"
            " '2026-10-30 11:00:00', '2026-10-30 10:05:00', 0)"
        )
    return db


@pytest.fixture
def db(before_db: pathlib.Path, tmp_path: pathlib.Path) -> pathlib.Path:
    copy = tmp_path / "copy.db"
    shutil.copy(before_db, copy)
    return copy


def test_a_link_ended_before_the_column_counts_as_not_spent(db: pathlib.Path) -> None:
    _ok(db, "upgrade", THIS)
    with sqlite3.connect(db) as conn:
        rows = conn.execute("SELECT scope, ended_at, spent_at FROM auth_password_reset_tokens").fetchall()
    assert rows == [("full", "2026-10-30 10:05:00", None)]


def test_the_downgrade_takes_the_column_away(db: pathlib.Path) -> None:
    _ok(db, "upgrade", THIS)
    assert "spent_at" in _columns(db)
    _ok(db, "downgrade", BEFORE)
    assert "spent_at" not in _columns(db)
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT count(*) FROM auth_password_reset_tokens").fetchone() == (1,)
