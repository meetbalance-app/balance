"""
Backfill per-account daily balance snapshots from existing transactions.

The dashboard per-account sparkline is backed by `account_balance_snapshots`,
which is normally filled one day at a time after each sync. This script
reconstructs history retroactively so the sparkline is populated right away:
for each active account it walks backward from the current balance, subtracting
transactions day by day. Accounts without transactions get a flat line at their
current balance.

Existing snapshots are never overwritten, so this is safe to run repeatedly.

Usage:
  cd /opt/balance/backend
  uv run python -m scripts.backfill_account_balance_snapshots
  uv run python -m scripts.backfill_account_balance_snapshots --days 180
"""

from __future__ import annotations

import argparse
import asyncio

from app.core.database import AsyncSessionLocal
from app.services.sync_service import backfill_account_balance_snapshots


async def _run(days: int) -> int:
    async with AsyncSessionLocal() as session:
        created = await backfill_account_balance_snapshots(session, days=days)
        await session.commit()
    return created


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--days",
        type=int,
        default=90,
        help="How many days of history to reconstruct (default: 90).",
    )
    args = parser.parse_args()

    created = asyncio.run(_run(args.days))
    print(f"Backfill complete: {created} snapshot row(s) created.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
