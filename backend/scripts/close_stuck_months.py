"""Close the past budget months a close left open before #1659 and #2186, oldest first.

WHAT THIS IS. The month close went through the rows the Budgets board shows, so a row the board
does not show -- an archived or put-aside category's, a budgeted subcategory's under a budgeted
parent -- stayed open. That month never closed, and no month after it closed either: a month
refuses to close while an older one is open (`budget_envelopes.close_month`). The close takes
every row of its month now, and since #2186 a start closes a month stuck before that by itself
(`month_catch_up`, below); this closes it now.

WHAT IT DOES. It runs `budget_envelopes.close_months_oldest_first` over the past months that still
hold an open row: oldest first, through `close_month` with the scheduled close's carry, each month
committed on its own. The first month that does not close stops it, because every month after it
would refuse behind it, and it says which month and why: the close refused it, or left a row open
and was rolled back.

WHAT IT LEAVES. The running month, which is not over. And a past month whose plan is not recorded
yet (`budget_envelopes.unrecorded_months`): the scheduled close records that plan first and then
closes the month, and a month closed here before its recording would have open rows written into
it afterwards.

THE START DOES THE SAME (#2186, the owner's decision of 6 October 2026): two minutes after every
start, so after every update, `month_catch_up.close_past_months` closes these months through the
same sweep, foreign spend at today's rates included, after an encrypted copy, and closes none
without one. This script is for a box that should not wait for its next start.

THE DRY RUN RUNS THE SAME CLOSES AND ROLLS THEM BACK, so what it prints is what `--apply` would
do; it commits nothing and takes no backup. Both print counts only: months, rows and a refusal in
words, never an amount or a name.

Run:  cd backend && uv run python -m scripts.close_stuck_months          # shows what it would do
      cd backend && uv run python -m scripts.close_stuck_months --apply  # backs up, then does it
"""
from __future__ import annotations

import asyncio
import sys

from app.services import budget_envelopes
from scripts._repair_backup import take_repair_backup


async def main() -> int:
    from app.core.config import get_settings
    from app.core.database import AsyncSessionLocal

    apply = "--apply" in sys.argv

    async with AsyncSessionLocal() as session:
        # The past months still holding an open row, oldest first: the ones this closes, and the
        # ones whose plan the recording has still to write, which it leaves to the scheduled close.
        pending = set(await budget_envelopes.unrecorded_months(session))
        past = await budget_envelopes.past_open_months(session)
        months = [m for m in past if m not in pending]
        unrecorded = [m for m in past if m in pending]
        print(f"past months still open        : {len(months) + len(unrecorded)}")
        print(f"  to close here, oldest first : {len(months)}")
        print(f"  left to the scheduled close : {len(unrecorded)}  (plan not recorded yet)")
        for month in unrecorded:
            print(f"  {month}  the scheduled close records its plan first, then closes it")
        if not months:
            return 0

        if apply:
            # Not beside the database: `_repair_backup` says why.
            backup = take_repair_backup(get_settings().DATABASE_URL, "stuckmonths")
            if backup is None:
                print(
                    "\nCould not locate the database file to back up — refusing to change anything."
                )
                return 1
            print(f"\nbackup: {backup}")

        outcomes = await budget_envelopes.close_months_oldest_first(session, months, commit=apply)
        # A dry run keeps nothing. After --apply this drops only what the previews of the months
        # behind a stop refolded: every month that closed is committed.
        await session.rollback()

        print()
        for outcome in outcomes:
            if outcome.refusal is None:
                verdict = "closed" if apply else "closes"
            elif apply:
                verdict = f"not closed: {outcome.refusal}"
            else:
                verdict = f"refuses: {outcome.refusal}"
            print(f"  {outcome.month_key}  rows its close takes: {outcome.rows:>3}  {verdict}")

        if not apply:
            print("\nDry run. Re-run with --apply to back up the database and close them.")
            return 0
        closed = sum(1 for outcome in outcomes if outcome.refusal is None)
        print(f"\nclosed: {closed} of {len(months)}")
        stop = next((outcome for outcome in outcomes if outcome.refusal is not None), None)
        if stop is not None:
            print(f"stopped at {stop.month_key}: {stop.refusal}")
            return 1
        return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
