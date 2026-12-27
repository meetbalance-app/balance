"""A past day takes off a hand-kept pot exactly the move the transfer pass made, in the pot's currency (#2273).

The one-sided pass moves a hand-kept pot by a bank row in the pot's own currency, at the rate of
the row's own day, and keeps that move on the row (`moved_manual_minor_units`, #1743): the pot's
list, the take-back and the hand-over all read it. The walk back to a past day did not: it took
off the bank row's own amount in the row's currency, converted at the quote of the day being
valued. So a pot moved by 90 euros for 100 dollars read 1010 on a day before the move, where it held
1000, and the past net worth and a past month's Ready to assign (`budget_rollover`, which walks the
one-day read) carried the difference. A move made before the column kept one has nothing else to go
by, and is still walked from the row as before.
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money
from app.models.account import Account
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from app.services import net_worth_history

pytestmark = pytest.mark.asyncio

_CREATED = datetime(2026, 1, 1, 12, 0)
_MOVED = date(2026, 3, 1)
_BEFORE = date(2026, 2, 15)
_AFTER = date(2026, 3, 15)


async def _ledger(db: AsyncSession, *, kept: int | None) -> None:
    """A dollar account paid 100 dollars into a euro pot on 1 March, and the pot read 1000 before.
    The pass moved it by 90 euros at that day's rate; the dollar is quoted at 1.25 now (80 euros)."""
    db.add_all([
        Account(id="usd2273", iban="US00BANK0000022734", name="Dollars", balance=0.0,
                currency="USD", is_active=True, is_manual=False, is_own_account=True,
                created_at=_CREATED),
        Account(id="pot2273", iban="", name="Pot", balance=1090.0 if kept else 1080.0,
                currency="EUR", is_active=True, is_manual=True, is_own_account=True,
                balance_as_of=date(2026, 1, 1), created_at=_CREATED),
        ExchangeRate(currency="USD", rate=0.8, quote="1.25", source="ecb"),
    ])
    await db.flush()
    db.add_all([
        Transaction(id="in2273", account_id="usd2273", booking_date=date(2026, 1, 5),
                    value_date=date(2026, 1, 5), amount=100.0, currency="USD"),
        Transaction(id="out2273", account_id="usd2273", booking_date=_MOVED, value_date=_MOVED,
                    amount=-100.0, currency="USD", is_internal_transfer=True,
                    moved_manual_account_id="pot2273", moved_manual_minor_units=kept),
    ])
    await db.commit()


def _pot(holdings: tuple[net_worth_history.Holding, ...]) -> net_worth_history.Holding:
    (pot,) = [holding for holding in holdings if holding.currency == "EUR"]
    return pot


def _parts(pot: net_worth_history.Holding, day: date) -> dict[str, Decimal]:
    totals: dict[str, Decimal] = {}
    for part in pot.walked_on(day):
        assert isinstance(part, Money)
        totals[part.currency] = totals.get(part.currency, Decimal(0)) + part.amount
    return {code: amount for code, amount in totals.items() if amount}


async def test_a_day_before_the_move_takes_off_exactly_the_kept_move(db_session: AsyncSession) -> None:
    await _ledger(db_session, kept=-9000)

    whole = _pot(await net_worth_history.load_holdings(db_session))
    assert _parts(whole, _BEFORE) == {"EUR": Decimal("1000.00")}, "1090 less the 90 it was moved by"
    assert _parts(whole, _AFTER) == {"EUR": Decimal("1090.00")}

    # The one-day read, which a past month's Ready to assign walks (`budget_rollover`).
    one = _pot(await net_worth_history.load_holdings(db_session, walk_to=_BEFORE))
    assert _parts(one, _BEFORE) == {"EUR": Decimal("1000.00")}


async def test_the_past_net_worth_counts_the_pot_as_it_stood(db_session: AsyncSession) -> None:
    """1000 euros in the pot and 100 dollars (80 euros) still in the account: 1080, not 1090."""
    await _ledger(db_session, kept=-9000)

    history = await net_worth_history.load_history(db_session)
    whole = net_worth_history.resolve(history, _BEFORE).figure
    one = (await net_worth_history.net_worth_on(db_session, _BEFORE)).figure
    assert whole is not None and one is not None
    assert (whole.currency, whole.amount) == ("EUR", Decimal("1080.00"))
    assert one == whole


async def test_a_move_made_before_the_column_is_walked_from_the_row(db_session: AsyncSession) -> None:
    """No kept figure: the row's own amount, as before (#1743's legacy rows)."""
    await _ledger(db_session, kept=None)

    one = _pot(await net_worth_history.load_holdings(db_session, walk_to=_BEFORE))
    whole = _pot(await net_worth_history.load_holdings(db_session))
    assert _parts(one, _BEFORE) == _parts(whole, _BEFORE) == {
        "EUR": Decimal("1080.00"),
        "USD": Decimal("-100.00"),
    }
