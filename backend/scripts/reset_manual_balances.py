"""
Bulk reset manual account balances from a JSON mapping.

Safety:
- Default mode is dry-run (no writes)
- Updates only accounts with is_manual = 1
- Fails on unresolved keys or duplicate/conflicting targets

Accepted input JSON formats:
1) Object mapping account key -> balance
   {
     "acc_123": 1000.0,
     "NL91 ABNA 0417 1643 00": 250.5
   }

2) List of objects
   [
     {"account_id": "acc_123", "balance": 1000.0},
     {"iban": "NL91ABNA0417164300", "balance": 250.5}
   ]

3) Wrapper object with "accounts"
   {
     "accounts": [
       {"account_id": "acc_123", "balance": 1000.0},
       {"iban": "NL91ABNA0417164300", "balance": 250.5}
     ]
   }

Usage:
  cd /opt/balance/backend
  python3 -m scripts.reset_manual_balances --input /tmp/manual_balances.json
  python3 -m scripts.reset_manual_balances --input /tmp/manual_balances.json --apply
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sqlite3
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

# ONE DEFINITION OF THE LOCAL DAY. This script is deliberately app-free everywhere else (raw
# sqlite3, no ORM), but the anchor it writes is compared against `booking_date` by the transfer
# pass, and a second reading of "today" here would be a second timezone (#626). ONE RULE FOR THE
# TWIN: the balance's `*_minor` twin is written by the money triggers' own SQL (#1852).
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.core.timezone import today_local  # noqa: E402
from app.models.money_minor_triggers import MONEY_COLUMNS, currency_sql, minor_sql  # noqa: E402 — after the sys.path line above

BALANCE = next(col for col in MONEY_COLUMNS if (col.table, col.column) == ("accounts", "balance"))


@dataclass(frozen=True)
class IncomingUpdate:
    source_type: str
    source_key: str
    target_balance: Decimal


@dataclass(frozen=True)
class AccountRow:
    id: str
    name: str
    iban: str | None
    is_manual: int
    balance: Decimal


def normalize_iban(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = "".join(value.split()).upper()
    return normalized or None


def parse_decimal(value: Any, *, field: str) -> Decimal:
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"Invalid decimal for {field}: {value!r}") from exc


def _updates_from_mapping(payload: dict[str, Any]) -> list[IncomingUpdate]:
    updates: list[IncomingUpdate] = []
    for key, value in payload.items():
        updates.append(
            IncomingUpdate(
                source_type="key",
                source_key=str(key),
                target_balance=parse_decimal(value, field=f"balance[{key}]"),
            )
        )
    return updates


def _updates_from_list(payload: list[Any]) -> list[IncomingUpdate]:
    updates: list[IncomingUpdate] = []
    for idx, item in enumerate(payload, start=1):
        if not isinstance(item, dict):
            raise ValueError(f"Entry #{idx} must be an object")

        balance_raw = item.get("balance")
        if balance_raw is None:
            raise ValueError(f"Entry #{idx} missing 'balance'")
        balance = parse_decimal(balance_raw, field=f"entry[{idx}].balance")

        account_id = item.get("account_id")
        iban = item.get("iban")

        if account_id:
            updates.append(
                IncomingUpdate(
                    source_type="account_id",
                    source_key=str(account_id),
                    target_balance=balance,
                )
            )
            continue

        if iban:
            updates.append(
                IncomingUpdate(
                    source_type="iban",
                    source_key=str(iban),
                    target_balance=balance,
                )
            )
            continue

        raise ValueError(f"Entry #{idx} must include either 'account_id' or 'iban'")
    return updates


def load_updates(path: Path) -> list[IncomingUpdate]:
    if not path.exists():
        raise ValueError(f"Input file not found: {path}")

    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON in {path}: {exc}") from exc

    if isinstance(payload, dict):
        if "accounts" in payload:
            accounts = payload["accounts"]
            if not isinstance(accounts, list):
                raise ValueError("'accounts' must be a list")
            updates = _updates_from_list(accounts)
            extra_balances = payload.get("balances")
            if extra_balances is not None:
                if not isinstance(extra_balances, dict):
                    raise ValueError("'balances' must be an object when provided")
                updates.extend(_updates_from_mapping(extra_balances))
            return updates
        return _updates_from_mapping(payload)

    if isinstance(payload, list):
        return _updates_from_list(payload)

    raise ValueError("Input JSON must be an object or list")


def load_manual_accounts(conn: sqlite3.Connection) -> list[AccountRow]:
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    cur.execute(
        """
        SELECT id, name, iban, is_manual, balance
        FROM accounts
        WHERE is_active = 1
          AND is_own_account = 1
          AND is_manual = 1
        ORDER BY name
        """
    )
    rows = cur.fetchall()
    return [
        AccountRow(
            id=row["id"],
            name=row["name"],
            iban=row["iban"],
            is_manual=int(row["is_manual"]),
            balance=Decimal(str(row["balance"])),
        )
        for row in rows
    ]


def resolve_targets(
    updates: list[IncomingUpdate],
    accounts: list[AccountRow],
) -> tuple[dict[str, tuple[IncomingUpdate, Decimal]], list[str]]:
    by_id = {a.id: a for a in accounts}
    by_iban = {
        normalize_iban(a.iban): a
        for a in accounts
        if normalize_iban(a.iban) is not None
    }

    resolved: dict[str, tuple[IncomingUpdate, Decimal]] = {}
    errors: list[str] = []

    for update in updates:
        target: AccountRow | None = None

        if update.source_type == "account_id":
            target = by_id.get(update.source_key)
        elif update.source_type == "iban":
            target = by_iban.get(normalize_iban(update.source_key))
        else:
            target = by_id.get(update.source_key)
            if target is None:
                target = by_iban.get(normalize_iban(update.source_key))

        if target is None:
            errors.append(
                f"No active manual own account found for {update.source_type}:{update.source_key}"
            )
            continue

        existing = resolved.get(target.id)
        if existing is not None and existing[1] != update.target_balance:
            errors.append(
                "Conflicting target balances for account "
                f"{target.id}: {existing[1]} vs {update.target_balance}"
            )
            continue

        resolved[target.id] = (update, update.target_balance)

    return resolved, errors


def write_audit_csv(
    logs_dir: Path,
    *,
    note: str,
    run_at_iso: str,
    account_rows: list[tuple[AccountRow, IncomingUpdate, Decimal]],
) -> Path:
    logs_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(tz=UTC).strftime("%Y%m%d_%H%M%S")
    out = logs_dir / f"manual_balance_reset_{stamp}.csv"

    # PRIVATE FROM THE MOMENT IT EXISTS (#1596): names, IBANs and balances, and `out.open` gave
    # the file whatever the shell's umask allowed, 0644 under the usual 022.
    fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with open(fd, "w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow([
            "run_at_utc",
            "note",
            "account_id",
            "name",
            "iban",
            "before_balance",
            "after_balance",
            "source_type",
            "source_key",
        ])
        for account, incoming, new_balance in account_rows:
            writer.writerow([
                run_at_iso,
                note,
                account.id,
                account.name,
                account.iban or "",
                str(account.balance),
                str(new_balance),
                incoming.source_type,
                incoming.source_key,
            ])

    return out


def run(db_path: Path, input_path: Path, apply: bool, note: str) -> int:
    updates = load_updates(input_path)
    if not updates:
        print("No updates found in input JSON.")
        return 2

    if not db_path.exists():
        print(f"ERROR: Database not found: {db_path}")
        return 1

    conn = sqlite3.connect(db_path)
    try:
        accounts = load_manual_accounts(conn)
        resolved, errors = resolve_targets(updates, accounts)
        if errors:
            print("ERROR: Input validation failed:")
            for err in errors:
                print(f"  - {err}")
            print("No changes applied.")
            return 2

        account_by_id = {a.id: a for a in accounts}
        changes: list[tuple[AccountRow, IncomingUpdate, Decimal]] = []
        noops = 0
        for account_id, (incoming, new_balance) in sorted(resolved.items()):
            account = account_by_id[account_id]
            if account.balance == new_balance:
                noops += 1
                continue
            changes.append((account, incoming, new_balance))

        print(f"Manual accounts found: {len(accounts)}")
        print(f"Requested updates:    {len(updates)}")
        print(f"Resolved targets:     {len(resolved)}")
        print(f"Balance changes:      {len(changes)}")
        print(f"No-op targets:        {noops}")

        if changes:
            print("\nPlan:")
            for account, incoming, new_balance in changes:
                print(
                    "  - "
                    f"{account.name} ({account.id}): {account.balance} -> {new_balance} "
                    f"[{incoming.source_type}:{incoming.source_key}]"
                )

        if not apply:
            print("\nDry-run complete. No changes written.")
            return 0

        if not changes:
            print("\nNothing to apply.")
            return 0

        run_at_iso = datetime.now(tz=UTC).isoformat(timespec="seconds")

        cur = conn.cursor()
        cur.execute("BEGIN")
        for account, _, new_balance in changes:
            cur.execute(
                """
                UPDATE accounts
                SET balance = ?, balance_as_of = ?, updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (str(new_balance), today_local().isoformat(), account.id),
            )
            # The twin by the triggers' own rule, over the figure as stored: a raw UPDATE passes no
            # writer event, and once the triggers are dropped nothing else writes it (#1852).
            cur.execute(
                f"UPDATE accounts SET balance_minor = {minor_sql('balance', currency_sql(BALANCE, 'accounts'))} "  # noqa: S608 — SQL from MONEY_COLUMNS
                "WHERE id = ?",
                (account.id,),
            )
        conn.commit()

        logs_dir = db_path.parent.parent / "logs"
        audit_path = write_audit_csv(
            logs_dir,
            note=note,
            run_at_iso=run_at_iso,
            account_rows=changes,
        )
        print(f"\nApply complete. Audit written to: {audit_path}")
        return 0

    except Exception as exc:  # pragma: no cover
        conn.rollback()
        print(f"ERROR: {exc}")
        return 1
    finally:
        conn.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Bulk reset balances for manual accounts")
    parser.add_argument(
        "--input",
        required=True,
        help="Path to input JSON with target balances",
    )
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
    parser.add_argument(
        "--note",
        default="manual balance restore",
        help="Short audit note stored in CSV log",
    )
    args = parser.parse_args()

    return run(
        db_path=Path(args.db),
        input_path=Path(args.input),
        apply=args.apply,
        note=args.note,
    )


if __name__ == "__main__":
    raise SystemExit(main())
