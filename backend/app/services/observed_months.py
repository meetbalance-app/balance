"""The first month the ledger saw whole (#1622): the one floor under an average of months.

A MONTH COUNTS ONLY WHEN THE LEDGER REACHES ITS 1ST. That is the forecast's first floor (#763), and
the KPI band, Insights and the "above average" pill hold to it too (#1538, #1568). A month before
the first booking is not a month in which nothing was spent, and the month the first booking falls
in holds only the days after it: an average that counts either divides by time nobody measured.
Measured before this module existed: a ledger begun on 27 June with 100 that month and 1000 in each
of July and August gave a burn of 700 and a runway of 10.0 months where 1000 and 7.0 were true, and
the board's average spent divided three months of 400 by twelve and proposed 100.

CONSERVATIVE ON PURPOSE, as #763 is: a ledger whose first booking fell on the 2nd leaves that month
out too, because nothing here can tell "no payment on the 1st" from "not yet syncing on the 1st".
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.month_bounds import month_bounds_exclusive
from app.models.transaction import Transaction


async def first_whole_month(
    db: AsyncSession, filters: Sequence[ColumnElement[bool]]
) -> date | None:
    """The 1st of the first month the ledger saw from its first day, or None when ``filters``
    select no booking at all. A month counts when its 1st is on or after this date.

    ``filters`` are the caller's own scope, because which months an average may count is decided
    by the rows it averages: the dashboard passes its cashflow filter, the envelope board its
    spend filters.
    """
    earliest: date | None = (
        await db.execute(select(func.min(Transaction.booking_date)).where(*filters))
    ).scalar_one_or_none()
    if earliest is None:
        return None
    return first_whole_month_from(earliest)


def first_whole_month_from(earliest: date) -> date:
    """The 1st of the first month a ledger first seen on ``earliest`` saw from its first day.

    The rule itself, for a caller whose first day is not one query: the savings goals take an
    account's first booking or the day it was added, whichever is earlier (#1537).
    """
    return earliest if earliest.day == 1 else month_bounds_exclusive(earliest)[1]
