"""Whether a net-worth series measures anything (#1538): the one floor the report builder and Insights share.

A fresh instance with nothing connected still gets a snapshot every night (the scheduled job stores
one whether or not an account exists), and a live figure of 0.00 on top: a series of zeros that
nobody measured. A net worth of hand-kept assets alone has no account either, and is real. So the
rule is on the values, not on the account alone: without an account, a series stands only when a
point in it is not zero, in whole minor units. An absent point (None) measures nothing and never
counts as a zero that was measured.
"""
from __future__ import annotations

from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money, to_minor
from app.models.account import Account


async def nothing_measured(db: AsyncSession, values: Iterable[Money | None]) -> bool:
    """True when no account exists and no value in the series is other than zero."""
    if (await db.execute(select(Account.id).limit(1))).first() is not None:
        return False
    return not any(value is not None and to_minor(value) != 0 for value in values)
