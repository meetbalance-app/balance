"""The envelopes, exact and in the installation's base: parity with the float arithmetic (#1849,
#1811).

`budget_envelopes` sums an envelope's net spend exactly (`_sum_spending_for_month_in_base`,
`_sum_spending_by_month_in_base`): `money_agg` converts each currency's total once, and the branch
is folded and negated in whole minor units, so the figure is rounded nowhere here. An amount typed
in goes onto the base's
grid by the money core's one rule once, where it comes in, a half away from zero, where `round(x,
2)` stood; a figure the module computes is `Money` already, and `stored_amount` hands the `Float`
column its float. The close is exact: opening + assigned - spent = the balance before the close,
and that minus what rolls out = the closing balance, in whole minor units, on every stored
envelope of both demo households.

Where the two can part: a stored figure on exactly half a cent, which `round` took to the even
neighbour of its binary value and the one rule takes away from zero
(`test_a_stored_figure_goes_on_the_grid_by_the_one_rule`). The demo households hold none; their
budgets board is equal to the cent before and after (`scripts/money_parity.py`).
"""
from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money, decimal_from_json, from_float, round_money
from app.core.timezone import today_local
from app.models.account import Account
from app.models.budget_envelope import BudgetEnvelope
from app.models.budget_envelope_posting import BudgetEnvelopePosting
from app.models.category import Category
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from app.services import budget_envelopes, fx
from app.services.budget_envelopes import (
    EnvelopeRow,
    _compute_preview_item,
    _sum_spending_by_month_in_base,
    _sum_spending_for_month_in_base,
    board_subtrees,
    month_key_for_date,
    stored_amount,
    target_needed_in_base,
)
from tests.conftest import USD_QUOTE, USD_RATE, BaseCurrency

_MONTH = "2026-08"
_FIRST = date(2026, 8, 1)
#: The day the demo households are built and read on.
_DEMO_DAY = date(2026, 10, 1)

#: Bookings in two currencies on one budgeted parent and its child, a refund among them:
#: (category, amount, currency).
_BOOKINGS = (
    ("cat_bp_food", -12.34, "EUR"),
    ("cat_bp_food", -0.1, "EUR"),
    ("cat_bp_food", -0.2, "EUR"),
    ("cat_bp_food_out", -45.67, "USD"),
    ("cat_bp_food_out", -0.03, "USD"),
    ("cat_bp_food", 5.05, "EUR"),
    ("cat_bp_home", -999.99, "EUR"),
    ("cat_bp_home", -100.01, "USD"),
)


async def _seed(db: AsyncSession) -> None:
    db.add(ExchangeRate(currency="USD", rate=USD_RATE, quote=str(USD_QUOTE), source="ecb"))
    db.add_all(
        [
            Category(id="cat_bp_food", name="Food", color="#71717a", monthly_budget=300.0),
            Category(
                id="cat_bp_food_out", name="Eating out", color="#71717a", parent_id="cat_bp_food"
            ),
            Category(id="cat_bp_home", name="Home", color="#71717a", monthly_budget=1200.0),
            Account(
                id="acc_bp", iban="NL00BPAR0000000001", name="Budget parity", balance=0.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True,
            ),
        ]
    )
    await db.flush()
    db.add_all(
        Transaction(
            id=f"bp_{n}", account_id="acc_bp", booking_date=_FIRST + timedelta(days=n % 27),
            amount=amount, currency=currency, category_id=category, is_internal_transfer=False,
        )
        for n, (category, amount, currency) in enumerate(_BOOKINGS)
    )
    await db.commit()


@pytest.mark.parametrize(
    ("value", "base", "stored"),
    [
        (12.34, "EUR", 12.34),  # a whole cent is written as it is
        (0.1 + 0.2, "EUR", 0.3),  # float noise lands on its cent
        (2.675, "EUR", 2.68),  # round(2.675, 2) == 2.67: the binary value lies below the half
        (0.125, "USD", 0.13),  # round(0.125, 2) == 0.12: an exact half went to the even cent
        (-2.675, "EUR", -2.68),  # away from zero on both sides
        (1234.5, "JPY", 1235.0),  # a base without decimals stores whole yen
        (1.0005, "KWD", 1.001),  # and one with three stores whole fils
    ],
)
def test_a_stored_figure_goes_on_the_grid_by_the_one_rule(
    value: float, base: str, stored: float
) -> None:
    figure = round_money(decimal_from_json(value), base)
    assert stored_amount(figure) == stored
    assert from_float(stored_amount(figure), base) == figure


def _empty_row(month: str, category_id: str) -> BudgetEnvelope:
    return BudgetEnvelope(
        id=f"env_{category_id}_{month}", month_key=month, category_id=category_id,
        opening_balance=0.0, budgeted_amount=0.0, spent_amount=0.0, rollover_in=0.0,
        rollover_out=0.0, closing_balance=0.0, status="open",
    )


@pytest.mark.asyncio
async def test_an_assignment_on_half_a_cent_is_stored_away_from_zero_once(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    # On the board without a plan to seed (#2187): a target, and the month's row, still empty.
    db_session.add(
        Category(
            id="cat_bp_half", name="Half", color="#71717a", monthly_budget=0.0,
            target_type="monthly", target_amount=10.0,
        )
    )
    db_session.add(_empty_row(_MONTH, "cat_bp_half"))
    await db_session.commit()

    response = await client.post(
        "/api/v1/budgets/envelopes/allocate",
        json={"month_key": _MONTH, "category_id": "cat_bp_half", "amount": 2.675},
    )
    assert response.status_code == 200, response.text
    row = (
        await db_session.execute(
            select(BudgetEnvelope).where(BudgetEnvelope.category_id == "cat_bp_half")
        )
    ).scalar_one()

    # `round(2.675, 2)` stored 2.67; the one rule stores 2.68, on the envelope and its posting.
    assert row.budgeted_amount == 2.68
    assert row.closing_balance == 2.68
    postings = (
        await db_session.execute(
            select(BudgetEnvelopePosting.amount, BudgetEnvelopePosting.amount_minor).where(
                BudgetEnvelopePosting.envelope_id == row.id
            )
        )
    ).all()
    assert postings == [(2.68, 268)]


@pytest.mark.asyncio
async def test_the_spend_is_exact_in_the_base(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _seed(db_session)
    ids = ["cat_bp_food", "cat_bp_home"]
    quotes = {"EUR": Decimal(1), "USD": USD_QUOTE}

    exact = await _sum_spending_for_month_in_base(db_session, _MONTH, ids, base_currency, quotes)

    # Food: 12.34 + 0.10 + 0.20 - 5.05 = 7.59 EUR and 45.70 USD (the child folds into its parent);
    # Home: 999.99 EUR and 100.01 USD. Each currency's total converted once, into the base:
    # 45.70 / 1.25 = 36.56 and 100.01 / 1.25 = 80.008 -> 80.01; 7.59 * 1.25 = 9.4875 -> 9.49 and
    # 999.99 * 1.25 = 1249.9875 -> 1249.99.
    wanted = (
        {"cat_bp_food": "44.15", "cat_bp_home": "1080.00"}
        if base_currency == "EUR"
        else {"cat_bp_food": "55.19", "cat_bp_home": "1350.00"}
    )
    assert exact == {cid: Money(Decimal(text), base_currency) for cid, text in wanted.items()}

    subtrees = await board_subtrees(db_session, ids)
    by_month = await _sum_spending_by_month_in_base(
        db_session, _MONTH, _MONTH, ids, base_currency, quotes, subtrees=subtrees
    )
    assert by_month == {_MONTH: exact}


@pytest.mark.asyncio
async def test_a_currency_without_a_quote_withholds_its_envelope_and_never_reads_zero(
    db_session: AsyncSession,
) -> None:
    await _seed(db_session)

    exact = await _sum_spending_for_month_in_base(
        db_session, _MONTH, ["cat_bp_food", "cat_bp_home"], "EUR", {"EUR": Decimal(1)}
    )

    assert exact == {"cat_bp_food": None, "cat_bp_home": None}


@pytest.mark.asyncio
async def test_the_refunds_are_the_inflows_folded_exactly(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _seed(db_session)

    refunds = await budget_envelopes.refunds_for_month(
        db_session, _MONTH, ["cat_bp_food", "cat_bp_home"], base_currency.conversion
    )

    assert refunds == {
        "cat_bp_food": Money(Decimal(repr(base_currency.of(5.05))), base_currency)
    }


async def _close_identities(database: Path) -> int:
    """Every stored envelope of ``database`` previewed for a close both ways, after the board of
    the running month has refolded its spend: the identities checked, the rows counted."""
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    engine = create_async_engine(f"sqlite+aiosqlite:///{database}")
    try:
        maker = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
        async with maker() as session:
            await budget_envelopes.get_month_envelopes(session, _DEMO_DAY.strftime("%Y-%m"))
            await session.flush()
            base = await fx.get_base_currency(session)
            rows = (
                await session.execute(
                    select(BudgetEnvelope, Category).join(
                        Category, Category.id == BudgetEnvelope.category_id
                    )
                )
            ).all()
            for envelope, category in rows:
                row = EnvelopeRow(envelope=envelope, category=category)
                where = (envelope.month_key, category.id)
                for carry_deficit in (False, True):
                    item = _compute_preview_item(row, carry_deficit=carry_deficit, base=base)
                    opening, budgeted, spent, pre_close, out, closing = (
                        item.opening_balance,
                        item.budgeted_amount,
                        item.spent_amount,
                        item.pre_close_balance,
                        item.rollover_out,
                        item.closing_balance,
                    )
                    assert opening + budgeted - spent == pre_close, where
                    assert pre_close - out == closing, where
                    assert item.next_opening_balance == item.rollover_out, where
                # What the board just stored holds the same identity in the twins the triggers
                # wrote: an open envelope closes at opening + assigned - spent, to the minor unit.
                if envelope.status == "open":
                    stored = from_float(envelope.closing_balance, base)
                    assert stored == (
                        from_float(envelope.opening_balance, base)
                        + from_float(envelope.budgeted_amount, base)
                        - from_float(envelope.spent_amount, base)
                    ), where
            await session.rollback()
            return len(rows)
    finally:
        await engine.dispose()


@pytest.mark.parametrize("household", ["nl", "us"])
def test_the_close_holds_exactly_on_every_stored_envelope_of_the_demo_household(
    tmp_path: Path, household: str
) -> None:
    from scripts.money_parity import frozen_clock, seed

    database = tmp_path / f"{household}.db"
    seed(household, database, _DEMO_DAY)
    with frozen_clock(_DEMO_DAY):
        checked = asyncio.run(_close_identities(database))
    assert checked > 0, "the demo household stores envelopes"


@pytest.mark.asyncio
async def test_ready_to_assign_is_the_exact_difference_and_its_trace_needs_no_rounding_step(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    db_session.add(ExchangeRate(currency="USD", rate=USD_RATE, quote=str(USD_QUOTE), source="ecb"))
    db_session.add(
        Account(
            id="acc_bp_rta", iban="NL00BPAR0000000002", name="Checking", balance=1000.0,
            currency="EUR", is_active=True, is_manual=False, is_own_account=True,
            manual_account_kind="checking",
        )
    )
    await db_session.commit()

    # The terms come in exact (the board's sums of its lines), and the pool is their exact
    # difference: the steps reconcile to it with no rounding step. The float sum rounded the pool
    # and each step apart and needed a step of a cent to reconcile.
    pool = await budget_envelopes.compute_ready_to_assign(
        db_session, month_key_for_date(today_local()),
        envelopes_total=Money(Decimal("0.30"), base_currency),
        overspent_total=Money(Decimal("12.35"), base_currency), envelope_count=1,
    )

    accounts = Money(Decimal(repr(base_currency.of(1000.0))), base_currency)
    assert pool.amount == accounts - Money(Decimal("12.65"), base_currency)
    assert [step.op for step in pool.trace.steps] == ["accounts", "envelopes", "overspent"]
    steps = sum((Decimal(repr(step.result)) for step in pool.trace.steps), Decimal(0))
    assert steps == pool.amount.amount == Decimal(repr(pool.trace.result))
    assert pool.trace.currency == base_currency


# TARGETS, SUGGESTIONS AND AUTO-ASSIGN (#1849, the part after the close). A target's month is one
# figure: X, 4.35 weeks of X rounded once, or the month's own part of a total spread over months by
# the money core's `allocate`, so the parts a reader is asked for add up to the total exactly.


def _target_row(
    kind: str,
    amount: float,
    *,
    budgeted: float = 0.0,
    month: str = "2026-10",
    target_date: date | None = None,
) -> EnvelopeRow:
    category = Category(
        id=f"cat_t_{kind}", name=kind, color="#71717a", target_type=kind, target_amount=amount,
        target_date=target_date,
    )
    envelope = BudgetEnvelope(
        id=f"env_t_{kind}", month_key=month, category_id=category.id, budgeted_amount=budgeted,
        opening_balance=0.0, spent_amount=0.0,
    )
    return EnvelopeRow(envelope=envelope, category=category)


def _needed(row: EnvelopeRow, available: Money | None, base: str) -> Money | None:
    return target_needed_in_base(
        target_type=row.category.target_type,
        target_amount=budget_envelopes.target_amount_in_base(row.category, base),
        target_date=row.category.target_date,
        budgeted=budget_envelopes.assigned_in_base(row.envelope, base),
        available=available,
        month_key=row.envelope.month_key,
        target_snoozed_month=None,
        base=base,
    )


def _eur(text: str) -> Money:
    return Money(Decimal(text), "EUR")


@pytest.mark.parametrize(
    ("row", "available", "wanted"),
    [
        # 4.35 weeks of 12.50 is 54.375: the month's figure, rounded once, a half away from zero.
        (_target_row("weekly", 12.5), 0.0, "54.38"),
        (_target_row("weeklyRefill", 12.5), 10.0, "44.38"),
        # A year of 1000 spread over its twelve months: January to April carry the four cents.
        (_target_row("yearlySetAside", 1000.0, month="2026-01"), 0.0, "83.34"),
        (_target_row("yearlySetAside", 1000.0, month="2026-10"), 0.0, "83.33"),
        # 100 over three saving months: this month is the first part and takes the cent left over.
        (_target_row("byDate", 100.0, target_date=date(2027, 1, 15)), 0.0, "33.34"),
        (_target_row("monthly", 400.0, budgeted=150.0), 0.0, "250.00"),
    ],
)
def test_a_target_asks_its_month_exactly(row: EnvelopeRow, available: float, wanted: str) -> None:
    assert _needed(row, from_float(available, "EUR"), "EUR") == Money(Decimal(wanted), "EUR")


def test_twelve_months_of_a_yearly_set_aside_add_up_to_the_year() -> None:
    asked = [
        _needed(_target_row("yearlySetAside", 1000.0, month=f"2026-{m:02d}"), _eur("0"), "EUR")
        for m in range(1, 13)
    ]
    assert sum((a for a in asked if a is not None), _eur("0")) == _eur("1000")


def test_a_dated_target_paid_as_asked_is_met_to_the_cent() -> None:
    available = _eur("0")
    for month in ("2026-10", "2026-11", "2026-12"):
        row = _target_row("byDate", 100.0, month=month, target_date=date(2027, 1, 15))
        asked = _needed(row, available, "EUR")
        assert asked is not None
        available += asked
    assert available == _eur("100")


def test_a_withheld_balance_withholds_what_a_balance_target_asks() -> None:
    assert _needed(_target_row("refill", 100.0), None, "EUR") is None


def test_the_month_cost_adds_each_targets_month_rounded_once() -> None:
    rows = [_target_row("weekly", 12.5), _target_row("weeklyRefill", 12.5)]
    cost = budget_envelopes.month_cost(rows, month_key="2026-10", base="EUR")
    assert cost == _eur("108.76")


def test_overfunding_reads_the_same_month_of_the_target_as_the_need() -> None:
    row = _target_row("yearlySetAside", 1000.0, budgeted=100.0, month="2026-01")
    assert budget_envelopes._overfunded_by(row, available=_eur("0"), base="EUR") == _eur("16.66")


def test_the_board_trace_needs_no_rounding_step_and_refuses_a_cent_it_cannot_explain() -> None:
    now = datetime(2026, 10, 1, 12, 0)
    exact = budget_envelopes.build_board_available_traced(
        total_opening=_eur("10.10"), total_budgeted=_eur("0.20"), total_spent=_eur("0.30"),
        total_available=_eur("10.00"), envelope_count=2, computed_at=now, base="EUR",
    )
    assert [step.op for step in exact.steps] == ["opening", "budgeted", "spent"]
    with pytest.raises(ValueError, match="miss the figure"):
        budget_envelopes.build_board_available_traced(
            total_opening=_eur("10.10"), total_budgeted=_eur("0.20"), total_spent=_eur("0.30"),
            total_available=_eur("10.01"), envelope_count=2, computed_at=now, base="EUR",
        )


async def _auto_assign_identities(database: Path) -> int:
    """Every auto-assign plan of the running month on ``database``: what the plan takes out of
    Ready to assign is, to the minor unit, what its amounts move. The plans counted."""
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    engine = create_async_engine(f"sqlite+aiosqlite:///{database}")
    try:
        maker = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
        async with maker() as session:
            month = _DEMO_DAY.strftime("%Y-%m")
            base = await fx.get_base_currency(session)
            plans = await budget_envelopes.plan_every_auto_assign(session, month_key=month)
            current = {
                row.category.id: budget_envelopes.assigned_in_base(row.envelope, base)
                for row in await budget_envelopes.get_month_envelopes(session, month)
            }
            _rows, walk = await budget_envelopes.month_rows_and_walk(session, month)
            zero = Money(Decimal(0), base)

            def above_zero(figure: Money) -> Money:
                return figure if figure.amount > 0 else zero

            for plan in plans:
                # What a move takes out of Ready to assign is what it raises the envelope's balance
                # above zero (#2826, APP-4): the pool holds no envelope's red.
                moved = sum(
                    (
                        above_zero(held + amount - current[cid]) - above_zero(held)
                        for cid, amount in plan.amounts.items()
                        if (held := walk[cid].available) is not None
                    ),
                    zero,
                )
                assert moved == plan.applies, plan.strategy
            await session.rollback()
            return len(plans)
    finally:
        await engine.dispose()


@pytest.mark.parametrize("household", ["nl", "us"])
def test_every_auto_assign_plan_moves_exactly_what_it_takes_from_the_pool(
    tmp_path: Path, household: str
) -> None:
    from scripts.money_parity import frozen_clock, seed

    database = tmp_path / f"{household}.db"
    seed(household, database, _DEMO_DAY)
    with frozen_clock(_DEMO_DAY):
        checked = asyncio.run(_auto_assign_identities(database))
    assert checked == len(budget_envelopes.AUTO_ASSIGN_STRATEGIES)
