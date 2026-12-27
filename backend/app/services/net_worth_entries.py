"""The day the series gained a figure it never had — entries into net worth, per leg.

WHAT THIS ANSWERS, AND WHY IT IS NOT "WHAT MOVED". A leg of net worth can change because the
figure underneath it changed (money) or because the leg gained a member it never had
(bookkeeping). Typing in a house is not a year of saving, and nothing in `NetWorthSnapshot`
records which happened.

THE MARKER IS THE DAY THE SERIES GAINS THE MEMBER (#1559, ADR-0038). The series counts a
component from the first day its value is known — an account from its first booking or the day its
balance was stated, else the first day it was measured; an asset or a debt from its first
valuation; an investment from its first dated value, or else from the day its own figure names —
so that is the day it enters: a house typed in today with a valuation from 2020 enters in 2020,
because every snapshot since then now carries it. A component whose value is known later than its
row was created, or never (a crypto wallet, a holding with no dated value at all), enters on its
creation day instead: from then on it is inside every stored snapshot. `entry_day` in
`net_worth_history` is the one definition, over the stored snapshot days; this module only counts.

EVERY ROW COUNTS, ACTIVE OR NOT: a deactivated component still moved the series while it was there.
Erring this way withholds a figure that was fine; the other way fabricates one. The exception is an
account out of every total since a known day (#1743, #1974): the stored days that held it are read
without it, so it enters none (`net_worth_history.entries`), unless its value cannot be stated.

WHAT IT DOES NOT SEE: a leg that LEFT. An investment, an asset or a wallet switched off writes no
dated column (``updated_at`` moves on every edit); an account leaves no step (`AccountHidePeriod`).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from sqlalchemy.ext.asyncio import AsyncSession

#: The five legs of ``net_worth.v1``, named as the reader meets them rather than as the tables are.
LEG_ACCOUNT = "account"
LEG_INVESTMENT = "investment"
LEG_CRYPTO = "crypto"
LEG_ASSET = "asset"
LEG_LIABILITY = "liability"


@dataclass(frozen=True)
class LegEntry:
    """A day on which one leg gained members, and how many."""

    entry_date: date
    leg: str
    count: int


async def entries_in_window(
    db: AsyncSession, *, from_date: date, to_date: date
) -> list[LegEntry]:
    """Days inside ``[from_date, to_date]`` on which a net-worth leg gained members.

    Oldest first, one entry per (day, leg). An empty list means every leg that counts today
    already counted on ``from_date``, which is the only case in which a change over that window
    is a change in the money rather than in what is being counted.

    The day is the local calendar day (`created_at` is naive UTC, converted by
    `core.timezone.local_date_of`, so a row created just after local midnight lands on its own
    day and not the UTC one before it).
    """
    from app.services.net_worth_history import entries

    tally: dict[tuple[date, str], int] = {}
    for day, leg in await entries(db):
        if from_date <= day <= to_date:
            tally[(day, leg)] = tally.get((day, leg), 0) + 1

    return [
        LegEntry(entry_date=day, leg=leg, count=count)
        for (day, leg), count in sorted(tally.items(), key=lambda item: (item[0][0], item[0][1]))
    ]


async def any_entry_in_window(db: AsyncSession, *, from_date: date, to_date: date) -> bool:
    """Did anything enter net worth inside this window? — the one-bit form of the above."""
    return bool(await entries_in_window(db, from_date=from_date, to_date=to_date))
