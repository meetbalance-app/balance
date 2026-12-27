"""`app/data/shipped_categories.py` IS the tree the migrations build — measured, not asserted.

Runs `alembic upgrade head` on an empty file database, the way a fresh install gets its tree, and
compares every row with the list the demo seeder and the demo gate read. A new leaf in a
migration that is not on the list, or a row on the list no migration writes, is a red here.
"""
from __future__ import annotations

import os
import pathlib
import sqlite3
import subprocess
import sys

from app.data.shipped_categories import EXCLUDED_FROM_CASHFLOW, SHIPPED_CATEGORIES


def test_the_list_and_the_migrations_agree(tmp_path: pathlib.Path) -> None:
    db = tmp_path / "fresh.db"
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=pathlib.Path(__file__).resolve().parents[1],
        env={**os.environ, "DATABASE_URL": f"sqlite+aiosqlite:///{db}"},
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stderr or result.stdout
    with sqlite3.connect(db) as conn:
        migrated = {
            (r[0], r[1], r[2], r[3], bool(r[4]))
            for r in conn.execute("SELECT id, name, parent_id, icon, is_system FROM categories")
        }
        excluded = {
            r[0] for r in conn.execute("SELECT id FROM categories WHERE is_excluded_from_cashflow")
        }
    listed = set(SHIPPED_CATEGORIES)
    assert listed - migrated == set(), f"on the list, not in the migrations: {sorted(listed - migrated)}"
    assert migrated - listed == set(), f"in the migrations, not on the list: {sorted(migrated - listed)}"
    # THE EXCLUSIONS TOO (#1360): the demo seeder and the erase script both read
    # `EXCLUDED_FROM_CASHFLOW` as "what a fresh install starts with", so the list is held to what
    # the migrations write, not to what somebody remembered.
    assert excluded == EXCLUDED_FROM_CASHFLOW, f"excluded on a fresh install: {sorted(excluded)}"
