"""The money moves with the category (#2187, point 2; the owner's ruling A of 12 October 2026).

`PATCH /categories/{id}` putting an unbudgeted envelope that holds money under a group that carries
the budget for its branch: there it is no envelope any more (the group's budget covers it,
`holding_candidates`), so the board drops its row. Without more, what it held went back to Ready
to assign without a word; the ruling of 9 October refused the move instead.

The ruling of 12 October, verbatim: "The money moves with the category, and the user sees one line
saying so ... Nothing goes back to Ready to assign silently. Test: the balance before and after the
move, and Ready to assign unchanged." So each test reads the board before and after: the group's
balance rises by what the category held, Ready to assign stays where it was, and the answer
carries the one line's data. Compared within half a cent, as every board test here is.
"""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.budget_envelope import BudgetEnvelope
from app.models.budget_envelope_posting import BudgetEnvelopePosting
from app.models.category import Category
from app.models.transaction import Transaction
from app.services import budget_envelopes

pytestmark = pytest.mark.asyncio

_TODAY = "2026-09-15 12:00:00"
_SEPT = "2026-09"
_TOL = 0.005
_GROUP = "cat_2187_house"
_LOOSE = "cat_2187_loose_group"
_CAR = "cat_2187_car"
_FUEL = "cat_2187_fuel"
_HOLDER = "cat_2187_holiday"
_SHORT = "cat_2187_repairs"
_EMPTY = "cat_2187_tools"
_ASIDE = "cat_2187_wedding"
_BUDGETED = "cat_2187_garden"


def _row(category_id: str, month: str, budgeted: float) -> BudgetEnvelope:
    return BudgetEnvelope(
        id=f"env_2187_{category_id}_{month}", month_key=month, category_id=category_id,
        opening_balance=0.0, budgeted_amount=budgeted, spent_amount=0.0, rollover_in=0.0,
        rollover_out=0.0, closing_balance=budgeted, status="closed",
    )


async def _ledger(db: AsyncSession) -> None:
    """A budgeted group (House, 500) and an unbudgeted one; beside them, without a budget: Holiday
    holding the 120 August assigned it, Repairs 30 short (August assigned nothing, spent 30), Tools
    that never held anything but had a row, Wedding put aside holding 200, and Garden, budgeted at
    80 and holding it. Car is a second budgeted group (200); Fuel hangs under House and spent 40."""
    for category in (await db.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
    db.add(
        Account(
            id="acc_2187_move", iban="NL91SPN2187000002", name="Payment account", balance=3000.0,
            currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    db.add_all(
        [
            Category(id=_GROUP, name="House", monthly_budget=500.0),
            Category(id=_LOOSE, name="Leisure", monthly_budget=0.0),
            Category(id=_HOLDER, name="Holiday", monthly_budget=0.0),
            Category(id=_SHORT, name="Repairs", monthly_budget=0.0),
            Category(id=_EMPTY, name="Tools", monthly_budget=0.0),
            Category(id=_ASIDE, name="Wedding", monthly_budget=0.0, is_hidden_from_budgets=True),
            Category(id=_BUDGETED, name="Garden", monthly_budget=80.0),
            Category(id=_CAR, name="Car", monthly_budget=200.0),
        ]
    )
    await db.flush()
    db.add(Category(id=_FUEL, name="Fuel", monthly_budget=0.0, parent_id=_GROUP))
    await db.flush()
    db.add_all(
        [
            _row(_HOLDER, "2026-08", 120.0),
            _row(_SHORT, "2026-08", 0.0),
            _row(_EMPTY, "2026-08", 0.0),
            _row(_ASIDE, "2026-08", 200.0),
        ]
    )
    db.add(
        Transaction(
            id="txn_2187_repairs", account_id="acc_2187_move", booking_date=date(2026, 9, 4),
            value_date=date(2026, 9, 4), amount=-30.0, currency="EUR", category_id=_SHORT,
            counterparty_name="Plumber", is_internal_transfer=False,
        )
    )
    db.add(
        Transaction(
            id="txn_2187_fuel", account_id="acc_2187_move", booking_date=date(2026, 9, 6),
            value_date=date(2026, 9, 6), amount=-40.0, currency="EUR", category_id=_FUEL,
            counterparty_name="Station", is_internal_transfer=False,
        )
    )
    await db.commit()


async def _patch(
    client: AsyncClient, category_id: str, body: dict, today: str = _TODAY
) -> tuple[int, Any]:
    with time_machine.travel(today, tick=False):
        response = await client.patch(f"/api/v1/categories/{category_id}", json=body)
    return response.status_code, response.json()


async def _board(
    client: AsyncClient, month_key: str = _SEPT, today: str = _TODAY
) -> dict[str, Any]:
    with time_machine.travel(today, tick=False):
        response = await client.get("/api/v1/budgets/envelopes", params={"month_key": month_key})
    assert response.status_code == 200, response.text
    board: dict[str, Any] = response.json()
    return board


def _available(board: dict[str, Any], category_id: str) -> float | None:
    """A row's balance as the board prints it; None when the board has no row for it."""
    rows = [row for row in board["items"] if row["category_id"] == category_id]
    return rows[0]["available_amount"] if rows else None


def _aside(board: dict[str, Any], category_id: str) -> float | None:
    rows = [row for row in board["hidden"] if row["category_id"] == category_id]
    return rows[0]["balance"] if rows else None


async def _parent(db: AsyncSession, category_id: str) -> str | None:
    result = await db.execute(
        select(Category.parent_id)
        .where(Category.id == category_id)
        .execution_options(populate_existing=True)
    )
    return result.scalar_one()


async def _stored(db: AsyncSession) -> list[tuple[Any, ...]]:
    """Every envelope row as stored, with how many postings it holds — what a write would change."""
    postings = (
        select(func.count(BudgetEnvelopePosting.id))
        .where(BudgetEnvelopePosting.envelope_id == BudgetEnvelope.id)
        .scalar_subquery()
    )
    result = await db.execute(
        select(
            BudgetEnvelope.month_key,
            BudgetEnvelope.category_id,
            BudgetEnvelope.budgeted_amount,
            BudgetEnvelope.rollover_out,
            BudgetEnvelope.closing_balance,
            BudgetEnvelope.status,
            postings,
        )
        .order_by(BudgetEnvelope.month_key, BudgetEnvelope.category_id)
        .execution_options(populate_existing=True)
    )
    return [tuple(row) for row in result.all()]


@pytest.mark.parametrize(
    ("category_id", "held"), [(_HOLDER, 120.0), (_BUDGETED, 80.0)]
)
async def test_the_money_moves_with_the_category_and_the_pool_stays(
    client: AsyncClient, db_session: AsyncSession, category_id: str, held: float
) -> None:
    """THE RULING'S OWN TEST. Holiday holds the 120 August assigned it; Garden holds its 80 and has
    its budget cleared in the same request. Under House each is no envelope: its row goes, House
    rises by exactly what it held, Ready to assign does not move, and the answer says so."""
    await _ledger(db_session)
    before = await _board(client)
    assert _available(before, category_id) == pytest.approx(held, abs=_TOL)
    house = _available(before, _GROUP)
    assert house is not None
    months = [_SEPT, _OCT, _NOV, _DEC, _JAN]
    pool = await _pool(client, months, _TODAY)

    body = {"parent_id": _GROUP} | ({"monthly_budget": 0} if category_id == _BUDGETED else {})
    status, answer = await _patch(client, category_id, body)

    assert status == 200, answer
    assert await _parent(db_session, category_id) == _GROUP
    assert answer["money_moved"]["group_id"] == _GROUP
    assert answer["money_moved"]["group_name"] == "House"
    assert [m["month_key"] for m in answer["money_moved"]["months"]] == [_SEPT]
    assert answer["money_moved"]["months"][0]["amount"] == pytest.approx(held, abs=_TOL)
    after = await _board(client)
    assert _available(after, category_id) is None
    assert _available(after, _GROUP) == pytest.approx(house + held, abs=_TOL)
    assert after["ready_to_assign"] == pytest.approx(before["ready_to_assign"], abs=_TOL)
    # Garden's budget is cleared in the same request: from October 80 less is planned for it, and
    # the answer says the pool rises by it there (OA-24); Holiday's move leaves every month alone.
    pool_after = await _pool(client, months, _TODAY)
    for month in months:
        assert _rta_in(answer, month) == pytest.approx(pool_after[month] - pool[month], abs=_TOL)
    assert _rta_in(answer, _OCT) == pytest.approx(80.0 if category_id == _BUDGETED else 0.0, abs=_TOL)
    # Each month ahead counted Garden's 80 plan (#2748), so clearing it frees 80 more in each one:
    # 160 in November, 320 by January, and the answer says so by its step.
    assert pool_after[_JAN] - pool[_JAN] == pytest.approx(
        320.0 if category_id == _BUDGETED else 0.0, abs=_TOL
    )
    step = answer["money_moved"]["ready_to_assign_each_month_after"]
    if category_id == _BUDGETED:
        assert step == pytest.approx(80.0, abs=_TOL)
    else:
        assert step in (None, 0.0)


async def test_a_put_aside_balance_moves_with_it_too(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Wedding is put aside holding 200, on the board's hidden line and out of the pool. Under a
    budgeted parent a put-aside category keeps nothing (`_put_aside_envelope`), so the 200 moves to
    House and the pool stays."""
    await _ledger(db_session)
    before = await _board(client)
    assert _aside(before, _ASIDE) == pytest.approx(200.0, abs=_TOL)
    house = _available(before, _GROUP)
    assert house is not None

    status, answer = await _patch(client, _ASIDE, {"parent_id": _GROUP})

    assert status == 200, answer
    assert answer["money_moved"]["months"][0]["amount"] == pytest.approx(200.0, abs=_TOL)
    after = await _board(client)
    # The hidden line lists every put-aside category; one under a budgeted parent keeps nothing.
    assert _aside(after, _ASIDE) == pytest.approx(0.0, abs=_TOL)
    assert _available(after, _GROUP) == pytest.approx(house + 200.0, abs=_TOL)
    assert after["ready_to_assign"] == pytest.approx(before["ready_to_assign"], abs=_TOL)
    assert _rta_reported(answer) == {}


async def test_its_spend_and_its_closed_history_stay_with_the_money(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Holiday spent 20 in August, a closed month, and 50 in September, so it holds 50. House has
    a closed August of its own. Under House the walk folds ALL of Holiday's spend into House, the
    closed August's too, so a move of only the 50 would leave House 70 short and that 70 in the
    pool: what moves is what brings House to its balance plus Holiday's. The closed month is not
    written: its rows and postings are what they were."""
    await _ledger(db_session)
    db_session.add(_row(_GROUP, "2026-08", 500.0))
    for day, month, amount in ((date(2026, 8, 10), "08", -20.0), (date(2026, 9, 10), "09", -50.0)):
        db_session.add(
            Transaction(
                id=f"txn_2187_holiday_{month}", account_id="acc_2187_move", booking_date=day,
                value_date=day, amount=amount, currency="EUR", category_id=_HOLDER,
                counterparty_name="Airline", is_internal_transfer=False,
            )
        )
    await db_session.commit()
    before = await _board(client)
    assert _available(before, _HOLDER) == pytest.approx(50.0, abs=_TOL)
    house = _available(before, _GROUP)
    assert house is not None
    august = [row for row in await _stored(db_session) if row[0] == "2026-08"]

    status, answer = await _patch(client, _HOLDER, {"parent_id": _GROUP})

    assert status == 200, answer
    assert answer["money_moved"]["months"][0]["amount"] == pytest.approx(50.0, abs=_TOL)
    after = await _board(client)
    assert _available(after, _GROUP) == pytest.approx(house + 50.0, abs=_TOL)
    assert after["ready_to_assign"] == pytest.approx(before["ready_to_assign"], abs=_TOL)
    assert _rta_reported(answer) == {}
    assert [row for row in await _stored(db_session) if row[0] == "2026-08"] == august


async def test_a_shortfall_moves_with_the_category_into_the_group(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Repairs is 30 short (spent 30, assigned nothing). Its spend is House's now, so House carries
    the shortfall and is 30 lower; nothing is written for it, and the answer names the shortfall.
    The pool rises by the 30 it was carrying for Repairs, as when a reader covers an overspend from
    another envelope by hand -- the owner's decision OA-24 of 31 October 2026."""
    await _ledger(db_session)
    before = await _board(client)
    assert _available(before, _SHORT) == pytest.approx(-30.0, abs=_TOL)
    house = _available(before, _GROUP)
    assert house is not None
    stored = await _stored(db_session)

    status, answer = await _patch(client, _SHORT, {"parent_id": _GROUP})

    assert status == 200, answer
    assert answer["money_moved"]["months"] == [
        {"month_key": _SEPT, "amount": pytest.approx(-30.0, abs=_TOL)}
    ]
    assert await _stored(db_session) == stored
    after = await _board(client)
    assert _available(after, _SHORT) is None
    assert _available(after, _GROUP) == pytest.approx(house - 30.0, abs=_TOL)
    # OA-24 (the owner, 31 October 2026): the 30 the pool carried for Repairs comes back, and the
    # answer says so.
    assert after["ready_to_assign"] == pytest.approx(before["ready_to_assign"] + 30.0, abs=_TOL)
    assert _rta_reported(answer) == {
        _SEPT: pytest.approx(30.0, abs=_TOL), _OCT: pytest.approx(30.0, abs=_TOL)
    }


@pytest.mark.parametrize(
    ("category_id", "parent_id"),
    [
        (_EMPTY, _GROUP),  # holds nothing: nothing to move
        (_HOLDER, _LOOSE),  # a group without a budget: the envelope keeps its row
    ],
)
async def test_a_move_that_carries_no_money_writes_none(
    client: AsyncClient, db_session: AsyncSession, category_id: str, parent_id: str
) -> None:
    await _ledger(db_session)
    before = await _board(client)
    stored = await _stored(db_session)

    status, answer = await _patch(client, category_id, {"parent_id": parent_id})

    assert status == 200, answer
    assert answer["money_moved"] is None
    assert await _parent(db_session, category_id) == parent_id
    assert await _stored(db_session) == stored
    after = await _board(client)
    assert after["ready_to_assign"] == pytest.approx(before["ready_to_assign"], abs=_TOL)
    if parent_id == _LOOSE:
        assert _available(after, _HOLDER) == pytest.approx(120.0, abs=_TOL)
    if parent_id == _GROUP:
        assert _available(after, _GROUP) == pytest.approx(_available(before, _GROUP), abs=_TOL)


# MONEY IN A LATER MONTH (#2222, item 1): an envelope empty today but assigned money in a later
# open month carries that money too.
_CHRISTMAS = "cat_2222_christmas"
_BIRTHDAY = "cat_2222_birthday"
_TRIP = "cat_2222_trip"
_LATER_EMPTY = "cat_2222_spare"


def _later(category_id: str, month: str, budgeted: float) -> BudgetEnvelope:
    return BudgetEnvelope(
        id=f"env_2222_{category_id}_{month}", month_key=month, category_id=category_id,
        opening_balance=0.0, budgeted_amount=budgeted, spent_amount=0.0, rollover_in=0.0,
        rollover_out=0.0, closing_balance=budgeted, status="open",
    )


async def _later_ledger(db: AsyncSession) -> None:
    """House and Leisure as above; without a budget and holding nothing in September: Christmas
    assigned 75 in October, Birthday 40 in November (October has no row), Trip put aside with 90
    assigned in October, and Spare with an October row that assigns nothing. House has its rows of
    October and November written, its plan of 500 in each, and none in December."""
    await _ledger(db)
    db.add_all([_later(_GROUP, "2026-10", 500.0), _later(_GROUP, "2026-11", 500.0)])
    db.add_all(
        [
            Category(id=_CHRISTMAS, name="Christmas", monthly_budget=0.0),
            Category(id=_BIRTHDAY, name="Birthday", monthly_budget=0.0),
            Category(id=_TRIP, name="Trip", monthly_budget=0.0, is_hidden_from_budgets=True),
            Category(id=_LATER_EMPTY, name="Spare", monthly_budget=0.0),
        ]
    )
    await db.flush()
    db.add_all(
        [
            _later(_CHRISTMAS, "2026-10", 75.0),
            _later(_BIRTHDAY, "2026-11", 40.0),
            _later(_TRIP, "2026-10", 90.0),
            _later(_LATER_EMPTY, "2026-10", 0.0),
        ]
    )
    await db.commit()


@pytest.mark.parametrize(
    ("category_id", "month", "held", "aside"),
    [
        (_CHRISTMAS, "2026-10", 75.0, False),
        (_BIRTHDAY, "2026-11", 40.0, False),
        (_TRIP, "2026-10", 90.0, True),
    ],
)
async def test_money_assigned_in_a_later_month_moves_in_that_month(
    client: AsyncClient,
    db_session: AsyncSession,
    category_id: str,
    month: str,
    held: float,
    aside: bool,
) -> None:
    """Empty in September, money assigned in October or November: it moves to House in the month
    it was assigned in, and that month's pool stays where it was. September does not move."""
    await _later_ledger(db_session)
    september = await _board(client)
    before = await _board(client, month)
    december = await _board(client, "2026-12")
    shown = _aside(before, category_id) if aside else _available(before, category_id)
    assert shown == pytest.approx(held, abs=_TOL)
    house = _available(before, _GROUP)
    assert house is not None

    status, answer = await _patch(client, category_id, {"parent_id": _GROUP})

    assert status == 200, answer
    assert answer["money_moved"]["months"] == [
        {"month_key": month, "amount": pytest.approx(held, abs=_TOL)}
    ]
    after = await _board(client, month)
    assert _available(after, category_id) is None
    assert _aside(after, category_id) == (pytest.approx(0.0, abs=_TOL) if aside else None)
    assert _available(after, _GROUP) == pytest.approx(house + held, abs=_TOL)
    assert after["ready_to_assign"] == pytest.approx(before["ready_to_assign"], abs=_TOL)
    september_after = await _board(client)
    assert september_after["ready_to_assign"] == pytest.approx(
        september["ready_to_assign"], abs=_TOL
    )
    assert _available(september_after, _GROUP) == pytest.approx(
        _available(september, _GROUP), abs=_TOL
    )
    # The month after the last one moved, where House has no row: the plan is not counted twice.
    december_after = await _board(client, "2026-12")
    assert december_after["ready_to_assign"] == pytest.approx(
        december["ready_to_assign"], abs=_TOL
    )
    assert _available(december_after, _GROUP) == pytest.approx(
        (_available(december, _GROUP) or 0.0) + held, abs=_TOL
    )


async def test_a_month_ahead_without_a_row_moves_no_plan_and_the_answer_says_what_it_frees(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Garden plans 80 and holds it in September, has no October row and 50 assigned in November;
    House has a November row and none in October. Garden's budget is cleared as it moves. October
    counted Garden's plan (#2748) but nothing was assigned there, so only September's 80 and
    November's 50 move, and House needs no October row. The plan stops with the move, so October
    frees its 80, and from December each month frees 80 more than the one before: the answer's
    months and its step say what the board prints."""
    await _ledger(db_session)
    db_session.add_all([_later(_BUDGETED, "2026-11", 50.0), _later(_GROUP, "2026-11", 500.0)])
    await db_session.commit()
    months = [_SEPT, _OCT, _NOV, _DEC, _JAN]
    pool = await _pool(client, months, _TODAY)

    status, answer = await _patch(client, _BUDGETED, {"parent_id": _GROUP, "monthly_budget": 0})

    assert status == 200, answer
    moved = answer["money_moved"]
    assert moved["months"] == [
        {"month_key": _SEPT, "amount": pytest.approx(80.0, abs=_TOL)},
        {"month_key": _NOV, "amount": pytest.approx(50.0, abs=_TOL)},
    ]
    assert [m["month_key"] for m in moved["ready_to_assign"]] == [_SEPT, _OCT, _NOV, _DEC]
    assert moved["ready_to_assign_each_month_after"] == pytest.approx(80.0, abs=_TOL)
    pool_after = await _pool(client, months, _TODAY)
    freed = {month: pool_after[month] - pool[month] for month in months}
    assert freed == pytest.approx(
        {_SEPT: 0.0, _OCT: 80.0, _NOV: 80.0, _DEC: 160.0, _JAN: 240.0}, abs=_TOL
    )
    for month in months:
        assert _rta_in(answer, month) == pytest.approx(freed[month], abs=_TOL), month
    stored = await db_session.execute(
        select(BudgetEnvelope.category_id).where(BudgetEnvelope.month_key == _OCT)
    )
    assert stored.scalars().all() == [], "October takes no row"


async def test_a_later_row_that_assigns_nothing_moves_nothing(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _later_ledger(db_session)
    stored = await _stored(db_session)

    status, answer = await _patch(client, _LATER_EMPTY, {"parent_id": _GROUP})

    assert status == 200, answer
    assert answer["money_moved"] is None
    assert await _parent(db_session, _LATER_EMPTY) == _GROUP
    assert await _stored(db_session) == stored


async def _refused_and_untouched(
    client: AsyncClient, db_session: AsyncSession, category_id: str, body: dict, code: str | None
) -> Any:
    """The request answers 422 and nothing it would have changed has changed."""
    stored = await _stored(db_session)
    parent = await _parent(db_session, category_id)
    before = await _board(client)

    status, answer = await _patch(client, category_id, body)

    assert status == 422, answer
    if code is not None:
        assert answer["detail"]["code"] == code
    assert await _parent(db_session, category_id) == parent
    assert await _stored(db_session) == stored
    assert (await _board(client))["ready_to_assign"] == pytest.approx(
        before["ready_to_assign"], abs=_TOL
    )
    return answer


async def test_a_later_month_the_group_has_no_row_in_is_withheld(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Christmas has 75 assigned in October and House no October row. A row written there by the
    move would be seeded with House's whole plan, and every month after it would lose that plan
    from Ready to assign; so the move is withheld and the category stays where it is."""
    await _ledger(db_session)
    db_session.add(Category(id=_CHRISTMAS, name="Christmas", monthly_budget=0.0))
    await db_session.flush()
    db_session.add(_later(_CHRISTMAS, "2026-10", 75.0))
    await db_session.commit()

    answer = await _refused_and_untouched(
        client, db_session, _CHRISTMAS, {"parent_id": _GROUP}, "categories.move_holds_money"
    )
    assert answer["detail"]["group"] == "House"


@pytest.mark.parametrize("category_id", [_HOLDER, _ASIDE])
async def test_a_budgeted_group_off_the_board_is_withheld(
    client: AsyncClient, db_session: AsyncSession, category_id: str
) -> None:
    """Car has a budget but is hidden from the board, so what it holds is not counted there. Under
    it Holiday or Wedding would be no envelope, and their money would go back to the pool unsaid."""
    await _ledger(db_session)
    car = await db_session.get(Category, _CAR)
    assert car is not None
    car.is_hidden_from_budgets = True
    await db_session.commit()

    await _refused_and_untouched(
        client, db_session, category_id, {"parent_id": _CAR}, "categories.move_holds_money"
    )


async def test_archived_and_moved_at_once_is_refused_while_it_holds_money(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _ledger(db_session)
    await _refused_and_untouched(
        client, db_session, _HOLDER, {"parent_id": _GROUP, "is_archived": True}, None
    )


async def test_a_refused_posting_rolls_the_whole_move_back(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A month that takes no new row refuses the posting: the answer is the board's own 422 code,
    not a 500, and the category is not moved without its money."""
    await _ledger(db_session)

    async def refuse(*_args: object, **_kwargs: object) -> None:
        raise budget_envelopes.ClosedMonthTakesNoNewRow("2026-09 is closed.")

    monkeypatch.setattr(budget_envelopes, "move_between_envelopes", refuse)
    await _refused_and_untouched(
        client, db_session, _HOLDER, {"parent_id": _GROUP}, "budgets.month_closed"
    )


@pytest.mark.parametrize("parent_id", [None, _LOOSE])
async def test_leaving_the_group_keeps_the_group_and_the_pool(
    client: AsyncClient, db_session: AsyncSession, parent_id: str | None
) -> None:
    """THE ROUND TRIP. Holiday holds 50 (120 assigned in August, 70 spent in September) and moves
    under House: House rises by 50. Taken out again, House's walk no longer folds Holiday's 70, so
    House would rise by 70 and Holiday show -70, the pool paying for both. Instead House keeps its
    balance, the 70 goes to Holiday, Holiday starts again at 0 and Ready to assign does not move —
    out to the top or under the unbudgeted Leisure alike."""
    await _ledger(db_session)
    db_session.add(
        Transaction(
            id="txn_2187_holiday", account_id="acc_2187_move", booking_date=date(2026, 9, 8),
            value_date=date(2026, 9, 8), amount=-70.0, currency="EUR", category_id=_HOLDER,
            counterparty_name="Airline", is_internal_transfer=False,
        )
    )
    await db_session.commit()
    before = await _board(client)
    assert _available(before, _HOLDER) == pytest.approx(50.0, abs=_TOL)
    house = _available(before, _GROUP)
    assert house is not None

    status, answer = await _patch(client, _HOLDER, {"parent_id": _GROUP})
    assert status == 200, answer
    inside = await _board(client)
    assert _available(inside, _GROUP) == pytest.approx(house + 50.0, abs=_TOL)

    status, answer = await _patch(client, _HOLDER, {"parent_id": parent_id})

    assert status == 200, answer
    assert await _parent(db_session, _HOLDER) == parent_id
    assert answer["money_moved"] == {
        "direction": "out_of_group",
        "group_id": _GROUP,
        "group_name": "House",
        "running_month": _SEPT,
        "months": [{"month_key": _SEPT, "amount": pytest.approx(70.0, abs=_TOL)}],
        "ready_to_assign": [],
        "ready_to_assign_each_month_after": None,
    }
    after = await _board(client)
    assert _available(after, _GROUP) == pytest.approx(house + 50.0, abs=_TOL)
    assert _available(after, _HOLDER) == pytest.approx(0.0, abs=_TOL)
    assert after["ready_to_assign"] == pytest.approx(before["ready_to_assign"], abs=_TOL)


# EVERY OTHER MOVE KEEPS EVERY ENVELOPE AND THE POOL WHERE THEY WERE (#2187, the second review of
# #2638): out of a group, between two groups, put aside and out, hidden on the way out, and back
# out in a later month. Each test reads Ready to assign before and after, in every month it names.
_OCT = "2026-10"
_NOV = "2026-11"
# Further ahead, where a month without its row counts the standing plan (#2748).
_DEC = "2026-12"
_JAN = "2027-01"
_OCT_TODAY = "2026-10-15 12:00:00"
_PAINT = "cat_2187_paint"


def _spend(key: str, category_id: str, day: date, amount: float, currency: str = "EUR") -> Transaction:
    return Transaction(
        id=f"txn_2187_{key}", account_id="acc_2187_move", booking_date=day, value_date=day,
        amount=amount, currency=currency, category_id=category_id, counterparty_name="Shop",
        is_internal_transfer=False,
    )


def _rta_reported(answer: dict[str, Any]) -> dict[str, Any]:
    """What the answer says the move did to Ready to assign, per month (OA-24)."""
    return {m["month_key"]: m["amount"] for m in answer["money_moved"]["ready_to_assign"]}


def _rta_in(answer: dict[str, Any], month: str) -> float:
    """What the answer says the move did to Ready to assign in ``month``: the list's own figure;
    for a month after the list, the last one's plus the step once for every month past it (a month
    ahead counts the standing plan, #2748); 0 when it is empty."""
    moved = answer["money_moved"]
    listed = moved["ready_to_assign"]
    if not listed:
        assert moved["ready_to_assign_each_month_after"] is None
        return 0.0
    earlier = [m for m in listed if m["month_key"] <= month]
    if not earlier:
        return 0.0
    last = earlier[-1]
    past = _months_between(last["month_key"], month)
    assert past == 0 or last is listed[-1]
    return float(last["amount"]) + past * float(moved["ready_to_assign_each_month_after"] or 0.0)


def _months_between(first: str, then: str) -> int:
    return (int(then[:4]) - int(first[:4])) * 12 + int(then[5:7]) - int(first[5:7])


async def _pool(client: AsyncClient, months: list[str], today: str) -> dict[str, Any]:
    """Ready to assign of each month, as the board prints it on ``today``."""
    return {m: (await _board(client, m, today))["ready_to_assign"] for m in months}


def _same_pool(after: dict[str, Any], before: dict[str, Any]) -> None:
    assert after.keys() == before.keys()
    for month, figure in before.items():
        assert after[month] == pytest.approx(figure, abs=_TOL), month


@pytest.mark.parametrize("hide", [False, True])
async def test_a_put_aside_or_hidden_category_leaving_the_group_keeps_the_pool(
    client: AsyncClient, db_session: AsyncSession, hide: bool
) -> None:
    """Wedding is put aside holding 200 and spends 30 in September; Holiday holds 120 and spends 70
    and is hidden on its way out in the same request. Each moves under House and out again: House
    keeps what it holds after the move in, the category's line reads 0, and the pool never moves.
    Before the repair a put-aside category was never on the board, so nothing was taken back and
    the pool paid for the spend House no longer folds."""
    await _ledger(db_session)
    category_id = _HOLDER if hide else _ASIDE
    db_session.add(_spend(f"aside_{hide}", category_id, date(2026, 9, 9), -70.0 if hide else -30.0))
    await db_session.commit()
    before = await _board(client)

    status, answer = await _patch(client, category_id, {"parent_id": _GROUP})
    assert status == 200, answer
    inside = await _board(client)
    assert inside["ready_to_assign"] == pytest.approx(before["ready_to_assign"], abs=_TOL)

    body: dict[str, Any] = {"parent_id": None} | ({"is_hidden_from_budgets": True} if hide else {})
    status, answer = await _patch(client, category_id, body)

    assert status == 200, answer
    assert await _parent(db_session, category_id) is None
    after = await _board(client)
    assert after["ready_to_assign"] == pytest.approx(before["ready_to_assign"], abs=_TOL)
    assert answer["money_moved"]["direction"] == "out_of_group"
    assert answer["money_moved"]["group_id"] == _GROUP
    assert _available(after, _GROUP) == pytest.approx(_available(inside, _GROUP), abs=_TOL)
    assert _available(after, category_id) is None
    assert _aside(after, category_id) == pytest.approx(0.0, abs=_TOL)


@pytest.mark.parametrize("spent_while_inside", [0.0, 30.0])
async def test_out_again_in_a_later_month_keeps_the_pool(
    client: AsyncClient, db_session: AsyncSession, spent_while_inside: float
) -> None:
    """Holiday (120) moves under House in September and out again in October, with or without
    spend of its own in October while it hung there. October's and November's pool and House's
    balance are what they were before the move out; Holiday starts again at 0."""
    await _ledger(db_session)
    status, answer = await _patch(client, _HOLDER, {"parent_id": _GROUP})
    assert status == 200, answer
    if spent_while_inside:
        db_session.add(_spend("holiday_oct", _HOLDER, date(2026, 10, 5), -spent_while_inside))
        await db_session.commit()
    pool = await _pool(client, [_OCT, _NOV], _OCT_TODAY)
    house = _available(await _board(client, _OCT, _OCT_TODAY), _GROUP)
    assert house is not None

    status, answer = await _patch(client, _HOLDER, {"parent_id": None}, _OCT_TODAY)

    assert status == 200, answer
    _same_pool(await _pool(client, [_OCT, _NOV], _OCT_TODAY), pool)
    assert answer["money_moved"]["direction"] == "out_of_group"
    october = await _board(client, _OCT, _OCT_TODAY)
    assert _available(october, _GROUP) == pytest.approx(house, abs=_TOL)
    assert _available(october, _HOLDER) in (None, pytest.approx(0.0, abs=_TOL))


async def _fuel_history(db: AsyncSession) -> None:
    """Fuel, under House since July (a closed July row of its own), spends 40 in August, September
    and October; House has a closed August row, Car none."""
    db.add_all([_row(_FUEL, "2026-07", 0.0), _row(_GROUP, "2026-08", 500.0)])
    db.add_all(
        [
            _spend("fuel_aug", _FUEL, date(2026, 8, 6), -40.0),
            _spend("fuel_oct", _FUEL, date(2026, 10, 6), -40.0),
        ]
    )
    await db.commit()


@pytest.mark.parametrize("parent_id", [None, _CAR])
async def test_an_old_child_leaving_or_changing_groups_keeps_every_envelope_and_the_pool(
    client: AsyncClient, db_session: AsyncSession, parent_id: str | None
) -> None:
    """Fuel has hung under House since July and spent 40 a month. Out to the top, House would gain
    every month's 40 back and Fuel show its own spend; under Car, House gains and Car loses. In
    either case each group keeps its balance in October and November and the pool does not move."""
    await _ledger(db_session)
    await _fuel_history(db_session)
    pool = await _pool(client, [_OCT, _NOV], _OCT_TODAY)
    october = await _board(client, _OCT, _OCT_TODAY)
    november = await _board(client, _NOV, _OCT_TODAY)

    status, answer = await _patch(client, _FUEL, {"parent_id": parent_id}, _OCT_TODAY)

    assert status == 200, answer
    assert await _parent(db_session, _FUEL) == parent_id
    _same_pool(await _pool(client, [_OCT, _NOV], _OCT_TODAY), pool)
    assert answer["money_moved"]["direction"] == "out_of_group"
    assert answer["money_moved"]["group_name"] == "House"
    for month, shown in ((_OCT, october), (_NOV, november)):
        now = await _board(client, month, _OCT_TODAY)
        for group in (_GROUP, _CAR):
            assert _available(now, group) == pytest.approx(_available(shown, group), abs=_TOL)
        if parent_id is None:
            assert _available(now, _FUEL) in (None, pytest.approx(0.0, abs=_TOL))


async def test_the_two_adjustments_of_a_move_name_each_other(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Fuel leaves House in October. The walk counts no booking after today, so only the running
    month changes, in two envelopes: House and Fuel. Their two adjustments share one source id, so
    the envelope detail names the other envelope as the counterpart instead of Ready to assign."""
    await _ledger(db_session)
    await _fuel_history(db_session)

    status, answer = await _patch(client, _FUEL, {"parent_id": None}, _OCT_TODAY)
    assert status == 200, answer

    rows = (
        await db_session.execute(
            select(BudgetEnvelopePosting.source_id, BudgetEnvelope.month_key)
            .join(BudgetEnvelope, BudgetEnvelope.id == BudgetEnvelopePosting.envelope_id)
            .where(BudgetEnvelopePosting.source_id.like("mv_%"))
        )
    ).all()
    assert [month for _, month in rows] == [_OCT, _OCT]
    assert rows[0].source_id == rows[1].source_id


@pytest.mark.parametrize(
    ("refusal", "code"),
    [("ignored", "categories.move_changes_balances"), ("closed", "budgets.month_closed")],
)
async def test_a_move_whose_balances_cannot_be_kept_is_refused_and_rolled_back(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    refusal: str,
    code: str,
) -> None:
    """Fuel leaving House needs adjustments to keep the balances. When one does not land (the
    month still differs when measured again) or the month takes no new row, the answer is 422 with
    the code that says which, and nothing is moved or written: the pool, the stored rows and Fuel's
    parent are what they were."""
    await _ledger(db_session)
    await _fuel_history(db_session)
    pool = await _pool(client, [_OCT, _NOV], _OCT_TODAY)
    stored = await _stored(db_session)

    async def refuse(*_args: object, **_kwargs: object) -> None:
        if refusal == "closed":
            raise budget_envelopes.ClosedMonthTakesNoNewRow("2026-10 is closed.")

    monkeypatch.setattr(budget_envelopes, "apply_manual_change", refuse)
    status, answer = await _patch(client, _FUEL, {"parent_id": None}, _OCT_TODAY)

    assert status == 422, answer
    assert answer["detail"]["code"] == code
    assert await _parent(db_session, _FUEL) == _GROUP
    assert await _stored(db_session) == stored
    _same_pool(await _pool(client, [_OCT, _NOV], _OCT_TODAY), pool)


async def _unrated_paint(db: AsyncSession) -> None:
    """Paint, under House, spent 5000 yen with no rate to the base, so House's walk has no figure."""
    await _ledger(db)
    db.add(Category(id=_PAINT, name="Paint", monthly_budget=0.0, parent_id=_GROUP))
    await db.flush()
    db.add(_spend("paint_jpy", _PAINT, date(2026, 9, 7), -5000.0, "JPY"))
    await db.commit()


async def test_a_category_holding_nothing_moves_beside_an_unrated_currency(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Tools has a row but no booking and no split, so joining House shifts no spend into a walk
    that cannot be measured, and the move goes through."""
    await _unrated_paint(db_session)
    stored = await _stored(db_session)

    status, answer = await _patch(client, _EMPTY, {"parent_id": _GROUP})

    assert status == 200, answer
    assert await _parent(db_session, _EMPTY) == _GROUP
    assert await _stored(db_session) == stored


@pytest.mark.parametrize("named_by", ["booking", "split"])
async def test_a_category_with_spend_does_not_join_an_unmeasurable_group(
    client: AsyncClient, db_session: AsyncSession, named_by: str
) -> None:
    """Tools spent 20, on its own booking or as one line of a split; joining House would move that
    20 into a walk with no figure, where it would surface silently once a rate exists. Refused by
    the check that moves what a joining category holds: House's balance cannot be counted."""
    await _unrated_paint(db_session)
    if named_by == "booking":
        db_session.add(_spend("tools_own", _EMPTY, date(2026, 9, 8), -20.0))
    else:
        split = _spend("tools_split", _SHORT, date(2026, 9, 8), -50.0)
        split.splits = [
            {"category_id": _SHORT, "amount": -30.0},
            {"category_id": _EMPTY, "amount": -20.0},
        ]
        db_session.add(split)
    await db_session.commit()
    stored = await _stored(db_session)

    status, answer = await _patch(client, _EMPTY, {"parent_id": _GROUP})

    assert status == 422, answer
    assert answer["detail"]["code"] == "categories.move_holds_money"
    assert await _parent(db_session, _EMPTY) is None
    assert await _stored(db_session) == stored


async def test_a_category_with_spend_does_not_leave_an_unmeasurable_group(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Fuel spent 40 under House; leaving takes that 40 out of a walk with no figure. Refused."""
    await _unrated_paint(db_session)
    stored = await _stored(db_session)

    status, answer = await _patch(client, _FUEL, {"parent_id": None})

    assert status == 422, answer
    assert answer["detail"]["code"] == "categories.move_changes_balances"
    assert await _parent(db_session, _FUEL) == _GROUP
    assert await _stored(db_session) == stored


@pytest.mark.parametrize(
    ("named_by", "category_id"),
    [
        ("booking", "cat_2187_drill"),
        ("split", "cat_2187_drill"),
        # Stored escaped in the splits JSON (`\u00e9`): matched by the decoded id, not its text.
        ("split", "cat_2187_t\u00e9gel"),
    ],
)
async def test_a_category_with_no_rows_and_spend_does_not_join_an_unmeasurable_group(
    client: AsyncClient, db_session: AsyncSession, named_by: str, category_id: str
) -> None:
    """Drill has no envelope row, so it brings no money and the move reaches the walks: it spent 20,
    on its own booking or only as a split line, and joining House would move that 20 into a walk
    with no figure. Refused by the check that keeps every envelope: House is the group it joins."""
    await _unrated_paint(db_session)
    db_session.add(Category(id=category_id, name="Drill", monthly_budget=0.0))
    await db_session.flush()
    if named_by == "booking":
        db_session.add(_spend("drill_own", category_id, date(2026, 9, 8), -20.0))
    else:
        split = _spend("drill_split", _SHORT, date(2026, 9, 8), -50.0)
        split.splits = [
            {"category_id": _SHORT, "amount": -30.0},
            {"category_id": category_id, "amount": -20.0},
        ]
        db_session.add(split)
    await db_session.commit()
    stored = await _stored(db_session)

    status, answer = await _patch(client, category_id, {"parent_id": _GROUP})

    assert status == 422, answer
    assert answer["detail"]["code"] == "categories.move_changes_balances"
    assert await _parent(db_session, category_id) is None
    assert await _stored(db_session) == stored


_MID = "cat_2187_upkeep"
_LEAF = "cat_2187_gutters"


@pytest.mark.parametrize("moved", [_LEAF, _MID])
async def test_a_category_two_levels_down_does_not_leave_an_unmeasurable_group(
    client: AsyncClient, db_session: AsyncSession, moved: str
) -> None:
    """Upkeep hangs under House and Gutters under Upkeep, a tree an older install can hold; Gutters
    spent 20, which House's walk counts. Moving Gutters out takes that 20 from House, two levels
    up; moving Upkeep out takes it too, though only the category under Upkeep was ever booked.
    House cannot be counted, so both are refused."""
    await _unrated_paint(db_session)
    db_session.add(Category(id=_MID, name="Upkeep", monthly_budget=0.0, parent_id=_GROUP))
    await db_session.flush()
    db_session.add(Category(id=_LEAF, name="Gutters", monthly_budget=0.0, parent_id=_MID))
    await db_session.flush()
    db_session.add(_spend("gutters", _LEAF, date(2026, 9, 8), -20.0))
    await db_session.commit()
    parent = await _parent(db_session, moved)
    stored = await _stored(db_session)

    status, answer = await _patch(client, moved, {"parent_id": None})

    assert status == 422, answer
    assert answer["detail"]["code"] == "categories.move_changes_balances"
    assert await _parent(db_session, moved) == parent
    assert await _stored(db_session) == stored


async def test_an_unrated_category_walked_on_its_own_on_both_sides_moves(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Tools has a row of its own and spent 5000 yen with no rate, so its own walk has no figure.
    Under Leisure, which has no budget, the board still walks Tools on its own after the move, so
    the yen stay in the same walk and nothing shifts: the move goes through and writes nothing."""
    await _ledger(db_session)
    db_session.add(_spend("tools_jpy", _EMPTY, date(2026, 9, 8), -5000.0, "JPY"))
    await db_session.commit()
    stored = await _stored(db_session)

    status, answer = await _patch(client, _EMPTY, {"parent_id": _LOOSE})

    assert status == 200, answer
    assert await _parent(db_session, _EMPTY) == _LOOSE
    assert await _stored(db_session) == stored


async def test_an_envelope_walked_before_and_folded_after_does_not_join_an_unmeasurable_group(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Tools carries a target and was assigned 20 in September and spent it, so it holds nothing
    and brings no money, but the board walks it on its own in every month. Joining House folds that
    20 into a walk with no figure: refused, nothing changed."""
    await _unrated_paint(db_session)
    await db_session.execute(update(Category).where(Category.id == _EMPTY).values(target_type="balance"))
    db_session.add(_row(_EMPTY, _SEPT, 20.0))
    db_session.add(_spend("tools_spent", _EMPTY, date(2026, 9, 8), -20.0))
    await db_session.commit()
    stored = await _stored(db_session)

    status, answer = await _patch(client, _EMPTY, {"parent_id": _GROUP})

    assert status == 422, answer
    assert answer["detail"]["code"] == "categories.move_changes_balances"
    assert await _parent(db_session, _EMPTY) is None
    assert await _stored(db_session) == stored


async def test_an_unrated_category_folded_before_and_walked_after_does_not_move(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Fuel, folded into House, has a row of its own from July and spent 5000 yen with no rate.
    Out to the top the board walks Fuel on its own, so the yen leave House's walk for Fuel's, and
    neither can be counted: refused, nothing changed."""
    await _ledger(db_session)
    await _fuel_history(db_session)
    db_session.add(_spend("fuel_jpy", _FUEL, date(2026, 10, 8), -5000.0, "JPY"))
    await db_session.commit()
    stored = await _stored(db_session)

    status, answer = await _patch(client, _FUEL, {"parent_id": None}, _OCT_TODAY)

    assert status == 422, answer
    assert answer["detail"]["code"] == "categories.move_changes_balances"
    assert await _parent(db_session, _FUEL) == _GROUP
    assert await _stored(db_session) == stored


async def test_a_holding_category_moved_into_an_overspent_group_covers_its_deficit(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """House is 100 overspent (its 500 against 600 spent); Holiday holds 120 and moves in. House
    ends at 20, its balance plus Holiday's. An overspent envelope counts as 0 in the pool, so the
    100 the deficit stood for comes back to Ready to assign (OA-24), and the answer says so."""
    await _ledger(db_session)
    db_session.add(_spend("house_over", _GROUP, date(2026, 9, 3), -560.0))
    await db_session.commit()
    before = await _board(client)
    assert _available(before, _GROUP) == pytest.approx(-100.0, abs=_TOL)

    status, answer = await _patch(client, _HOLDER, {"parent_id": _GROUP})

    assert status == 200, answer
    after = await _board(client)
    assert _available(after, _GROUP) == pytest.approx(20.0, abs=_TOL)
    # OA-24 (the owner, 31 October 2026): the pool rises by the deficit the move covers, and the
    # answer says by how much, measured on the board.
    assert after["ready_to_assign"] == pytest.approx(before["ready_to_assign"] + 100.0, abs=_TOL)
    assert _rta_reported(answer) == {
        _SEPT: pytest.approx(100.0, abs=_TOL), _OCT: pytest.approx(100.0, abs=_TOL)
    }


@pytest.mark.parametrize(
    ("category_id", "house_spend", "house", "change"),
    [
        (_HOLDER, -560.0, -100.0, 100.0),  # Holiday's 120 covers House's 100 short: 100 comes back
        (_HOLDER, -660.0, -200.0, 120.0),  # 120 covers part of 200 short: all 120 comes back
        (_SHORT, -560.0, -100.0, 0.0),  # short into short: nobody held anything above zero
        (_SHORT, 0.0, 460.0, 30.0),  # Repairs' 30 short comes out of House: the pool stops carrying it
        (_HOLDER, 0.0, 460.0, 0.0),  # money into money: only the envelopes change
    ],
)
async def test_the_answer_says_what_ready_to_assign_did_in_every_month(
    client: AsyncClient,
    db_session: AsyncSession,
    category_id: str,
    house_spend: float,
    house: float,
    change: float,
) -> None:
    """OA-24 (the owner, 31 October 2026): a move into a group may change Ready to assign, since an
    envelope below zero counts 0 in it, and the answer says by how much. What it says is what the
    board prints after less what it printed before, in the running month and in every later one;
    a month the move left alone is not named. The accounts stay where they were, so no money is
    made or lost: the pool rises exactly by the shortfall the move covers."""
    await _ledger(db_session)
    if house_spend:
        db_session.add(_spend("house_over", _GROUP, date(2026, 9, 3), house_spend))
        await db_session.commit()
    months = [_SEPT, _OCT, _NOV, _DEC, _JAN]
    before = await _pool(client, months, _TODAY)
    assert _available(await _board(client), _GROUP) == pytest.approx(house, abs=_TOL)

    status, answer = await _patch(client, category_id, {"parent_id": _GROUP})

    assert status == 200, answer
    after = await _pool(client, months, _TODAY)
    assert after[_SEPT] == pytest.approx(before[_SEPT] + change, abs=_TOL)
    for month in months:
        assert _rta_in(answer, month) == pytest.approx(after[month] - before[month], abs=_TOL), month
    assert (_rta_reported(answer) == {}) == (change == 0.0)
