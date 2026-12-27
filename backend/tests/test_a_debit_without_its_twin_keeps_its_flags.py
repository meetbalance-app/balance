"""A debit without its minor-unit twin keeps its subscription and fixed-cost flags (#2106, item 7).

The detector carries a debit by its own sign (`Transaction.amount < 0`), so a row whose twin is
missing stays in its group and withholds the group's money rather than leaving it (#1999). The flag
sync keyed a row only by its twin's sign, so that same row had no key and its flags were set False
while every other payment of its group was flagged. Every calendar day is derived from
`today_local()`.
"""
from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from app.models.recurring_tab_override import RecurringTabOverride
from app.models.transaction import Transaction
from app.services import recurring_expenses

pytestmark = pytest.mark.asyncio

SPOTIFY = "NL44SPOT0000021060"
GYM = "NL77GYMM0000021060"


async def _bills(db: AsyncSession, iban: str, name: str, amount: float) -> list[str]:
    """Six monthly debits up to today, a group the detector finds; their ids, latest first."""
    today = today_local()
    ids = [f"t2106_{iban}_{n}" for n in range(6)]
    db.add_all(
        Transaction(
            id=tid, account_id="acc_2106_main", booking_date=today - timedelta(days=30 * n),
            value_date=today - timedelta(days=30 * n), amount=amount, currency="EUR",
            counterparty_name=name, counterparty_iban=iban, is_internal_transfer=False,
        )
        for n, tid in enumerate(ids)
    )
    await db.commit()
    return ids


async def _flags(db: AsyncSession) -> dict[str, tuple[bool, bool]]:
    rows = await db.execute(select(Transaction.id, Transaction.is_subscription, Transaction.is_fixed_cost))
    return {row_id: (bool(sub), bool(fixed)) for row_id, sub, fixed in rows.all()}


async def test_a_debit_without_its_twin_keeps_the_flags_of_its_group(db_session: AsyncSession) -> None:
    db_session.add(Account(
        id="acc_2106_main", iban="NL00MAIN0000021060", name="Main", balance=1000.0, currency="EUR",
        is_active=True, is_manual=False, is_own_account=True,
    ))
    await db_session.flush()
    spotify = await _bills(db_session, SPOTIFY, "Spotify AB", -9.99)
    gym = await _bills(db_session, GYM, "Sportschool Oost", -30.0)
    # The gym is pinned to the fixed costs, so the second flag is measured too.
    db_session.add(RecurringTabOverride(key_kind="iban", key_value=GYM, tab="fixed"))
    await db_session.commit()
    # The twin a trigger could not write: NULL beside the float.
    await db_session.execute(
        text("UPDATE transactions SET amount_minor = NULL WHERE id IN (:a, :b)"),
        {"a": spotify[2], "b": gym[2]},
    )
    await db_session.commit()
    recurring_expenses.invalidate_recurring_cache()

    await recurring_expenses._refresh_flags(db_session)
    await db_session.commit()
    flags = await _flags(db_session)

    # THE INSTRUMENT: the rest of each group is flagged, so the group was detected and pinned.
    assert all(flags[tid][0] for tid in spotify if tid != spotify[2]), "the subscription was not found"
    assert all(flags[tid][1] for tid in gym if tid != gym[2]), "the pin did not reach the gym"
    assert flags[spotify[2]][0] is True, "the twin-less payment lost its subscription flag"
    assert flags[gym[2]][1] is True, "the twin-less payment lost its fixed-cost flag"
