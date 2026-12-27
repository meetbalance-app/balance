"""A pot gets back exactly what a transfer moved it by (#1743, point 4).

A transfer in another currency moves a hand-kept pot by its amount converted at the rate of the
row's own booking day (#1642, `transfer_matcher._in_pot_currency`). Taking the move back converted
it AGAIN, at the rate on file for that day by then. The ECB publishes a day's rate in the
afternoon, so a transfer the pass reads on its own booking day is converted at the day before's
rate; once the day's own rate is in, the take-back used that one, and the difference stayed in the
pot. The issue's case: 100 dollars at 0.90 moved the pot 1000 -> 1090; the day's 0.80 came in, and
hiding the row gave back 80, leaving 1010. Here at ECB quotes (#1849): 1.25 dollars to the euro the
day before, 1.6 on the day, so 100 dollars move the pot 1000 -> 1080 and give back 62.50.

Now the pass keeps the move it made on the row (`moved_manual_minor_units`), and the take-back, the
put-back, the hand-over to a booking and the pot's list read that. A move made before the column has
none and is converted again at the rate that made it, a rate typed without an ECB quote included.

Exact (#1849): each move is converted once onto the euro's grid, so the balances compare with `==`.
"""
from __future__ import annotations

from datetime import date, datetime

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.exchange_rate import ExchangeRate, ExchangeRateHistory
from app.models.transaction import Transaction
from app.services.transfer_matcher import (
    hand_over_move,
    match_internal_transfers,
    reverse_pot_move,
)

pytestmark = pytest.mark.asyncio

IBAN_CHK = "NL00KEPTCHK000017431"
IBAN_POT = "NL00KEPTPOT000017432"
DAY_BEFORE = date(2026, 5, 19)  # a Tuesday
BOOKED = date(2026, 5, 20)
_CREATED = datetime(2026, 1, 1, 12, 0)


async def _moved_before_the_days_rate(db: AsyncSession, *, status: str = "BOOK") -> Transaction:
    """A euro pot at 1000 and 100 dollars paid into it on `BOOKED`, read by the pass while the last
    publication is the day before's 1.25 dollars to the euro; then the day's own 1.6 comes in."""
    db.add_all([
        Account(id="chk1743", iban=IBAN_CHK, name="Dollars", balance=0.0, currency="USD",
                is_active=True, is_manual=False, is_own_account=True, created_at=_CREATED),
        Account(id="pot1743", iban=IBAN_POT, name="Savings", balance=1000.0, currency="EUR",
                is_active=True, is_manual=True, is_own_account=True, created_at=_CREATED),
        ExchangeRate(currency="USD", rate=0.80, quote="1.25", source="ecb"),
        ExchangeRateHistory(currency="USD", day=DAY_BEFORE, rate=0.80, quote="1.25", source="ecb"),
    ])
    db.add(Transaction(
        id="d1743", account_id="chk1743", booking_date=BOOKED, value_date=BOOKED, amount=-100.0,
        currency="USD", counterparty_iban=IBAN_POT, counterparty_name="Savings",
        raw_payload={"status": status},
    ))
    await db.commit()

    await match_internal_transfers(db, timeframe_days=2, adjust_manual_balances=True)
    await db.commit()
    pot = await db.get(Account, "pot1743")
    assert pot is not None and pot.balance == 1080.0

    current = await db.get(ExchangeRate, "USD")
    assert current is not None
    current.rate, current.quote = 0.625, "1.6"
    db.add(ExchangeRateHistory(currency="USD", day=BOOKED, rate=0.625, quote="1.6", source="ecb"))
    await db.commit()
    row = await db.get(Transaction, "d1743")
    assert row is not None
    return row


async def test_the_move_is_kept_on_the_row(db_session: AsyncSession) -> None:
    row = await _moved_before_the_days_rate(db_session)
    # Minus 80 euros, in cents of the pot's currency, signed as the row's amount.
    assert row.moved_manual_account_id == "pot1743"
    assert row.moved_manual_minor_units == -8000


async def test_taking_it_back_gives_back_what_it_moved(db_session: AsyncSession) -> None:
    row = await _moved_before_the_days_rate(db_session)
    assert await reverse_pot_move(db_session, row, sign=-1) is True
    pot = await db_session.get(Account, "pot1743")
    assert pot is not None and pot.balance == 1000.0

    # And putting it back makes the same move again.
    assert await reverse_pot_move(db_session, row, sign=1) is True
    assert pot.balance == 1080.0


async def test_a_booking_that_takes_the_move_over_gives_back_its_own(
    db_session: AsyncSession,
) -> None:
    """The pending row moved 80 at the day before's rate; its booking, read once the day's own rate
    is in, is 62.50. The pot takes the difference and the booking carries 62.50, so hiding the
    booking gives back 62.50 and the pot is where it was. Converting the pending row again at the
    day's rate handed over a difference of nothing and left 1017.50."""
    pending = await _moved_before_the_days_rate(db_session, status="PDNG")
    booking = Transaction(
        id="b1743", account_id="chk1743", booking_date=BOOKED, value_date=BOOKED, amount=-100.0,
        currency="USD", counterparty_iban=IBAN_POT, counterparty_name="Savings",
        is_internal_transfer=True, raw_payload={"status": "BOOK"},
    )
    db_session.add(booking)
    await db_session.flush()

    await hand_over_move(db_session, pending, booking)
    pot = await db_session.get(Account, "pot1743")
    assert pot is not None and pot.balance == 1062.5
    assert booking.moved_manual_account_id == "pot1743"
    assert booking.moved_manual_minor_units == -6250
    assert pending.moved_manual_account_id is None
    assert pending.moved_manual_minor_units is None

    assert await reverse_pot_move(db_session, booking, sign=-1) is True
    assert pot.balance == 1000.0


async def test_a_move_made_before_the_column_converts_as_before(db_session: AsyncSession) -> None:
    """The control: a move with nothing kept is converted again at the rate of its day, today's
    behaviour, so the column changes nothing for a row it never saw."""
    row = await _moved_before_the_days_rate(db_session)
    row.moved_manual_minor_units = None
    await db_session.flush()
    assert await reverse_pot_move(db_session, row, sign=-1) is True
    pot = await db_session.get(Account, "pot1743")
    assert pot is not None and pot.balance == 1017.5


async def test_a_move_made_before_the_column_at_a_typed_rate_is_given_back_at_it(
    db_session: AsyncSession,
) -> None:
    """A rate typed without an ECB quote (0.90 euro per dirham) moved the pot 1000 -> 1090 before
    the column kept moves. Taking it back gives back the 90 it made, where the quotes alone gave
    back nothing and left 1090; putting it back makes the same move again."""
    db_session.add_all([
        Account(id="chk_aed", iban="NL00KEPTCHK000017433", name="Dirhams", balance=0.0,
                currency="AED", is_active=True, is_manual=False, is_own_account=True,
                created_at=_CREATED),
        Account(id="pot_aed", iban="NL00KEPTPOT000017434", name="Savings", balance=1090.0,
                currency="EUR", is_active=True, is_manual=True, is_own_account=True,
                created_at=_CREATED),
        ExchangeRate(currency="AED", rate=0.9, source="manual"),
    ])
    row = Transaction(
        id="d_aed", account_id="chk_aed", booking_date=BOOKED, value_date=BOOKED, amount=-100.0,
        currency="AED", counterparty_iban="NL00KEPTPOT000017434", counterparty_name="Savings",
        is_internal_transfer=True, moved_manual_account_id="pot_aed",
    )
    db_session.add(row)
    await db_session.flush()

    assert await reverse_pot_move(db_session, row, sign=-1) is True
    pot = await db_session.get(Account, "pot_aed")
    assert pot is not None and pot.balance == 1000.0
    assert await reverse_pot_move(db_session, row, sign=1) is True
    assert pot.balance == 1090.0


async def test_the_pots_list_says_what_the_pot_moved_not_todays_conversion(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The pot moved 80.00 at 1.25; the quote moved to 1.6, and the list said 62.50 beside a pot
    reading 1080. It says the kept move, and a move made before the column the booking day's
    conversion, not today's (2.0, which would read 50.00)."""
    await _moved_before_the_days_rate(db_session)

    kept = (await client.get("/api/v1/accounts/pot1743/movements")).json()
    assert [(m["amount"], m["currency"]) for m in kept] == [(80.0, "EUR")]

    row = await db_session.get(Transaction, "d1743")
    current = await db_session.get(ExchangeRate, "USD")
    assert row is not None and current is not None
    row.moved_manual_minor_units = None
    current.rate, current.quote = 0.5, "2"
    await db_session.commit()

    legacy = (await client.get("/api/v1/accounts/pot1743/movements")).json()
    assert [(m["amount"], m["currency"]) for m in legacy] == [(62.5, "EUR")]
