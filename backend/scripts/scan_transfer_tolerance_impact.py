"""Read-only scan: does introducing the MONEY_EPSILON (half-cent) tolerance in
the internal-transfer matcher change ANY pairing on real data?

It answers two questions against a **scratch copy** of a live DB (never the live file):

  1. Do all *currently* matched pairs have legs whose magnitudes are exactly equal? If so, the
     old exact `==` and the new tolerance rule agree on them — nothing that is paired today
     un-pairs.
  2. Would the tolerance create any *new* pairing? It replays the matcher's candidate search
     (same 3-bucket, same-window, opposite-sign, own-account constraints) and counts credit
     legs whose amount differs from the debit's expected amount by a value in the OPEN interval
     (0, MONEY_EPSILON) — i.e. pairs that only the new rule (not the old `==`) would link. Zero
     means the change is a behavioural no-op on this data.

Usage:  python scripts/scan_transfer_tolerance_impact.py <scratch_db_path> [window_days]
The DB is opened read-only (immutable URI); the script never writes.
"""
from __future__ import annotations

import sqlite3
import sys
from collections import defaultdict
from datetime import date

# Kept in lockstep with app.core.constants.MONEY_EPSILON — import to avoid drift when run
# from within the backend venv; fall back to the literal if run standalone.
try:
    from app.core.constants import MONEY_EPSILON
except Exception:  # pragma: no cover - standalone invocation
    MONEY_EPSILON = 0.005

DEFAULT_WINDOW_DAYS = 2


def _parse_date(value: str) -> date:
    return date.fromisoformat(value[:10])


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    db_path = sys.argv[1]
    window = int(sys.argv[2]) if len(sys.argv) > 2 else DEFAULT_WINDOW_DAYS

    conn = sqlite3.connect(f"file:{db_path}?immutable=1", uri=True)
    conn.row_factory = sqlite3.Row

    own_accounts = {
        r["id"]
        for r in conn.execute(
            "SELECT id FROM accounts WHERE is_active = 1 AND is_own_account = 1"
        )
    }

    txns = list(
        conn.execute(
            "SELECT id, account_id, amount, booking_date, matched_transfer_id "
            "FROM transactions WHERE amount IS NOT NULL AND booking_date IS NOT NULL"
        )
    )
    by_id = {t["id"]: t for t in txns}

    # ---- Q1: existing matched pairs -----------------------------------------------------------
    seen: set[frozenset[str]] = set()
    exact = 0
    within_eps = 0  # would need the new tolerance to explain — expected to be 0
    over_eps = 0    # linked by a different path (one-sided / manual), amount-independent
    worst = 0.0
    for t in txns:
        partner_id = t["matched_transfer_id"]
        if not partner_id or partner_id not in by_id:
            continue
        key = frozenset((t["id"], partner_id))
        if key in seen:
            continue
        seen.add(key)
        partner = by_id[partner_id]
        # A debit (-X) links a credit (+X); the magnitudes should agree.
        delta = abs(abs(t["amount"]) - abs(partner["amount"]))
        worst = max(worst, delta)
        if delta == 0.0:
            exact += 1
        elif delta < MONEY_EPSILON:
            within_eps += 1
        else:
            over_eps += 1

    # ---- Q2: would the tolerance create a NEW pairing? ----------------------------------------
    # Index unmatched credits on own accounts by (account_id, round(amount, 2)), mirroring the
    # production matcher, then probe each unmatched debit's 3-bucket neighbourhood.
    credits_by_key: dict[tuple[str, float], list[sqlite3.Row]] = defaultdict(list)
    for t in txns:
        if t["account_id"] in own_accounts and t["amount"] > 0 and not t["matched_transfer_id"]:
            credits_by_key[(t["account_id"], round(t["amount"], 2))].append(t)

    only_new_tolerance = 0  # 0 < |delta| < eps  → paired ONLY under the new rule
    exact_candidates = 0    # |delta| == 0        → paired under old rule too
    examples: list[str] = []
    for debit in txns:
        if debit["account_id"] not in own_accounts or debit["amount"] >= 0:
            continue
        if debit["matched_transfer_id"]:
            continue
        expected = -debit["amount"]
        d_day = _parse_date(debit["booking_date"])
        base = round(expected, 2)
        # Counterparty must be a DIFFERENT own account.
        for acct in own_accounts:
            if acct == debit["account_id"]:
                continue
            for key_amt in (round(base - 0.01, 2), base, round(base + 0.01, 2)):
                for cand in credits_by_key.get((acct, key_amt), []):
                    if abs((_parse_date(cand["booking_date"]) - d_day).days) > window:
                        continue
                    delta = abs(cand["amount"] - expected)
                    if delta == 0.0:
                        exact_candidates += 1
                    elif delta < MONEY_EPSILON:
                        only_new_tolerance += 1
                        if len(examples) < 5:
                            examples.append(
                                f"debit {debit['id']} ({debit['amount']:.4f}) ~ "
                                f"credit {cand['id']} ({cand['amount']:.4f}) Δ={delta:.4f}"
                            )

    print(f"DB: {db_path}   window={window}d   MONEY_EPSILON={MONEY_EPSILON}")
    print(f"own active accounts: {len(own_accounts)}   transactions scanned: {len(txns)}")
    print("--- Q1: currently matched pairs (matched_transfer_id) ---")
    print(f"  pairs examined            : {len(seen)}")
    print(f"  legs exactly equal (Δ==0) : {exact}")
    print(f"  0 < Δ < ε (tolerance-only): {within_eps}")
    print(f"  Δ >= ε (amount-independent link): {over_eps}")
    print(f"  worst magnitude delta     : {worst:.6f}")
    print("--- Q2: NEW pairings the tolerance would introduce on unmatched legs ---")
    print(f"  exact-amount candidate pairs (old rule already links): {exact_candidates}")
    print(f"  tolerance-ONLY candidate pairs (0 < Δ < ε)           : {only_new_tolerance}")
    for ex in examples:
        print(f"    e.g. {ex}")
    verdict = (within_eps == 0 and only_new_tolerance == 0)
    print("=== VERDICT:", "NO pairing changes under the new tolerance ==="
          if verdict else "TOLERANCE WOULD CHANGE PAIRINGS — review above ===")
    return 0 if verdict else 1


if __name__ == "__main__":
    raise SystemExit(main())
