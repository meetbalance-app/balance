"""The budgets, read in exact money and in the installation's base, end to end (#1849, #1850).

The board, its rows, the close, the move, the auto-assign menu, the trend, the movements and the
hidden balances hand on `Money` in the base, exact on its grid, and the answers send it with the
one serializer (`MoneyNumber`) and name the base (`base_currency`). A figure withheld for a
currency without a rate is None, and null on the wire, never a zero. An amount the reader types is
read as its digits (`AmountNumber`) and put on the base's grid once, a half away from zero.

PARITY. `_BOARD` holds the board the float code answered for the seed below, with EUR and with USD
as the base, measured on the wave-0 tip before the conversion: every figure is equal to the cent,
but for Ready to assign, which since #1955 leaves out the 50.05 the put-aside envelope kept.
"""
from __future__ import annotations

import math
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
import time_machine
from httpx import AsyncClient
from pydantic import BaseModel
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints.budgets import get_envelopes
from app.core.money import Money, from_minor, to_minor
from app.models.account import Account
from app.models.app_setting import AppSetting
from app.models.budget_envelope import BudgetEnvelope
from app.models.budget_envelope_posting import BudgetEnvelopePosting
from app.models.category import Category
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from app.schemas.budget_envelope import (
    EnvelopeAdjustRequest,
    EnvelopeAllocateRequest,
    EnvelopeMoveRequest,
)
from app.services import budget_envelopes, budget_planned, envelope_trend, exact_figures
from app.services.recurring_expenses import invalidate_recurring_cache
from tests.conftest import USD_QUOTE, USD_RATE, BaseCurrency

_NOW = "2026-08-20 12:00:00"
_MONTH = "2026-08"

#: (id, day, amount, currency, category): a ledger from April, so the three months before August
#: are seen whole; spend in two currencies on a budgeted parent and its child, a refund, a monthly
#: bill on the 25th still to come in August, and a hobby no envelope stands for.
_BOOKINGS: tuple[tuple[str, date, float, str, str | None], ...] = (
    ("start", date(2026, 4, 1), 10.0, "EUR", None),
    ("pay5", date(2026, 5, 1), 2500.01, "EUR", "cat_salary"),
    ("pay6", date(2026, 6, 1), 2500.01, "EUR", "cat_salary"),
    ("pay7", date(2026, 7, 1), 2500.01, "EUR", "cat_salary"),
    ("pay7usd", date(2026, 7, 1), 100.03, "USD", "cat_salary"),
    ("food5", date(2026, 5, 3), -250.1, "EUR", "cat_xr_food"),
    ("food6", date(2026, 6, 3), -260.2, "EUR", "cat_xr_food"),
    ("food7", date(2026, 7, 3), -200.0, "EUR", "cat_xr_food"),
    ("food7usd", date(2026, 7, 4), -45.67, "USD", "cat_xr_out"),
    ("food8a", date(2026, 8, 2), -12.34, "EUR", "cat_xr_food"),
    ("food8b", date(2026, 8, 3), -0.1, "EUR", "cat_xr_food"),
    ("food8c", date(2026, 8, 4), -0.2, "EUR", "cat_xr_food"),
    ("out8", date(2026, 8, 5), -45.67, "USD", "cat_xr_out"),
    ("refund8", date(2026, 8, 6), 5.05, "EUR", "cat_xr_food"),
    ("home8", date(2026, 8, 7), -999.99, "EUR", "cat_xr_home"),
    ("home8usd", date(2026, 8, 8), -100.01, "USD", "cat_xr_home"),
    ("ins4", date(2026, 4, 25), -64.0, "EUR", "cat_xr_ins"),
    ("ins5", date(2026, 5, 25), -64.0, "EUR", "cat_xr_ins"),
    ("ins6", date(2026, 6, 25), -64.0, "EUR", "cat_xr_ins"),
    ("ins7", date(2026, 7, 25), -64.0, "EUR", "cat_xr_ins"),
    ("hobby8", date(2026, 8, 9), -33.33, "EUR", "cat_xr_hobby"),
)


async def _seed(db: AsyncSession, *, bookings: tuple[Any, ...] = _BOOKINGS) -> None:
    db.add(ExchangeRate(currency="USD", rate=USD_RATE, quote=str(USD_QUOTE), source="ecb"))
    db.add_all(
        [
            Category(
                id="cat_xr_food", name="Food", color="#71717a", monthly_budget=300.1,
                target_type="weekly", target_amount=12.5,
            ),
            Category(id="cat_xr_out", name="Eating out", color="#71717a", parent_id="cat_xr_food"),
            Category(
                id="cat_xr_home", name="Home", color="#71717a", monthly_budget=1200.2,
                target_type="byDate", target_amount=1000.0, target_date=date(2026, 12, 15),
            ),
            Category(id="cat_xr_ins", name="Insurance", color="#71717a", monthly_budget=60.0),
            Category(id="cat_xr_hobby", name="Hobby", color="#71717a", monthly_budget=0.0),
            Category(
                id="cat_xr_kept", name="Kept", color="#71717a", monthly_budget=0.0,
                is_hidden_from_budgets=True,
            ),
            Account(
                id="acc_xr", iban="NL00XRAC0000000001", name="Exact read", balance=4321.09,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True,
            ),
        ]
    )
    await db.flush()
    db.add(
        BudgetEnvelope(
            id="env_xr_kept", month_key="2026-07", category_id="cat_xr_kept",
            opening_balance=0.0, budgeted_amount=50.05, spent_amount=0.0, rollover_in=0.0,
            rollover_out=0.0, closing_balance=50.05, status="open",
        )
    )
    db.add_all(
        Transaction(
            id=f"xr_{name}", account_id="acc_xr", booking_date=day, value_date=day, amount=amount,
            currency=currency, category_id=category, counterparty_name=f"Counterparty {name[:3]}",
            is_internal_transfer=False,
        )
        for name, day, amount, currency, category in bookings
    )
    await db.commit()
    invalidate_recurring_cache()


#: The money fields of a board row and of the board.
_ITEM_MONEY = (
    "opening_balance", "budgeted_amount", "spent_amount", "available_amount", "refunded_amount",
    "own_spent_gross", "target_amount", "target_needed", "suggested_allocation", "planned_amount",
    "expected_end_of_month",
)
_BOARD_MONEY = (
    "total_budgeted", "total_spent", "total_available", "ready_to_assign", "accounts_total",
    "total_to_target", "outside_spent", "total_overspent", "month_cost", "expected_income",
)


def _minor(value: object) -> int | None:
    """A JSON number in whole cents (both bases have two decimals)."""
    if value is None:
        return None
    return int((Decimal(repr(value)) * 100).to_integral_value())


#: The board the float code answered for `_seed` on the wave-0 tip, in whole cents, per base:
#: (board totals, {category: row figures}).
_BOARD: dict[str, tuple[dict[str, int | None], dict[str, dict[str, int | None]]]] = {
    "EUR": (
        {
            "accounts_total": 432109,
            "expected_income": 252668,
            "month_cost": 30438,
            "outside_spent": 3333,
            "ready_to_assign": 113487,
            "total_available": 313617,
            "total_budgeted": 426030,
            "total_overspent": 0,
            "total_spent": 112413,
            "total_to_target": 21995,
        },
        {
            "cat_xr_food": {
                "available_amount": 25597,
                "budgeted_amount": 30010,
                "expected_end_of_month": None,
                "opening_balance": 0,
                "own_spent_gross": 1264,
                "planned_amount": 0,
                "refunded_amount": 505,
                "spent_amount": 4413,
                "suggested_allocation": 1250,
                "target_amount": 1250,
                "target_needed": 0,
            },
            "cat_xr_home": {
                "available_amount": 12020,
                "budgeted_amount": 120020,
                "expected_end_of_month": None,
                "opening_balance": 0,
                "own_spent_gross": 108000,
                "planned_amount": 0,
                "refunded_amount": 0,
                "spent_amount": 108000,
                "suggested_allocation": 100000,
                "target_amount": 100000,
                "target_needed": 21995,
            },
            "cat_xr_ins": {
                "available_amount": 6000,
                "budgeted_amount": 6000,
                "expected_end_of_month": -400,
                "opening_balance": 0,
                "own_spent_gross": 0,
                "planned_amount": 6400,
                "refunded_amount": 0,
                "spent_amount": 0,
                "suggested_allocation": 6400,
                "target_amount": None,
                "target_needed": 0,
            },
        },
    ),
    "USD": (
        {
            "accounts_total": 540136,
            "expected_income": 315836,
            "month_cost": 30438,
            "outside_spent": 4166,
            "ready_to_assign": 234637,
            "total_available": 285514,
            "total_budgeted": 426030,
            "total_overspent": 14980,
            "total_spent": 140516,
            "total_to_target": 28745,
        },
        {
            "cat_xr_food": {
                "available_amount": 24494,
                "budgeted_amount": 30010,
                "expected_end_of_month": None,
                "opening_balance": 0,
                "own_spent_gross": 1580,
                "planned_amount": 0,
                "refunded_amount": 631,
                "spent_amount": 5516,
                "suggested_allocation": 1250,
                "target_amount": 1250,
                "target_needed": 0,
            },
            "cat_xr_home": {
                "available_amount": -14980,
                "budgeted_amount": 120020,
                "expected_end_of_month": None,
                "opening_balance": 0,
                "own_spent_gross": 135000,
                "planned_amount": 0,
                "refunded_amount": 0,
                "spent_amount": 135000,
                "suggested_allocation": 100000,
                "target_amount": 100000,
                "target_needed": 28745,
            },
            "cat_xr_ins": {
                "available_amount": 6000,
                "budgeted_amount": 6000,
                "expected_end_of_month": -2000,
                "opening_balance": 0,
                "own_spent_gross": 0,
                "planned_amount": 8000,
                "refunded_amount": 0,
                "spent_amount": 0,
                "suggested_allocation": 8000,
                "target_amount": None,
                "target_needed": 0,
            },
        },
    ),
}


def _cents(board: dict[str, Any]) -> tuple[dict[str, int | None], dict[str, dict[str, int | None]]]:
    totals = {field: _minor(board[field]) for field in _BOARD_MONEY}
    rows = {
        item["category_id"]: {field: _minor(item[field]) for field in _ITEM_MONEY}
        for item in board["items"]
        if item["category_id"].startswith("cat_xr_")
    }
    return totals, rows


def _all_money(model: BaseModel, fields: tuple[str, ...], base: str) -> None:
    for field in fields:
        value = getattr(model, field)
        assert value is None or isinstance(value, Money), (field, type(value).__name__)
        assert value is None or value.currency == base, field


@time_machine.travel(_NOW, tick=False)
async def test_the_board_is_money_in_the_base_and_equal_to_the_float_board(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _seed(db_session)

    board = await get_envelopes(month_key=_MONTH, db=db_session)
    await db_session.commit()

    assert board.base_currency == base_currency
    _all_money(board, _BOARD_MONEY, base_currency)
    for item in board.items:
        _all_money(item, _ITEM_MONEY, base_currency)
        assert item.base_currency == base_currency
        for line in item.branch_lines:
            assert isinstance(line.spent_gross, Money)
        for charge in item.planned_charges:
            assert isinstance(charge.amount, Money)
    # The totals are the exact sums of the lines, and the identity of the screen holds exactly.
    for total, field in (
        ("total_budgeted", "budgeted_amount"),
        ("total_spent", "spent_amount"),
        ("total_available", "available_amount"),
        ("total_to_target", "target_needed"),
    ):
        lines = [getattr(item, field) for item in board.items]
        assert getattr(board, total) == exact_figures.add(lines, base_currency), total
    assert board.ready_to_assign is not None and board.accounts_total is not None
    assert board.total_available is not None
    # Her R18 over every envelope, the put-aside one included (#1955).
    kept = exact_figures.add((row.balance for row in board.hidden), base_currency)
    assert kept == Money(Decimal("50.05"), base_currency)
    assert (
        board.ready_to_assign + board.total_available + board.total_overspent + kept
        == board.accounts_total
    )
    # The trace of the pool names the base, its steps too (the `_LEFT` entry of #1849).
    trace = board.ready_to_assign_trace
    assert trace is not None and trace.currency == base_currency
    assert {step.currency for step in trace.steps} == {base_currency}

    response = await client.get("/api/v1/budgets/envelopes", params={"month_key": _MONTH})
    assert response.status_code == 200, response.text
    assert _cents(response.json()) == _BOARD[base_currency]


@time_machine.travel(_NOW, tick=False)
async def test_a_currency_without_a_rate_is_withheld_and_never_reads_zero(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _seed(db_session, bookings=(*_BOOKINGS, ("gbp8", date(2026, 8, 10), -9.99, "GBP", "cat_xr_food")))

    board = await get_envelopes(month_key=_MONTH, db=db_session)
    await db_session.commit()

    food = next(item for item in board.items if item.category_id == "cat_xr_food")
    assert food.spent_amount is None and food.available_amount is None
    assert board.total_spent is None and board.total_available is None
    assert board.ready_to_assign is None
    home = next(item for item in board.items if item.category_id == "cat_xr_home")
    assert isinstance(home.spent_amount, Money), "a branch without the currency keeps its figure"

    response = await client.get("/api/v1/budgets/envelopes", params={"month_key": _MONTH})
    assert response.status_code == 200, response.text
    row = next(item for item in response.json()["items"] if item["category_id"] == "cat_xr_food")
    assert row["spent_amount"] is None and row["available_amount"] is None


@pytest.mark.parametrize(
    ("typed", "base", "minor"),
    [
        (2.675, "EUR", 268),  # the digits as typed, a half away from zero, once
        ("12.34", "EUR", 1234),
        (1234.5, "JPY", 1235),  # a base without decimals
        (1.0005, "KWD", 1001),  # and one with three
        (0.125, "USD", 13),
    ],
)
async def test_an_amount_typed_in_is_read_as_its_digits_and_put_on_the_grid_once(
    client: AsyncClient, db_session: AsyncSession, typed: object, base: str, minor: int
) -> None:
    for model in (EnvelopeAllocateRequest, EnvelopeAdjustRequest):
        request = model.model_validate({"month_key": _MONTH, "category_id": "cat_x", "amount": typed})
        assert request.amount == Decimal(str(typed)), model.__name__
    move = EnvelopeMoveRequest.model_validate(
        {"month_key": _MONTH, "from_category_id": "a", "to_category_id": "b", "amount": typed}
    )
    assert move.amount == Decimal(str(typed))

    db_session.add(AppSetting(key="BASE_CURRENCY", value=base))
    # On the board without a plan to seed (#2187): a target, and the month's row, still empty.
    db_session.add(
        Category(
            id="cat_xr_typed", name="Typed", color="#71717a", monthly_budget=0.0,
            target_type="monthly", target_amount=10.0,
        )
    )
    db_session.add(
        BudgetEnvelope(
            id="env_xr_typed", month_key=_MONTH, category_id="cat_xr_typed", opening_balance=0.0,
            budgeted_amount=0.0, spent_amount=0.0, rollover_in=0.0, rollover_out=0.0,
            closing_balance=0.0, status="open",
        )
    )
    await db_session.commit()
    response = await client.post(
        "/api/v1/budgets/envelopes/allocate",
        json={"month_key": _MONTH, "category_id": "cat_xr_typed", "amount": typed},
    )
    assert response.status_code == 200, response.text
    assert response.json()["base_currency"] == base
    stored = (
        await db_session.execute(
            select(BudgetEnvelopePosting.amount_minor).where(
                BudgetEnvelopePosting.source_type == "manual"
            )
        )
    ).scalars().all()
    assert stored == [minor]


@time_machine.travel(_NOW, tick=False)
async def test_what_a_write_answers_is_money_and_the_auto_assign_parts_add_up(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _seed(db_session)
    ten = Money(Decimal("10.01"), base_currency)

    out_row, in_row = await budget_envelopes.move_between_envelopes(
        db_session, month_key=_MONTH, from_category_id="cat_xr_home",
        to_category_id="cat_xr_food", amount=ten,
    )
    moves = await budget_envelopes.envelope_movements(
        db_session, month_key=_MONTH, category_id="cat_xr_food"
    )
    assert [move.amount for move in moves] == [ten]

    current = {
        row.category.id: budget_envelopes.assigned_in_base(row.envelope, base_currency)
        for row in await budget_envelopes.get_month_envelopes(db_session, _MONTH)
    }
    plans = await budget_envelopes.plan_every_auto_assign(db_session, month_key=_MONTH)
    assert plans
    _rows, walk = await budget_envelopes.month_rows_and_walk(db_session, _MONTH)
    zero = from_minor(0, base_currency)

    def above_zero(figure: Money) -> Money:
        return figure if figure.amount > 0 else zero

    for plan in plans:
        assert isinstance(plan.applies, Money) and isinstance(plan.wanted, Money)
        # What a move takes out of Ready to assign is what it raises the envelope's balance above
        # zero (#2826, APP-4): the pool holds no envelope's red.
        moved = sum(
            (
                above_zero(held + amount - current[cid]) - above_zero(held)
                for cid, amount in plan.amounts.items()
                if (held := walk[cid].available) is not None
            ),
            zero,
        )
        assert moved == plan.applies, plan.strategy

    # July holds two rows: Food's, written by an assignment, and the put-aside one's. Only Food has
    # a row in August to receive a carry, so only Food's rolls (#2187), and a reopen takes back all
    # that the close reported.
    await budget_envelopes.apply_manual_change(
        db_session, month_key="2026-07", category_id="cat_xr_food", amount=ten,
        posting_type="allocate", notes=None,
    )
    closed = await budget_envelopes.close_month(db_session, month_key="2026-07", carry_deficit=True)
    assert isinstance(closed.rolled_over_total, Money)
    rolled = {cid: amount for cid, _, amount in closed.rolled_entries}
    assert set(rolled) == {"cat_xr_food"}
    assert closed.rolled_over_total == rolled["cat_xr_food"]
    reopened = await budget_envelopes.reopen_month(db_session, month_key="2026-07")
    assert reopened.rollback_total == closed.rolled_over_total


@time_machine.travel(_NOW, tick=False)
async def test_the_trend_the_hidden_balance_and_what_is_coming_are_money(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _seed(db_session)

    trend = await envelope_trend.spent_by_month(
        db_session, category_id="cat_xr_food", month_key=_MONTH
    )
    assert trend and all(isinstance(spent, Money) for _, spent in trend)
    hidden = await budget_envelopes.hidden_envelopes(db_session, _MONTH)
    assert [(h.category_id, h.balance) for h in hidden] == [
        ("cat_xr_kept", Money(Decimal("50.05"), base_currency))
    ]
    planned = await budget_planned.planned_for_month(
        db_session, month_key=_MONTH, category_ids=["cat_xr_ins"]
    )
    assert planned["cat_xr_ins"].total_in_base == Money(
        Decimal(repr(base_currency.of(64.0))), base_currency
    )
    # The float views are gone: the readers take the exact figures.
    assert not hasattr(planned["cat_xr_ins"], "total")
    assert not hasattr(budget_planned, "expected_end_of_month")
    assert not hasattr(budget_envelopes, "target_needed")


@time_machine.travel(_NOW, tick=False)
async def test_every_answer_with_a_base_amount_names_the_base(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _seed(db_session)
    month = {"month_key": _MONTH}

    answers: dict[str, Any] = {
        "move": (
            await client.post(
                "/api/v1/budgets/envelopes/move",
                json={**month, "from_category_id": "cat_xr_home", "to_category_id": "cat_xr_food", "amount": 1},
            )
        ).json(),
        "auto-assign": (await client.get("/api/v1/budgets/envelopes/auto-assign", params=month)).json(),
        "close": (
            await client.post("/api/v1/budgets/envelopes/close-month", json={"month_key": "2026-07"})
        ).json(),
        "reopen": (
            await client.post("/api/v1/budgets/envelopes/reopen-month", json={"month_key": "2026-07"})
        ).json(),
    }
    for name, body in answers.items():
        assert body.get("base_currency") == base_currency, (name, body)
    for path in ("trend", "movements"):
        rows = (
            await client.get(
                f"/api/v1/budgets/envelopes/{path}", params={**month, "category_id": "cat_xr_food"}
            )
        ).json()
        assert rows and {row["base_currency"] for row in rows} == {base_currency}, path
    assert to_minor(Money(Decimal(str(answers["move"]["moved"])), base_currency)) == 100


def _row(board: dict[str, Any], category_id: str) -> dict[str, Any]:
    return next(item for item in board["items"] if item["category_id"] == category_id)


@time_machine.travel(_NOW, tick=False)
async def test_a_plan_off_the_grid_is_read_by_the_walks_one_rule_on_the_board_and_in_the_resync(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """The category route stores a plan as typed. The walk reads 10.0049999996 by the one rule as
    10.00 and the trigger writes its twin as 10.01, so a board that read the twin missed its own
    steps by a cent (500), and a resync that compared on the one rule left the seeded envelope."""
    await _seed(db_session)
    created = await client.post(
        "/api/v1/categories", json={"name": "Off the grid", "monthly_budget": 10.0049999996}
    )
    assert created.status_code == 201, created.text
    category_id = created.json()["id"]

    board = await client.get("/api/v1/budgets/envelopes", params={"month_key": _MONTH})
    assert board.status_code == 200, board.text
    assert _minor(_row(board.json(), category_id)["budgeted_amount"]) == 1000

    await budget_envelopes.record_month_plan(db_session, _MONTH)
    await db_session.commit()
    seeded = select(BudgetEnvelope.budgeted_amount_minor).where(
        BudgetEnvelope.category_id == category_id, BudgetEnvelope.month_key == _MONTH
    )
    assert (await db_session.execute(seeded)).scalar_one() == 1000

    patched = await client.patch(f"/api/v1/categories/{category_id}", json={"monthly_budget": 20})
    assert patched.status_code == 200, patched.text
    assert (await db_session.execute(seeded)).scalar_one() == 2000
    board = await client.get("/api/v1/budgets/envelopes", params={"month_key": _MONTH})
    assert board.status_code == 200, board.text
    assert _minor(_row(board.json(), category_id)["budgeted_amount"]) == 2000


@time_machine.travel(_NOW, tick=False)
async def test_an_infinite_figure_stored_before_1624_is_listed_withheld_and_a_close_refuses_it(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """Rows written before #1624 refused an infinite amount can hold one, with no twin (the trigger
    writes none for a float no integer holds). The movements list it with a null amount, and a
    close that has to add it up refuses with a 422, as the float code did; neither answers a 500."""
    await _seed(db_session)
    db_session.add(
        BudgetEnvelopePosting(
            id="envp_xr_inf", envelope_id="env_xr_kept", posting_type="allocate",
            amount=math.inf, source_type="manual",
        )
    )
    await db_session.commit()
    twin = select(BudgetEnvelopePosting.amount_minor).where(BudgetEnvelopePosting.id == "envp_xr_inf")
    assert (await db_session.execute(twin)).scalar_one() is None

    moves = await client.get(
        "/api/v1/budgets/envelopes/movements",
        params={"month_key": "2026-07", "category_id": "cat_xr_kept"},
    )
    assert moves.status_code == 200, moves.text
    assert [row["amount"] for row in moves.json()] == [None]

    await db_session.execute(
        update(BudgetEnvelope).where(BudgetEnvelope.id == "env_xr_kept").values(budgeted_amount=math.inf)
    )
    await db_session.commit()
    for answer in (
        await client.get("/api/v1/budgets/envelopes/close-preview", params={"month_key": "2026-07"}),
        await client.post("/api/v1/budgets/envelopes/close-month", json={"month_key": "2026-07"}),
    ):
        assert answer.status_code == 422, answer.text


@time_machine.travel(_NOW, tick=False)
async def test_a_close_refused_for_a_rate_names_the_currency_and_the_base(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """The refusal named the euro whatever the base: "No EUR rate for GBP" on a dollar ledger."""
    await _seed(db_session, bookings=(*_BOOKINGS, ("gbp7", date(2026, 7, 10), -9.99, "GBP", "cat_xr_food")))
    await budget_envelopes.record_month_plan(db_session, "2026-07")
    await db_session.commit()

    with pytest.raises(ValueError, match=f"^No rate from GBP into {base_currency}; month not closed"):
        await budget_envelopes.close_month(db_session, month_key="2026-07", carry_deficit=True)
