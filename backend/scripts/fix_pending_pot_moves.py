"""Give back the move a pending transfer still holds in a hand-kept pot after the sync hid it (#1566).

WHAT THIS IS. A transfer to an account kept by hand, such as a savings pot, moves that balance
through the transfer pass, and the row records which pot it moved (`moved_manual_account_id`,
#1196). Before #1566 the sync hid a pending row behind the booking the bank listed under a new id
(#1455) with its move still in the pot, and the pass moved the pot again for the booking: a pot of
1000 and a transfer of 500 read 2000 where 1500 is right. A pending row the reader had marked no
transfer before #1609 kept its move there as well, while its booking took the mark over: nothing
counted the payment as a transfer any more, and the pot still held it. The sync now hands the move
to the booking (`transfer_matcher.hand_over_move`); a pot moved before stays moved until this runs.

WHAT IT DOES. It takes the pending row's move back once, with the step every path that hides a row
takes (`transfer_matcher.reverse_pot_move`), and then clears the pending row's record of it. The
booking keeps its own move, which is where the fix leaves one. A move dated before a balance the
reader stated since is inside that figure (`moves_count_from`), so only the record goes, as the
hand-over does it.

WHICH ROWS. A synced pending row hidden behind a visible synced booking of the same account that
still records a move, when the booking records a move on the same pot too, or when neither row is
marked a transfer and the booking records none. A pending row still marked a transfer whose
booking moved nothing moved the pot once, and is not one of them.

A pending row the reader merged into its booking BY HAND looks the same in every column, but the
merge gave its move back (#1340) and kept the record, so giving it back here would take it twice.
What differs is when. The sync hid the pending row in the write that stored its booking, local
work after the fetch (#419), and changed the booking there or after it (the reader's hand on the
pending row went over to it, or the pass moved the pot for it): the pending row last changed
within minutes of the booking being written, and no later than the booking last changed. A merge
by hand comes after the sync. A look-alike that fails either is counted and left alone.

THE CLOCK DOES NOT DECIDE ON ITS OWN (#1978). A row merged by hand within minutes of the sync,
whose booking changed after the merge (a note, a category), passes both; repaired, it gives its
move back a second time. No column tells the two apart, so the dry run lists every row the clock
places with the sync, by id and day, and `--apply` repairs only the rows named after it. Name a
row when its hand-kept account reads that transfer too high against what the account really
holds; a row merged by hand already gave it back. A name the clock ruled out is left alone.

RUN IT BEFORE `fix_no_transfer_pot_moves`. A booking the reader marked no transfer before #1609
still records its move and loses that record to the other script; this one reads it to see that
the booking moved the pot too.

MOST INSTALLS NEVER NEED THIS: only a sync between #1455 and #1566 hid a pending row this way. It
must not be wired into the installer or an update step: it changes a figure the reader is the
authority on, which is their decision.

Run:  cd backend && uv run python -m scripts.fix_pending_pot_moves                # lists the rows
      cd backend && uv run python -m scripts.fix_pending_pot_moves --apply ID ...  # backs up, repairs those
"""
from __future__ import annotations

import asyncio
import sys
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.services.same_booking import ORIGIN_SYNC, is_pending, origin_of
from app.services.transfer_matcher import moves_count_from, reverse_pot_move
from scripts._repair_backup import take_repair_backup

#: How long after it stored a booking the sync can have hidden the pending row it replaces: the
#: write after the fetch is local work, seconds on an ordinary box, and this leaves a slow one room.
ONE_SYNC_WRITE = timedelta(minutes=10)


async def _hidden_with_a_move(session: AsyncSession) -> tuple[list[Transaction], int, int]:
    """The pending rows whose move this gives back, how many of them sit behind a booking that
    moved the same pot, and how many look-alikes it leaves alone."""
    hidden = (
        (
            await session.execute(
                select(Transaction).where(
                    Transaction.duplicate_of_id.is_not(None),
                    Transaction.duplicate_of_id != Transaction.id,
                    Transaction.moved_manual_account_id.is_not(None),
                )
            )
        )
        .scalars()
        .all()
    )
    repair: list[Transaction] = []
    doubled = 0
    by_hand = 0
    for pending in hidden:
        if origin_of(pending.id) != ORIGIN_SYNC or not is_pending(pending.raw_payload):
            continue
        booking = await session.get(Transaction, pending.duplicate_of_id)
        if (
            booking is None
            or booking.duplicate_of_id is not None
            or booking.account_id != pending.account_id
            or origin_of(booking.id) != ORIGIN_SYNC
            or is_pending(booking.raw_payload)
        ):
            continue
        twice = booking.moved_manual_account_id == pending.moved_manual_account_id
        # Or no transfer on either row and no move on the booking: marked before #1609.
        if not twice and (
            booking.moved_manual_account_id is not None
            or pending.is_internal_transfer
            or booking.is_internal_transfer
        ):
            continue
        # Hidden in the write that stored the booking, and no later than the sync changed it.
        if (
            pending.updated_at <= booking.created_at + ONE_SYNC_WRITE
            and pending.updated_at <= booking.updated_at
        ):
            repair.append(pending)
            if twice:
                doubled += 1
        else:
            by_hand += 1
    return repair, doubled, by_hand


async def main() -> int:
    from app.core.config import get_settings
    from app.core.database import AsyncSessionLocal

    apply = "--apply" in sys.argv
    named = {arg for arg in sys.argv[1:] if not arg.startswith("-")}

    async with AsyncSessionLocal() as session:
        placed, doubled, by_hand = await _hidden_with_a_move(session)
        give_back = 0
        for pending in placed:
            pot = await session.get(Account, pending.moved_manual_account_id)
            if pot is not None and pot.is_manual and pending.booking_date >= moves_count_from(pot):
                give_back += 1
        pots = {pending.moved_manual_account_id for pending in placed}

        print(f"pending rows behind their booking, still recording a move: {len(placed) + by_hand}")
        print(f"  merged by hand, left alone (the merge gave it back) : {by_hand}")
        print(f"  placed with the sync's hides by the clock           : {len(placed)}")
        print(f"    beside a booking that moved the same pot          : {doubled}")
        print(f"    marked no transfer, as their booking is           : {len(placed) - doubled}")
        print(f"    a move to give back                               : {give_back}")
        print(f"    inside a balance stated since, record only        : {len(placed) - give_back}")
        print(f"hand-kept accounts they moved                         : {len(pots)}")

        if not placed:
            return 0
        print(
            "\nThe clock cannot tell a row merged by hand within minutes of the sync from one the"
            "\nsync hid. Name a row only when its hand-kept account reads that transfer too high:"
        )
        for pending in placed:
            print(f"  {pending.id}  {pending.booking_date.isoformat()}")
        if not apply:
            print("\nDry run. Re-run with --apply and the ids to repair to back up the database and do it.")
            return 0
        repair = [pending for pending in placed if pending.id in named]
        print(f"\nnamed: {len(named)}, of them listed above: {len(repair)}")
        if not named:
            print("Nothing named after --apply, so nothing changed.")
            return 2
        if not repair:
            return 0

        # Not beside the database: `_repair_backup` says why.
        backup = take_repair_backup(get_settings().DATABASE_URL, "pendingpot")
        if backup is None:
            print("\nCould not locate the database file to back up — refusing to change anything.")
            return 1
        print(f"\nbackup: {backup}")

        ids = {pending.id for pending in repair}
        for pending in repair:
            # The record goes once the pot has the move back, or when a stated balance holds it;
            # with no rate left for a move in another currency both stay for a later run (#1574).
            if await reverse_pot_move(session, pending, sign=-1):
                pending.moved_manual_account_id = None
        await session.commit()

        still, _doubled, _by_hand = await _hidden_with_a_move(session)
        left = [pending for pending in still if pending.id in ids]
        print(f"repaired: {len(ids) - len(left)}")
        print(
            f"still to repair: {len(left)}  "
            "(expected 0; one in another currency waits for a rate)"
        )
        return 0 if not left else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
