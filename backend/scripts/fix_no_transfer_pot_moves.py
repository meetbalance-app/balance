"""Give a hand-kept pot back the move of a row marked no transfer before #1609.

WHAT THIS IS. The transfer pass reads a bank row paid into an account kept by hand, such as a
savings pot, as a transfer to it: it moves the pot and records which (`moved_manual_account_id`,
#1196). Saying afterwards that the row is no transfer, by switching the flag off, filing it under a
real category or putting it back to automatic on a default that is no transfer, left the pot moved
before #1609: a pot at 1000 read 1200 after the pass, and still 1200 once the row counted as
spending as well. Those three paths now take the move back once and clear the record; a row marked
before that still holds its move.

WHAT IT DOES. The same step over those rows. A visible row whose flag is down and that still
records a move gives it back through `transfer_matcher.reverse_pot_move`, the helper the fix
calls, and then loses the record. A move dated before a balance the reader stated since is inside
that figure (`moves_count_from`), so only the record goes, as the fix does it.

WHAT IT LEAVES.
  · A hidden row. Hiding a row by hand gives its move back (#1340), and the record only says what
    a restore puts back; restored, it is a visible row this script then repairs. A pending row the
    sync hid before #1566 gave nothing back: `fix_pending_pot_moves` takes that one.
  · A row in another currency than its pot, into a card, or typed by hand, counted. Before the fix
    the pass moved none of them (one currency only until #1574, never a card since #594, never
    from a typed row, #1388), so such a record comes from the IBAN backfill of #1196, which named
    the pot without asking whether it had moved.
  · A row put back to automatic before #1609 that a later pass read as a transfer again. That pass
    moved the pot a second time and marked the row a transfer, and nothing on the row tells the
    second move from the first.

RUN `fix_pending_pot_moves` FIRST: it reads the record this clears on a booking marked no transfer.

MOST INSTALLS NEVER NEED THIS: only a row marked no transfer before #1609, after the pass had moved
a hand-kept account for it. It must not be wired into the installer or an update step: it changes
a figure the reader is the authority on, which is their decision.

Run:  cd backend && uv run python -m scripts.fix_no_transfer_pot_moves          # shows what it would do
      cd backend && uv run python -m scripts.fix_no_transfer_pot_moves --apply  # backs up, then does it
"""
from __future__ import annotations

import asyncio
import sys

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.services.card_balance import CARD_KIND
from app.services.transfer_matcher import moves_count_from, reverse_pot_move
from scripts._repair_backup import take_repair_backup


async def _marked_no_transfer(
    session: AsyncSession,
) -> tuple[list[Transaction], list[Transaction], int]:
    """Visible rows marked no transfer that still record a move: the ones whose move goes back, the
    ones a stated balance holds (record only), and how many are left alone."""
    rows = (
        (
            await session.execute(
                select(Transaction).where(
                    Transaction.duplicate_of_id.is_(None),
                    Transaction.is_internal_transfer.is_(False),
                    Transaction.moved_manual_account_id.is_not(None),
                )
            )
        )
        .scalars()
        .all()
    )
    give_back: list[Transaction] = []
    record_only: list[Transaction] = []
    left_alone = 0
    for row in rows:
        pot = await session.get(Account, row.moved_manual_account_id)
        if pot is None or not pot.is_manual:
            record_only.append(row)
        elif (
            pot.manual_account_kind == CARD_KIND
            or (pot.currency or "EUR").upper() != (row.currency or "EUR").upper()
            # A typed row never moved a pot (#1388): its record is the backfill's.
            or row.id.startswith("manual_")
        ):
            left_alone += 1
        elif row.booking_date < moves_count_from(pot):
            record_only.append(row)
        else:
            give_back.append(row)
    return give_back, record_only, left_alone


async def main() -> int:
    from app.core.config import get_settings
    from app.core.database import AsyncSessionLocal

    apply = "--apply" in sys.argv

    async with AsyncSessionLocal() as session:
        give_back, record_only, left_alone = await _marked_no_transfer(session)
        repair = give_back + record_only
        pots = {row.moved_manual_account_id for row in give_back}

        print(f"rows marked no transfer that still record a move : {len(repair) + left_alone}")
        print(f"  to give back to the hand-kept account          : {len(give_back)}")
        print(f"  inside a balance stated since, record only     : {len(record_only)}")
        print(f"  in another currency, into a card or typed, left alone: {left_alone}")
        print(f"hand-kept accounts to give back to               : {len(pots)}")

        if not repair:
            return 0
        if not apply:
            print("\nDry run. Re-run with --apply to back up the database and do it.")
            return 0

        # Not beside the database: `_repair_backup` says why.
        backup = take_repair_backup(get_settings().DATABASE_URL, "notransferpot")
        if backup is None:
            print("\nCould not locate the database file to back up — refusing to change anything.")
            return 1
        print(f"\nbackup: {backup}")

        for row in repair:
            # What the three PATCH paths do since #1609: the move back once, then the record.
            if await reverse_pot_move(session, row, sign=-1):
                row.moved_manual_account_id = None
        await session.commit()

        still, stated, _left_alone = await _marked_no_transfer(session)
        print(f"repaired: {len(repair) - len(still) - len(stated)}")
        print(f"still to repair: {len(still) + len(stated)}  (expected 0)")
        return 0 if not still and not stated else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
