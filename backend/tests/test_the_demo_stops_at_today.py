"""Neither demo household books a row after today (#1927).

Both builders booked the whole running month: `demo_data._clamp_day` holds a day to the month's end,
not to today. A bill due later in the month was then already in the balances Safe to spend starts
from, and among the bills it sets apart as well: on 3 October the American demo counted eleven bills
twice and the Dutch ten, and the transaction list showed rows dated after today. A recurring row
keeps its day of the month, and a day still to come is not booked yet. Each household is built with
the clock on the first, the fifteenth and the last day of a month.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from functools import cache

import pytest
import time_machine
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.models.account import Account
from app.models.transaction import Transaction
from app.services import demo_data, demo_household_us
from tests.schema_template import create_schema

_DAYS = ("2026-10-01", "2026-10-15", "2026-10-31")
_LAST = "2026-10-31"

#: What each account opens with in its builder, in cents, for the accounts whose balance the builder
#: carries along with the rows it books: the rest are stated (a loan, a broker's cash, PayPal's).
_OPENING: dict[str, dict[str, int]] = {
    "nl": {
        demo_data._CHECKING_ID: 520000,
        demo_data._VASTE_ID: 310000,
        demo_data._SAVINGS_ID: 480000,
        demo_data._EMERGENCY_ID: 720000,
        demo_data._CARD_ID: 0,
    },
    "us": {
        demo_household_us.CHECKING_ID: 420000,
        demo_household_us.SAVINGS_ID: 600000,
        demo_household_us.VISA_ID: 0,
        demo_household_us.MASTERCARD_ID: 0,
    },
}


@dataclass(frozen=True)
class _Demo:
    today: date
    #: `id -> (account, day, amount in cents, the row it is linked to)`
    rows: dict[str, tuple[str, date, int, str | None]]
    #: `account -> balance in cents`
    balances: dict[str, int]


@cache
def _demo(household: str, day: str) -> _Demo:
    """`household` built with the clock at noon on `day`, the way `seed_demo_db` builds it."""
    engine = create_engine("sqlite://")
    with time_machine.travel(f"{day} 12:00:00", tick=False), Session(engine) as session:
        create_schema(engine)
        demo_data.build_household(session, household)
        session.commit()
        rows = session.execute(select(
            Transaction.id, Transaction.account_id, Transaction.booking_date, Transaction.amount_minor,
            Transaction.matched_transfer_id,
        )).all()
        balances = dict(session.execute(select(Account.id, Account.balance_minor)).tuples().all())
        assert session.execute(select(func.count()).select_from(Transaction)).scalar_one() == len(rows)
    engine.dispose()
    return _Demo(
        today=date.fromisoformat(day),
        rows={row_id: (account, booked, cents, linked) for row_id, account, booked, cents, linked in rows},
        balances=balances,
    )


@pytest.mark.parametrize("household", demo_data.DEMO_HOUSEHOLDS)
@pytest.mark.parametrize("day", _DAYS)
def test_no_row_is_booked_after_today(household: str, day: str) -> None:
    demo = _demo(household, day)
    ahead = sorted(booked for _account, booked, _cents, _linked in demo.rows.values() if booked > demo.today)
    assert ahead == [], f"{len(ahead)} row(s) after {demo.today}, the first on {ahead[0]}"


@pytest.mark.parametrize("household", demo_data.DEMO_HOUSEHOLDS)
@pytest.mark.parametrize("day", _DAYS[:2])
def test_the_running_month_holds_every_row_whose_day_has_come(household: str, day: str) -> None:
    """Built on the 1st or the 15th, the household holds the very rows it holds built on the month's
    last day up to that day, and none after it: each keeps its day, its amount and its account, and
    the months before are untouched. A pair whose other half lies ahead waits with it, as the
    purchase on PayPal waits for the bank's payment for it."""
    demo, whole = _demo(household, day), _demo(household, _LAST)
    ahead = {row_id for row_id, (_account, booked, _cents, _linked) in whole.rows.items() if booked > demo.today}
    links = {row_id: linked for row_id, (*_rest, linked) in whole.rows.items() if linked is not None}
    waiting = ahead | {links[row_id] for row_id in ahead if row_id in links} | {
        row_id for row_id, linked in links.items() if linked in ahead
    }
    assert ahead, "nothing lies ahead of this day, so nothing was measured"
    expected = {row_id: row for row_id, row in whole.rows.items() if row_id not in waiting}
    assert demo.rows == expected


@pytest.mark.parametrize("household", demo_data.DEMO_HOUSEHOLDS)
@pytest.mark.parametrize("day", _DAYS)
def test_each_balance_is_what_its_booked_rows_make_it(household: str, day: str) -> None:
    """A balance the builder carries along with its rows is the account's opening plus the rows it
    booked, to the cent: the buffer and the card's balance due read these balances, and Safe to
    spend sets the bills still to come apart from them. The one row left out is the pending half of
    the payment listed twice: the balance moved once."""
    demo = _demo(household, day)
    for account, opening in _OPENING[household].items():
        booked = sum(
            cents
            for row_id, (on, _day, cents, _linked) in demo.rows.items()
            if on == account and row_id != "demo-duplicate-pending"
        )
        assert demo.balances[account] == opening + booked, account
