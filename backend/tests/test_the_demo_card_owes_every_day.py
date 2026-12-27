"""The Dutch demo card owes something on every day of a month (#2033).

The seed settles last month's card on the 5th and booked the month's first purchase on the 9th. Since
the demo stops at today (#1927), the card owed nothing from the 5th to the 8th, while its story is
that an outstanding amount is what a card is for, and `test_demo_mode` was red on those four days.
The household is built with the clock on each of them: the settlement on the 5th is still booked,
and the card still owes.
"""
from __future__ import annotations

from datetime import date

import pytest
import time_machine
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.models.account import Account
from app.models.transaction import Transaction
from app.services import demo_data
from tests.schema_template import create_schema


@pytest.mark.parametrize("day", ["2026-10-05", "2026-10-06", "2026-10-07", "2026-10-08"])
def test_the_card_owes_after_its_settlement(day: str) -> None:
    engine = create_engine("sqlite://")
    with time_machine.travel(f"{day} 12:00:00", tick=False), Session(engine) as session:
        create_schema(engine)
        demo_data.build_household(session, "nl")
        session.commit()
        owed = session.execute(
            select(Account.balance_minor).where(Account.id == demo_data._CARD_ID)
        ).scalar_one()
        settled = session.execute(
            select(Transaction.id).where(
                Transaction.account_id == demo_data._CARD_ID,
                Transaction.booking_date == date(2026, 10, 5),
                Transaction.is_internal_transfer.is_(True),
            )
        ).all()
    engine.dispose()
    assert len(settled) == 1, "the card is settled on the 5th, so the day after it was measured"
    assert owed < 0, f"on {day} the card owes {owed} cents: an outstanding amount is what a card is for"
