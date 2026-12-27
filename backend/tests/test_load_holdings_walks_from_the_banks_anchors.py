"""`load_holdings` on the edges `test_load_holdings_reads_each_component_as_stored.py` has no fixture
for (#3036): the walk of one day from the bank's own anchors, two moves into one pot on one day,
one without its twin, the accounts `gone` reads, and a pot's moves after its anchor, which the
one-day walk took off where the full walk does not.

Accounts are told apart by their balance, which is unique here.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.account_hide_period import AccountHidePeriod
from app.models.transaction import Transaction
from app.services.net_worth_history import LEG_ACCOUNT, Holding, load_holdings

pytestmark = pytest.mark.asyncio

_W = date(2026, 3, 10)


def _account(account_id: str, balance: float, **extra: Any) -> Account:
    fields: dict[str, Any] = {
        "iban": f"XX00{account_id.upper()}",
        "name": account_id,
        "currency": "EUR",
        "is_active": True,
        "is_manual": False,
        "is_own_account": True,
        "balance_source": "provider",
        "created_at": datetime(2025, 1, 1, 12, 0),
    }
    fields.update(extra)
    return Account(id=account_id, balance=balance, **fields)


def _txn(txn_id: str, account_id: str, day: date, amount: float, **extra: Any) -> Transaction:
    return Transaction(
        id=txn_id,
        account_id=account_id,
        booking_date=day,
        value_date=day,
        amount=amount,
        currency="EUR",
        **extra,
    )


def _after(amount: str) -> dict[str, Any]:
    """A booked row's payload with the balance the bank left after it."""
    return {"status": "BOOK", "balance_after_transaction": {"amount": amount, "currency": "EUR"}}


def _accounts(holdings: tuple[Holding, ...]) -> dict[int | None, Holding]:
    by_balance = {h.balance: h for h in holdings if h.leg == LEG_ACCOUNT}
    assert len(by_balance) == sum(1 for h in holdings if h.leg == LEG_ACCOUNT)
    return by_balance


def _sorted(moves: tuple[tuple[date, int | None, str], ...]) -> list[tuple[date, int, str]]:
    return sorted((day, -1 if minor is None else minor, code) for day, minor, code in moves)


async def _anchored(db: AsyncSession) -> None:
    """A, whose bank sent its balance with its bookings of 10 and 15 March, each alone on its day,
    and booked 10 more on 17 March; B, with no balance from its bank, booked 3 on 9 March and 4 on
    13 March."""
    db.add_all([_account("lh2_a", 100.0), _account("lh2_b", 200.0)])
    await db.flush()
    db.add_all(
        [
            _txn("lh2_a1", "lh2_a", _W, -5.0, raw_payload=_after("105.00")),
            _txn("lh2_a2", "lh2_a", _W + timedelta(days=5), -5.0, raw_payload=_after("100.00")),
            _txn("lh2_a3", "lh2_a", _W + timedelta(days=7), -10.0),
            _txn("lh2_b1", "lh2_b", _W - timedelta(days=1), -3.0),
            _txn("lh2_b2", "lh2_b", _W + timedelta(days=3), -4.0),
        ]
    )
    await db.commit()


async def test_a_day_with_an_anchor_of_its_own_is_walked_from_it(db_session: AsyncSession) -> None:
    """Asked for 10 March, which has an anchor itself: what came after is one sum, dated the day
    after, the later anchor not splitting it."""
    await _anchored(db_session)

    a = _accounts(await load_holdings(db_session, walk_to=_W))[10000]

    assert a.anchors == ((_W, 10500), (_W + timedelta(days=5), 10000))
    assert a.moves == ((_W + timedelta(days=1), -1500, "EUR"),)


async def test_a_day_before_the_first_anchor_is_walked_from_that_anchor(
    db_session: AsyncSession,
) -> None:
    """Asked for 8 March, A walks from its first anchor on or after it, 10 March: the booking up to
    it is one sum dated the day after the day asked, what came after it one dated the day after the
    anchor. B, with no anchor, is one sum of both its bookings."""
    await _anchored(db_session)
    walk_to = _W - timedelta(days=2)

    accounts = _accounts(await load_holdings(db_session, walk_to=walk_to))

    assert _sorted(accounts[10000].moves) == [
        (walk_to + timedelta(days=1), -500, "EUR"),
        (_W + timedelta(days=1), -1500, "EUR"),
    ]
    assert accounts[20000].moves == ((walk_to + timedelta(days=1), -700, "EUR"),)


async def test_two_moves_into_one_pot_on_one_day_one_without_its_twin(
    db_session: AsyncSession,
) -> None:
    """Two bank rows of one day moved into the pot, one of them without its twin: both are walked
    out of the pot, the one as what it moved and the other as no figure."""
    db_session.add_all(
        [
            _account("lh2_pot", 50.0, is_manual=True, balance_source="user"),
            _account("lh2_bank", 300.0),
        ]
    )
    await db_session.flush()
    day = _W
    db_session.add_all(
        [
            _txn("lh2_m1", "lh2_bank", day, -5.0, moved_manual_account_id="lh2_pot"),
            _txn("lh2_m2", "lh2_bank", day, -7.0, moved_manual_account_id="lh2_pot"),
        ]
    )
    await db_session.commit()
    await db_session.execute(
        text("UPDATE transactions SET amount_minor = NULL WHERE id = 'lh2_m2'")
    )
    await db_session.commit()

    pot = _accounts(await load_holdings(db_session))[5000]

    assert _sorted(pot.moved_in) == [(day, -1, "EUR"), (day, 500, "EUR")]


async def test_an_account_that_counts_again_is_not_gone(db_session: AsyncSession) -> None:
    """`gone` reads the accounts out of every total now in an open period: one that counts again is
    not among them, even with a period still open on file."""
    db_session.add_all(
        [
            _account("lh2_back", 100.0),
            _account("lh2_out", 200.0, hidden_by_user=True),
        ]
    )
    await db_session.flush()
    db_session.add_all(
        [
            AccountHidePeriod(account_id="lh2_back", hidden_on=_W),
            AccountHidePeriod(account_id="lh2_out", hidden_on=_W),
        ]
    )
    await db_session.commit()

    gone = await load_holdings(db_session, gone=True)

    assert [holding.balance for holding in gone] == [20000]


async def test_a_pots_moves_after_its_anchor_are_left_out_of_the_one_day_walk(
    db_session: AsyncSession,
) -> None:
    """A pot whose balance comes from its own bookings (`transactions`) and the transfer pass's
    moves into it. Its bank sent 1,000 with its booking of 10 on 10 March; the pass moved 20 into it
    on 8 March, and 50 and 30 (that one kept in the pot's currency) on 15 March. On 5 March it held
    1,000 + 10 - 20 = 990: what moved after the anchor is in no walk back from it. The one-day walk
    took the 15 March moves off as well and read 910, where the full walk reads 990."""
    on, anchor, later = date(2026, 3, 5), date(2026, 3, 10), date(2026, 3, 15)
    db_session.add_all(
        [
            _account("lh2_tpot", 1000.0, is_manual=True, balance_source="transactions"),
            _account("lh2_tbank", 300.0),
        ]
    )
    await db_session.flush()
    db_session.add_all(
        [
            _txn("lh2_t1", "lh2_tpot", anchor, -10.0, raw_payload=_after("1000.00")),
            _txn(
                "lh2_t2", "lh2_tbank", date(2026, 3, 8), -20.0, moved_manual_account_id="lh2_tpot"
            ),
            _txn("lh2_t3", "lh2_tbank", later, -50.0, moved_manual_account_id="lh2_tpot"),
            _txn(
                "lh2_t4",
                "lh2_tbank",
                later,
                -30.0,
                moved_manual_account_id="lh2_tpot",
                moved_manual_minor_units=-3000,
            ),
        ]
    )
    await db_session.commit()

    full = _accounts(await load_holdings(db_session))[100000]
    one = _accounts(await load_holdings(db_session, walk_to=on))[100000]

    assert sum(part.amount for part in full.walked_on(on)) == Decimal("990.00")
    assert sum(part.amount for part in one.walked_on(on)) == Decimal("990.00")
    assert _sorted(one.moved_in) == [
        (on + timedelta(days=1), 2000, "EUR"),
        (anchor + timedelta(days=1), 3000, "EUR"),
        (anchor + timedelta(days=1), 5000, "EUR"),
    ]
