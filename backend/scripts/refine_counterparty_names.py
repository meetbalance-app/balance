"""Backfill cleaner counterparty names from the structured SEPA remittance (#9).

The sync path now recovers the full, clean counterparty name from the bank remittance
(un-truncated ``Naam:``; iDEAL/Wero ``via <bank> Betaalverzoek`` tag stripped). Existing
rows were stored before that, so this re-derives the name from each transaction's stored
``raw_payload.remittance_information`` (preferred) or ``description`` and updates it where
it improves. After applying, re-run categorisation so the cleaner names take effect
(happens automatically on the next sync, or run it explicitly).

Safety: dry-run by default (no writes); pass ``--apply`` to commit. Manual-override rows
keep their category regardless — only the counterparty name is touched.

Usage:
  cd /opt/balance/backend
  python3 -m scripts.refine_counterparty_names
  python3 -m scripts.refine_counterparty_names --apply
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path

from app.services.sepa_remittance import refine_counterparty_name

DEFAULT_DB = Path(__file__).resolve().parents[1] / "data" / "balance.db"


def run(db_path: Path, apply: bool, limit_samples: int = 25) -> int:
    if not db_path.exists():
        print(f"ERROR: Database not found: {db_path}")
        return 1

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    rows = cur.execute(
        "SELECT id, counterparty_name, description, raw_payload FROM transactions"
    ).fetchall()

    changed: list[tuple[str, str, str]] = []  # (id, old, new)
    for row in rows:
        old = row["counterparty_name"]
        remittance = None
        if row["raw_payload"]:
            try:
                remittance = (json.loads(row["raw_payload"]) or {}).get("remittance_information")
            except (json.JSONDecodeError, TypeError):
                remittance = None
        new = refine_counterparty_name(old, remittance, row["description"])
        if new and new != old:
            changed.append((row["id"], old or "", new))

    print(f"Scanned {len(rows)} transactions; {len(changed)} name(s) would improve.")
    for _id, old, new in changed[:limit_samples]:
        print(f"  {old!r:42} ->  {new!r}")
    if len(changed) > limit_samples:
        print(f"  … and {len(changed) - limit_samples} more.")

    if not apply:
        print("\nDry-run (no writes). Re-run with --apply to commit.")
        conn.close()
        return 0

    cur.executemany(
        "UPDATE transactions SET counterparty_name = ? WHERE id = ?",
        [(new, _id) for _id, _old, new in changed],
    )
    conn.commit()
    conn.close()
    print(f"\nApplied {len(changed)} name update(s).")
    print("Next: re-run categorisation (next sync does this automatically) so the cleaner "
          "names re-classify the previously uncategorised tail.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB, help="Path to balance.db")
    parser.add_argument("--apply", action="store_true", help="Commit the updates (default: dry-run)")
    args = parser.parse_args()
    return run(args.db, args.apply)


if __name__ == "__main__":
    raise SystemExit(main())
