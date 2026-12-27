"""The rematch after an account changes what counts as a transfer (#1529).

`PATCH /accounts/{id}` schedules one when `is_own_account`, the payment-service kind or the
settlement IBAN changes: those decide which rows the transfer matcher flags, and without a rerun a
new transfer would only be flagged at the next sync.

IT RE-SORTS WHAT THE MATCHER WROTE, NOT THE LEDGER. The categoriser reads no account's ownership;
all it reads of such a change is what the matcher writes — the internal flag, the link, a funding
flag lowered — and a re-sort of every row after it costs far more than the matcher and changes no
row. So the run takes its start before the matcher and re-sorts the rows written since — the
sync's pattern (#1188) — and nothing at all when there are none.

ONE RUN GOING, ONE WAITING (`recategorize_all` makes a second caller wait, #1456). A change that
arrives while a run goes still needs a run after it, because the running one may have read the
accounts before this change was committed. A change that arrives while another run also waits
needs none of its own: that run has not started, so it reads the ledger after this change.
"""

from __future__ import annotations

import asyncio
import logging
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.transaction import Transaction

logger = logging.getLogger(__name__)

# The one running and the one waiting, counted from entry to exit rather than read off
# `_lock.locked()`, which is False in the tick between a release and the next waiter waking up —
# the reason `recategorize_all` counts its callers too (#1456).
_lock = asyncio.Lock()
_callers = 0


def window_start() -> datetime:
    """The moment a run reads its writes back from: naive UTC, whole seconds, one second early.

    ONE SECOND EARLY, OR A SMALL LEDGER LOSES WHAT THE MATCHER WROTE. SQLite stamps `updated_at`
    with `CURRENT_TIMESTAMP`, text to the second ("2026-09-25 10:00:00"), and a Python datetime is
    bound with six decimals ("2026-09-25 10:00:00.000000"). The two compare as text, so a row
    stamped in the very second the run started sorts BELOW that second's bound value: a matcher
    that finishes inside its first second writes rows that `>= start` never finds. From a second
    early, that second is found. What it may add is a row something else wrote in the second
    before, which is then re-sorted too.

    SQLITE'S CLOCK, NOT PYTHON'S (#2266). The stamps the window is compared with come from
    `CURRENT_TIMESTAMP`, so the start does too: read from an in-memory connection, which asks the
    same clock the ledger's own connection does and needs no session. A test that moves Python's
    clock (`--travel-to`, a year ahead) would otherwise leave the window after every stamp.
    """
    with closing(sqlite3.connect(":memory:")) as clock:
        (now,) = clock.execute("SELECT CURRENT_TIMESTAMP").fetchone()
    return datetime.fromisoformat(now) - timedelta(seconds=1)


async def changed_since(session: AsyncSession, since: datetime) -> set[str]:
    """The ids of the transactions written at or after `since`, this session's own writes included."""
    await session.flush()
    result = await session.execute(select(Transaction.id).where(Transaction.updated_at >= since))
    return set(result.scalars().all())


async def rematch_once() -> None:
    """Run the transfer matcher, then re-sort the rows it wrote, on a fresh session."""
    # Read when the run starts rather than at import, so a test's database is the one it opens.
    from app.core.database import AsyncSessionLocal
    from app.services import categorization, transfer_matcher  # late import

    async with AsyncSessionLocal() as session:
        try:
            since = window_start()
            await transfer_matcher.match_internal_transfers(session)
            written = await changed_since(session, since)
            if written:
                await categorization.recategorize_all(session, transaction_ids=written)
            await session.commit()
            # No counts in the line, as with the re-sort of old filings (#1354): code scanning reads
            # a figure derived from the ledger (the salary step's among them) as data leaving in the log.
            logger.info("Rematch after an account change: matched, and the rows it wrote sorted again.")
        except Exception:
            await session.rollback()
            logger.exception("Rematch after an account change failed.")


async def request_rematch() -> bool:
    """Run a rematch now or after the one going; False when the run already waiting covers it."""
    global _callers
    if _callers >= 2:
        logger.info("Rematch: one run is going and one is waiting; the waiting one reads this change.")
        return False
    _callers += 1
    try:
        async with _lock:
            await rematch_once()
    finally:
        _callers -= 1
    return True
