"""What a put-aside envelope kept is counted in ONE place: on its own line, and not in Ready to assign
(#1955).

The designer's answer of 20 September 2026 settles it: hiding lets the envelope exist, so it keeps
its balance, and her R18 runs over every envelope, the hidden ones included -- what the envelopes
hold, put aside or not, plus Ready to assign, is the money on the accounts. Archiving is the other
fact: it hands the balance back. The board read the kept balance onto the hidden line AND left it in
Ready to assign, so the same euros were on offer twice, and *Bring back* then took them out of the
pool a second time.

A LATE INVOICE IS PAID FROM WHAT IT KEPT. Her case for hiding rather than archiving is that a bill
can still land on a wedding that is over; it comes off the kept balance, and Ready to assign does
not move.
"""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from app.models.budget_envelope import BudgetEnvelope
from app.models.category import Category
from app.models.transaction import Transaction
from app.services import budget_envelopes

pytestmark = pytest.mark.asyncio

_TOL = 0.005


def _month(offset: int) -> str:
    """Relative to the month the suite runs in: whether a month is past decides its peildatum."""
    return budget_envelopes.shift_month_key(
        budget_envelopes.month_key_for_date(today_local()), offset
    )


#: The month the wedding was budgeted and paid in, and the month after it.
_ENDED = _month(-2)
_LATER = _month(-1)


def _day(month_key: str, day: int) -> date:
    return date(int(month_key[:4]), int(month_key[5:]), day)


async def _seed(db: AsyncSession) -> None:
    db.add(
        Account(
            id="acc_aside", iban="NL91SPNASID000001", name="Payment account",
            balance=1000.0, currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    db.add(Category(id="cat_wedding", name="Wedding", monthly_budget=300.0))
    db.add(
        BudgetEnvelope(
            id="env_wedding", month_key=_ENDED, category_id="cat_wedding",
            opening_balance=0.0, budgeted_amount=300.0, spent_amount=88.0,
            closing_balance=212.0, rollover_in=0.0, rollover_out=0.0, status="open",
        )
    )
    db.add(
        Transaction(
            id="txn_flowers", account_id="acc_aside", booking_date=_day(_ENDED, 14),
            value_date=_day(_ENDED, 14), amount=-88.0, currency="EUR",
            category_id="cat_wedding", counterparty_name="Florist", is_internal_transfer=False,
        )
    )
    await db.commit()


async def _board(client: AsyncClient, month_key: str) -> dict[str, Any]:
    resp = await client.get("/api/v1/budgets/envelopes", params={"month_key": month_key})
    assert resp.status_code == 200, resp.text
    return resp.json()


async def _put_aside(
    client: AsyncClient, hidden: bool = True, category_id: str = "cat_wedding"
) -> None:
    resp = await client.patch(
        f"/api/v1/categories/{category_id}", json={"is_hidden_from_budgets": hidden}
    )
    assert resp.status_code == 200, resp.text


def _kept(board: dict[str, Any]) -> float:
    """What the put-aside envelopes hold, as the hidden line prints it; a shortfall holds nothing."""
    return sum(max(row["balance"], 0.0) for row in board["hidden"])


def _r18(board: dict[str, Any]) -> float:
    """Her proof, over every envelope, the hidden ones included: what is left over when Ready to
    assign, what the rows hold, what they are short and what was put aside come off the accounts.
    Zero when every euro is in exactly one place."""
    return board["accounts_total"] - (
        board["ready_to_assign"]
        + board["total_available"]
        + board["total_overspent"]
        + _kept(board)
    )


async def test_the_balance_it_kept_is_not_offered_again(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """THE ISSUE'S ACCEPTANCE. Putting the envelope aside moves its 212 from a row to the hidden
    line, and Ready to assign stays where it was: the 212 is in one place, not in two."""
    await _seed(db_session)
    shown = await _board(client, _ENDED)
    assert next(i for i in shown["items"] if i["category_id"] == "cat_wedding")[
        "available_amount"
    ] == pytest.approx(212.0, abs=_TOL)

    await _put_aside(client)
    aside = await _board(client, _ENDED)

    assert [(row["category_id"], row["balance"]) for row in aside["hidden"]] == [
        ("cat_wedding", pytest.approx(212.0, abs=_TOL))
    ]
    assert aside["ready_to_assign"] == pytest.approx(shown["ready_to_assign"], abs=_TOL)
    assert _r18(shown) == pytest.approx(0.0, abs=_TOL)
    assert _r18(aside) == pytest.approx(0.0, abs=_TOL)


async def test_bringing_it_back_takes_nothing_from_ready_to_assign(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """*Bring back* returns the envelope WITH its money, and that money was never in the pool."""
    await _seed(db_session)
    await _put_aside(client)
    aside = await _board(client, _ENDED)

    await _put_aside(client, hidden=False)
    back = await _board(client, _ENDED)

    assert back["hidden"] == []
    assert next(i for i in back["items"] if i["category_id"] == "cat_wedding")[
        "available_amount"
    ] == pytest.approx(212.0, abs=_TOL)
    assert back["ready_to_assign"] == pytest.approx(aside["ready_to_assign"], abs=_TOL)


async def test_a_late_invoice_is_paid_from_what_it_kept(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """HER CASE FOR HIDING OVER ARCHIVING: a bill lands on the wedding a month after it was put
    aside. It comes off the 212 the envelope kept, and Ready to assign does not move."""
    await _seed(db_session)
    await _put_aside(client)
    before = await _board(client, _LATER)

    db_session.add(
        Transaction(
            id="txn_late_invoice", account_id="acc_aside", booking_date=_day(_LATER, 3),
            value_date=_day(_LATER, 3), amount=-120.0, currency="EUR",
            category_id="cat_wedding", counterparty_name="Photographer",
            is_internal_transfer=False,
        )
    )
    # The bank's balance moves with the booking, as a sync would move it.
    account = await db_session.get(Account, "acc_aside")
    assert account is not None
    account.balance = 880.0
    await db_session.commit()
    after = await _board(client, _LATER)

    assert [(row["category_id"], row["balance"]) for row in after["hidden"]] == [
        ("cat_wedding", pytest.approx(92.0, abs=_TOL))
    ]
    assert after["accounts_total"] == pytest.approx(before["accounts_total"] - 120.0, abs=_TOL)
    assert after["ready_to_assign"] == pytest.approx(before["ready_to_assign"], abs=_TOL)
    assert _r18(after) == pytest.approx(0.0, abs=_TOL)


async def _seed_branch(db: AsyncSession, trip_budget: float, flights_budget: float) -> None:
    """A *Trip* group with *Flights* under it, each with a row in the ended month: the group's
    holds 300, the child's was given 100 and spent 30 of it."""
    db.add(
        Account(
            id="acc_aside", iban="NL91SPNASID000001", name="Payment account",
            balance=1000.0, currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    db.add(Category(id="cat_trip", name="Trip", monthly_budget=trip_budget))
    db.add(
        Category(
            id="cat_flights", name="Flights", monthly_budget=flights_budget, parent_id="cat_trip"
        )
    )
    for category_id, assigned in (("cat_trip", 300.0), ("cat_flights", 100.0)):
        db.add(
            BudgetEnvelope(
                id=f"env_{category_id}", month_key=_ENDED, category_id=category_id,
                opening_balance=0.0, budgeted_amount=assigned, spent_amount=0.0,
                closing_balance=assigned, rollover_in=0.0, rollover_out=0.0, status="open",
            )
        )
    db.add(
        Transaction(
            id="txn_booked", account_id="acc_aside", booking_date=_day(_ENDED, 10),
            value_date=_day(_ENDED, 10), amount=-30.0, currency="EUR",
            category_id="cat_flights", counterparty_name="Airline", is_internal_transfer=False,
        )
    )
    await db.commit()


@pytest.mark.parametrize(
    ("trip_budget", "flights_budget", "put_aside", "keeps"),
    [
        # The group whose budget moved down to its child (the board's holding row): it keeps what
        # its own row held, and the child's bookings stay the child's.
        pytest.param(0.0, 100.0, "cat_trip", 300.0, id="group-put-aside"),
        # The child put aside under a group that still holds money: it keeps its own bookings,
        # and the group's row does not take them over.
        pytest.param(0.0, 100.0, "cat_flights", 70.0, id="child-under-a-holding-group"),
        # The child put aside under a budgeted parent was never an envelope of its own (the
        # parent wins): it keeps nothing, and its bookings stay the parent's.
        pytest.param(300.0, 0.0, "cat_flights", 0.0, id="child-under-a-budgeted-parent"),
    ],
)
async def test_a_booking_in_a_branch_counts_once(
    client: AsyncClient,
    db_session: AsyncSession,
    trip_budget: float,
    flights_budget: float,
    put_aside: str,
    keeps: float,
) -> None:
    """ONE BOOKING, ONE ENVELOPE, where a put-aside envelope and a board envelope share a branch.
    The board's walk and the hidden line's stop at each other's envelopes, so putting aside,
    a booking on the child and bringing back each leave Ready to assign where it was."""
    await _seed_branch(db_session, trip_budget, flights_budget)
    shown = await _board(client, _ENDED)

    await _put_aside(client, category_id=put_aside)
    aside = await _board(client, _ENDED)
    assert [(row["category_id"], row["balance"]) for row in aside["hidden"]] == [
        (put_aside, pytest.approx(keeps, abs=_TOL))
    ]
    assert aside["ready_to_assign"] == pytest.approx(shown["ready_to_assign"], abs=_TOL)

    db_session.add(
        Transaction(
            id="txn_late", account_id="acc_aside", booking_date=_day(_ENDED, 20),
            value_date=_day(_ENDED, 20), amount=-40.0, currency="EUR",
            category_id="cat_flights", counterparty_name="Airline", is_internal_transfer=False,
        )
    )
    account = await db_session.get(Account, "acc_aside")
    assert account is not None
    account.balance = 960.0
    await db_session.commit()
    booked = await _board(client, _ENDED)
    assert booked["accounts_total"] == pytest.approx(aside["accounts_total"] - 40.0, abs=_TOL)
    assert booked["ready_to_assign"] == pytest.approx(aside["ready_to_assign"], abs=_TOL)

    await _put_aside(client, hidden=False, category_id=put_aside)
    back = await _board(client, _ENDED)
    assert back["ready_to_assign"] == pytest.approx(booked["ready_to_assign"], abs=_TOL)
    for board in (shown, aside, booked, back):
        assert _r18(board) == pytest.approx(0.0, abs=_TOL)


async def test_auto_assign_caps_against_the_same_pool(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The menu's cap is Ready to assign too, so it may not offer the kept balance either."""
    await _seed(db_session)
    await _put_aside(client)
    board = await _board(client, _ENDED)

    capped = await budget_envelopes._auto_assign_board(db_session, _ENDED)

    assert capped.pool is not None
    assert float(capped.pool.amount) == pytest.approx(board["ready_to_assign"], abs=_TOL)
    assert _r18(board) == pytest.approx(0.0, abs=_TOL)
