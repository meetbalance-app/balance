"""Read-only integrity scan for stored transaction splits.

Splits (`transactions.splits`, JSON) must reconcile to their parent transaction:
each part non-zero and the same sign as the parent, the parts summing to the parent
amount within a cent, and every `category_id` referencing a real category. Historically
this was never enforced on write, so pre-existing rows may violate it.

This script REPORTS violations; it never rewrites data. It prints transaction ids and
issue types only — no amounts / financial values. Opens the DB strictly read-only.

Usage:
    uv run python -m scripts.scan_split_integrity [path/to/balance.db]
Defaults to the sqlite file in DATABASE_URL (or data/balance.db).
"""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

from app.core.config import get_settings

_TOLERANCE = 0.005


def _db_path() -> str:
    if len(sys.argv) > 1:
        return sys.argv[1]
    url = get_settings().DATABASE_URL
    # sqlite+aiosqlite:////abs/path.db  ->  /abs/path.db
    if "sqlite" in url and "///" in url:
        return url.split("///", 1)[1]
    return "data/balance.db"


def main() -> int:
    path = _db_path()
    real = Path(path).resolve()
    flags = "mode=ro" if Path(f"{real}-wal").exists() else "mode=ro&immutable=1"
    con = sqlite3.connect(f"{real.as_uri()}?{flags}", uri=True)
    try:
        known_cats = {row[0] for row in con.execute("SELECT id FROM categories")}
        rows = con.execute(
            "SELECT id, amount, splits FROM transactions WHERE splits IS NOT NULL"
        ).fetchall()
    finally:
        con.close()

    violations: list[tuple[str, str]] = []
    for tid, amount, splits_json in rows:
        try:
            parts = json.loads(splits_json) if splits_json else []
        except (ValueError, TypeError):
            violations.append((tid, "unparseable_splits"))
            continue
        if not parts:
            continue
        issues: set[str] = set()
        total = 0.0
        for part in parts:
            amt = part.get("amount")
            if amt is None or amt == 0:
                issues.add("zero_or_missing_amount")
            else:
                if amount and (amt > 0) != (amount > 0):
                    issues.add("sign_mismatch")
                total += amt
            if part.get("category_id") not in known_cats:
                issues.add("unknown_category")
        if abs(total - (amount or 0.0)) > _TOLERANCE:
            issues.add("sum_mismatch")
        if issues:
            violations.append((tid, ",".join(sorted(issues))))

    print(f"DB: {path}")
    print(f"transactions with splits: {len(rows)}")
    print(f"violations: {len(violations)}")
    for tid, issue in violations:
        print(f"  {tid}: {issue}")
    return 1 if violations else 0


if __name__ == "__main__":
    raise SystemExit(main())
