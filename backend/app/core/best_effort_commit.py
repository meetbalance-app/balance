"""Commit rows a READ materialized, under a budget short enough to skip instead of stall.

WHY A SHARED HELPER. Several GET endpoints persist what they wrote while answering — the spend
the envelope board refolds onto a month's stored rows (it has created no envelope row since #1643),
a default categorization policy — because without the commit those writes roll back at request end
and are redone on every read. That commit is a cache write, not the answer: every one of them is
re-derivable by the same read that made it.

SQLite has ONE writer, and `core.database`'s connect-listener grants every new connection a
15-second busy budget. A GET that commits inherits it, so while any long writer holds the lock
each of these reads froze for fifteen seconds and then raised — a raw 500, on a path whose whole
output was still perfectly computable. `auth_service` learned this first (#403) and grew the
remedy inline; #421 found the same shape in three more places that had none of it.

The budget belongs to the STATEMENT, not the connection: the pool restores 15000 at every checkout
(`core.database`, #2087), so the short budget cannot leak into a write that genuinely must wait
its turn.

A skip is correct ONLY for contention. Any other OperationalError is a real failure and is
re-raised, because swallowing it would turn a broken write into a silently empty one.
"""

from __future__ import annotations

import logging

from sqlalchemy import text as sa_text
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

# 30x the p99 of a healthy commit, and still tolerant of a briefly busy writer. The number is the
# entire remedy — 15000 is what made a held lock look like an outage — so it is pinned by a test.
LOCK_WAIT_BUDGET_MS = 1000


def is_sqlite_locked_error(exc: OperationalError) -> bool:
    return "database is locked" in str(exc).lower()


async def commit_best_effort(db: AsyncSession, *, what: str) -> bool:
    """Commit within the short budget; on a held lock roll back and report the skip.

    Returns True when the rows were persisted, False when the write was skipped. Callers ignore
    the result by design — the read continues either way, and the rows are rebuilt next time.
    """
    try:
        await db.execute(sa_text(f"PRAGMA busy_timeout = {LOCK_WAIT_BUDGET_MS}"))
        await db.commit()
        return True
    except OperationalError as exc:
        if not is_sqlite_locked_error(exc):
            raise
        await db.rollback()
        logger.warning("Skipped %s commit: a writer held the SQLite lock.", what)
        return False
