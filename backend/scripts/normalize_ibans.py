"""
Normalize IBAN formatting in the local SQLite database.

What this script does:
- accounts.iban: remove whitespace and uppercase
- transactions.counterparty_iban: remove whitespace and uppercase

Safety:
- Default mode is dry-run (no writes)
- Detects account IBAN uniqueness conflicts before writing

Usage:
  cd /opt/balance/backend
  python3 -m scripts.normalize_ibans
  python3 -m scripts.normalize_ibans --apply
"""

from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path


def normalize_iban(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = "".join(value.split()).upper()
    return normalized or None


def run(db_path: Path, apply: bool) -> int:
    if not db_path.exists():
        print(f"ERROR: Database not found: {db_path}")
        return 1

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    try:
        cur.execute("SELECT id, iban FROM accounts")
        accounts = cur.fetchall()

        account_updates: list[tuple[str, str]] = []
        target_to_ids: dict[str, list[str]] = {}

        for row in accounts:
            account_id = row["id"]
            old_iban = row["iban"]
            new_iban = normalize_iban(old_iban)

            if new_iban is None:
                continue

            target_to_ids.setdefault(new_iban, []).append(account_id)
            if old_iban != new_iban:
                account_updates.append((new_iban, account_id))

        conflicts: list[tuple[str, list[str]]] = []
        for iban, ids in target_to_ids.items():
            unique_ids = sorted(set(ids))
            if len(unique_ids) > 1:
                conflicts.append((iban, unique_ids))

        if conflicts:
            print("ERROR: IBAN uniqueness conflicts detected after normalization:")
            for iban, ids in conflicts:
                print(f"  {iban}: {', '.join(ids)}")
            print("No changes applied.")
            return 2

        cur.execute("SELECT id, counterparty_iban FROM transactions WHERE counterparty_iban IS NOT NULL")
        txns = cur.fetchall()
        txn_updates: list[tuple[str, str]] = []
        for row in txns:
            txn_id = row["id"]
            old_iban = row["counterparty_iban"]
            new_iban = normalize_iban(old_iban)
            if new_iban and old_iban != new_iban:
                txn_updates.append((new_iban, txn_id))

        print("Plan:")
        print(f"  accounts updates: {len(account_updates)}")
        print(f"  transactions updates: {len(txn_updates)}")

        if not apply:
            print("Dry-run complete. No changes written.")
            return 0

        cur.execute("BEGIN")

        for new_iban, account_id in account_updates:
            cur.execute(
                "UPDATE accounts SET iban = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (new_iban, account_id),
            )

        for new_iban, txn_id in txn_updates:
            cur.execute(
                "UPDATE transactions SET counterparty_iban = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (new_iban, txn_id),
            )

        conn.commit()
        print("Apply complete.")
        return 0

    except Exception as exc:  # pragma: no cover
        conn.rollback()
        print(f"ERROR: {exc}")
        return 1
    finally:
        conn.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Normalize IBAN formatting in SQLite data")
    parser.add_argument(
        "--db",
        default="data/balance.db",
        help="Path to SQLite DB file (default: data/balance.db)",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Write changes to database (default: dry-run)",
    )
    args = parser.parse_args()

    return run(Path(args.db), apply=args.apply)


if __name__ == "__main__":
    raise SystemExit(main())
