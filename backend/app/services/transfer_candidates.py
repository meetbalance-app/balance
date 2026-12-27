"""The rows that could be the other leg of a transfer the matcher missed (#1075).

WHAT THIS IS NOT. The transfer matcher (`transfer_matcher.py`) pairs legs on its own: same amount
the other way, within `TRANSFER_MATCH_WINDOW_DAYS` (2), and a counterparty that resolves to one
of the reader's own accounts. It misses a pair when the date drifts past its window or the
counterparty text names nothing it knows — and the reader could then mark ONE row as a transfer,
never say which row on the other account was the other half. This module is the list the reader
picks from; the pick itself is the endpoint's write, not this module's.

WHAT COUNTS AS A CANDIDATE: another account; the same amount with the opposite sign, exactly,
in the same currency (the `amount_minor` twins, #1849: a pair whose legs differ by a cent is two
payments, not a transfer with drift); within `WINDOW_DAYS` either way, wider than the matcher's
window because a missed pair is one the matcher's window did not hold; not hidden as a duplicate;
and not already the other half of some pair. Ranked by how many days apart, then by id, so the
list is stable across two reads of the same ledger.
"""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.transaction import Transaction

#: Either side of the row's booking date. The matcher pairs within two days on its own; what it
#: missed by date is what this list is for, so it reaches a fortnight.
WINDOW_DAYS = 14

#: The list is a pick, not a report: past ten rows of the same amount the reader is guessing.
LIMIT = 10


async def find_transfer_candidates(db: AsyncSession, txn: Transaction) -> list[tuple[Transaction, int]]:
    """Rows that could be `txn`'s other leg, nearest date first, with the days between. A row of
    nothing, or whose twin no trigger could write, has none."""
    if not txn.amount_minor:
        return []
    start = txn.booking_date - timedelta(days=WINDOW_DAYS)
    end = txn.booking_date + timedelta(days=WINDOW_DAYS)
    rows = (
        await db.execute(
            select(Transaction).where(
                Transaction.id != txn.id,
                Transaction.account_id != txn.account_id,
                Transaction.currency == txn.currency,
                Transaction.booking_date >= start,
                Transaction.booking_date <= end,
                Transaction.amount_minor == -txn.amount_minor,
                Transaction.duplicate_of_id.is_(None),
                Transaction.matched_transfer_id.is_(None),
            )
        )
    ).scalars().all()
    ranked = sorted(
        ((row, abs((row.booking_date - txn.booking_date).days)) for row in rows),
        key=lambda item: (item[1], item[0].id),
    )
    return ranked[:LIMIT]
