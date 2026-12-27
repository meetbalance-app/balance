"""Measure the spread of entered stands on self-moving accounts — the designer's trigger (#416).

The stands-in-motion band (`Balance - standen in beweging.dc.html`, ref nr. 21) draws a dot per
entered stand. Its open risk is CLUSTERING, not count: evenly spread, twenty stands sit 18-19px
apart and touch nothing; three stands in one week touch at any total. The designer's successor
(a dash per stand, never a line) is deliberately NOT designed until real usage shows clustering
— designing for readers who do not exist yet is work that ages by itself.

HER TRIGGER, verbatim from the answer that cancelled the "send me the spread" request: touching
begins when two stands sit closer than **1.6% of the window** apart (6px on 378, window = first
stand to today). One rule over the intervals this script already reads. When the trigger fires,
the measurement has found the thing she asked to be woken for — send her the distribution.

Reads the live database READ-ONLY (uri mode=ro, immutable while no -wal lies beside it). Prints
counts and day-intervals only — never a balance. Run it by hand, occasionally, once broker accounts
are in use:

    cd backend && uv run python -m scripts.measure_stand_spread
"""
from __future__ import annotations

import json
import sqlite3
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path

# The property, not the kind — mirrors `movesWithoutTransaction` in the frontend. A future
# self-moving kind joins here and there together.
SELF_MOVING_KINDS = ("broker",)

# 6px on a 378px band: two stands closer than this fraction of the window begin to touch.
TOUCH_FRACTION = 6 / 378

DB_PATH = Path(__file__).resolve().parents[1] / "data" / "balance.db"


def main() -> int:
    real = DB_PATH.resolve()
    flags = "mode=ro" if Path(f"{real}-wal").exists() else "mode=ro&immutable=1"
    con = sqlite3.connect(f"{real.as_uri()}?{flags}", uri=True)
    # Fully parameterized — the kind list rides as one JSON parameter through json_each, so
    # there is no string interpolation for a linter to squint at.
    query = (
        "SELECT s.account_id, s.snapshot_date, s.balance "
        "FROM account_balance_snapshots s "
        "JOIN accounts a ON a.id = s.account_id "
        "WHERE a.is_manual = 1 "
        "AND a.manual_account_kind IN (SELECT value FROM json_each(?)) "
        "ORDER BY s.account_id, s.snapshot_date"
    )
    rows = con.execute(query, (json.dumps(list(SELF_MOVING_KINDS)),)).fetchall()
    con.close()

    series: dict[str, list[tuple[str, float]]] = defaultdict(list)
    for account_id, day, balance in rows:
        series[account_id].append((day, balance))

    if not series:
        print("stand-spread: no self-moving accounts yet — nothing to measure.")
        return 0

    today = datetime.now().date()
    fired = False
    for account_id, points in series.items():
        stands: list[str] = []
        last_balance: float | None = None
        for day, balance in points:
            if last_balance is None or balance != last_balance:
                stands.append(day)
                last_balance = balance
        window_days = max(1, (today - date.fromisoformat(stands[0])).days)
        intervals = [
            (date.fromisoformat(b) - date.fromisoformat(a)).days
            for a, b in zip(stands, stands[1:], strict=False)
        ]
        min_pitch = min(intervals) / window_days if intervals else None
        touching = min_pitch is not None and min_pitch < TOUCH_FRACTION
        fired = fired or touching
        print(
            f"  {account_id[:8]}…  stands={len(stands)}  window={window_days}d  "
            f"intervals={sorted(intervals)}  min_pitch="
            f"{'-' if min_pitch is None else f'{min_pitch:.3%}'}"
            f"{'  ← TOUCHING (wake the designer)' if touching else ''}"
        )

    if fired:
        print(
            "\nstand-spread: the trigger FIRED — two stands sit closer than 1.6% of their "
            "window. Send the designer the distribution; the dash-per-stand successor is due."
        )
        return 1
    print("\nstand-spread: no clustering — the dot band holds.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
