"""Split parts and saved report filters follow the ids #1301 renamed away, and so do due day and snooze (#1357).

Revision `f2b8c1d9e4a7` repointed eleven columns and deleted four old ids, but a split part and a
saved report filter hold a category id inside JSON, and those kept naming a category that no longer
existed. `b7e3d9a1c5f2` repoints them. And `_carry_over` copied every column of a renamed row but the
target's due day and snooze; it copies those now. Both run here on a file database, through Alembic,
the way an install upgrades.
"""
from __future__ import annotations

import json
import os
import pathlib
import sqlite3
import subprocess
import sys

from tests.alembic_template import database_at

BACKEND = pathlib.Path(__file__).resolve().parents[1]


def _alembic(db: pathlib.Path, target: str) -> None:
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", target],
        cwd=BACKEND,
        env={**os.environ, "DATABASE_URL": f"sqlite+aiosqlite:///{db}"},
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stderr or result.stdout


def _dead_ids(conn: sqlite3.Connection) -> list[str]:
    categories = {row[0] for row in conn.execute("SELECT id FROM categories")}

    def ids(value: object) -> set[str]:
        found: set[str] = set()
        if isinstance(value, dict):
            for key, item in value.items():
                if key == "category_id" and isinstance(item, str):
                    found.add(item)
                elif key.endswith("category_ids") and isinstance(item, list):
                    found.update(x for x in item if isinstance(x, str))
                else:
                    found |= ids(item)
        elif isinstance(value, list):
            for item in value:
                found |= ids(item)
        return found

    dead: list[str] = []
    for table, column in (("transactions", "splits"), ("report_templates", "config_json"),
                          ("report_template_versions", "config_json")):
        for (raw,) in conn.execute(f"SELECT {column} FROM {table} WHERE {column} IS NOT NULL"):  # noqa: S608 — constant table names
            dead += sorted(ids(json.loads(raw)) - categories)
    return dead


def test_split_parts_and_report_filters_follow_the_rename(tmp_path: pathlib.Path) -> None:
    db = tmp_path / "upgraded.db"
    database_at(db, "7c4e2a9f1b36")  # the run's template: the same upgrade, built once
    with sqlite3.connect(db) as conn:
        conn.execute("INSERT INTO accounts (id, iban, name, balance, currency, is_active, hidden_by_user, is_manual, "
                     "is_own_account) VALUES ('acc1357', 'NL00TEST0000013570', 'Current', 0, 'EUR', 1, 0, 0, 1)")
        splits = [{"category_id": "cat_bouwdepot", "amount": -60.0}, {"category_id": "cat_groceries", "amount": -40.0}]
        conn.execute("INSERT INTO transactions (id, account_id, booking_date, amount, currency, splits) "
                     "VALUES ('t1357', 'acc1357', '2026-09-01', -100.0, 'EUR', ?)", (json.dumps(splits),))
        conn.execute("INSERT INTO auth_users (id, username, password_hash) VALUES (1357, 'u1357', 'x')")
        config = {"filters": {"exclude_category_ids": ["cat_particulier", "cat_groceries"]},
                  "widgets": [{"datasource": {"filters": {"category_id": "cat_verbouwing"}}}]}
        conn.execute("INSERT INTO report_templates (id, user_id, name, config_json, is_system, is_favorite) "
                     "VALUES ('tpl1357', 1357, 'Report 1357', ?, 0, 0)", (json.dumps(config),))
        conn.commit()
        assert _dead_ids(conn) == ["cat_bouwdepot", "cat_particulier", "cat_verbouwing"]

    _alembic(db, "5a3c9e7b1d24")  # v0.4.0's head: from before it, a run to head is refused (#1911)
    _alembic(db, "head")
    with sqlite3.connect(db) as conn:
        assert _dead_ids(conn) == []
        (raw,) = conn.execute("SELECT splits FROM transactions WHERE id = 't1357'").fetchone()
        assert [p["category_id"] for p in json.loads(raw)] == ["cat_construction_deposit", "cat_groceries"]


def test_a_renamed_category_keeps_its_due_day_and_snooze(tmp_path: pathlib.Path) -> None:
    db = tmp_path / "carried.db"
    database_at(db, "8a2f4c6e9b1d")  # the run's template: the same upgrade, built once
    with sqlite3.connect(db) as conn:
        conn.execute("INSERT INTO categories (id, name, monthly_budget, is_system, is_excluded_from_cashflow, "
                     "is_archived, rollover_enabled, created_at, updated_at, target_due_day, target_snoozed_month) "
                     "VALUES ('cat_bouwdepot', 'Bouwdepot', 0, 0, 1, 0, 0, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, "
                     "15, '2026-10')")
        conn.commit()
    _alembic(db, "f2b8c1d9e4a7")
    with sqlite3.connect(db) as conn:
        row = conn.execute("SELECT target_due_day, target_snoozed_month FROM categories "
                           "WHERE id = 'cat_construction_deposit'").fetchone()
    assert row == (15, "2026-10")
