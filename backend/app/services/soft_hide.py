"""A row hidden, or put back, once (#1994): one conditional UPDATE, so of two requests that read the
row as it was only the one whose UPDATE matched it moves a balance (`reverse_manual_balance`)."""

from __future__ import annotations

from typing import Any, cast

from sqlalchemy import update
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import set_committed_value

from app.models.transaction import Transaction


async def mark_hidden(session: AsyncSession, txn: Transaction, behind: str | None) -> bool:
    """Hide `txn` behind `behind`, or put it back with None: True when this request changed it."""
    was = Transaction.duplicate_of_id.is_(None) if behind else Transaction.duplicate_of_id.is_not(None)
    changed = cast(
        CursorResult[Any],
        await session.execute(
            update(Transaction)
            .where(Transaction.id == txn.id, was)
            .values(duplicate_of_id=behind)
            .execution_options(synchronize_session=False)
        ),
    )
    if changed.rowcount != 1:
        return False
    set_committed_value(txn, "duplicate_of_id", behind)
    return True
