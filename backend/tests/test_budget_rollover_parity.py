"""The running balance of every envelope, exact and in the installation's base: parity with the
float walk (#1849, #1811).

`budget_rollover.derive_available_series_in_base` walks in whole minor units: the assigned amounts
from their minor-unit twins, a standing plan put on the base's grid by the one rule, the spend of
each month with each currency's total converted once (`_sum_spending_by_month_in_base`). opening +
assigned - spent = available holds exactly in every month, a shortfall carries as zero, and a
withheld spend withholds its month and every month after it. `budget_money_as_of` takes the tracking accounts
off the accounts' total in the base, where it took a EUR figure off a total already in the base.

The demo households' twelve months of rollover are equal to the cent before and after
(`scripts/money_parity.py`); here the identity is held on every envelope and month they read.
"""
from __future__ import annotations

import asyncio
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money, from_float, from_minor
from app.core.timezone import today_local
from app.models.account import Account
from app.models.budget_envelope import BudgetEnvelope
from app.models.category import Category
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from app.services import budget_rollover, exact_figures
from app.services.budget_rollover import derive_available_series_in_base
from tests.conftest import USD_QUOTE, USD_RATE, BaseCurrency

_DEMO_DAY = date(2026, 10, 1)

#: Assigned per month: (month, amount).
_ASSIGNED = (("2026-06", 100.0), ("2026-07", 50.25), ("2026-08", 0.0))
#: Spent: (day, amount, currency). July overspends, August is a refund and a dollar spend.
_SPENT = (
    (date(2026, 6, 3), -40.1, "EUR"),
    (date(2026, 6, 9), -0.2, "EUR"),
    (date(2026, 7, 2), -150.0, "EUR"),
    (date(2026, 7, 20), -30.01, "USD"),
    (date(2026, 8, 5), 12.5, "EUR"),
    (date(2026, 8, 6), -7.77, "USD"),
)


async def _seed(db: AsyncSession) -> None:
    db.add(ExchangeRate(currency="USD", rate=USD_RATE, quote=str(USD_QUOTE), source="ecb"))
    db.add_all(
        [
            Category(id="cat_rp", name="Rollover parity", color="#71717a", monthly_budget=75.5),
            Account(
                id="acc_rp", iban="NL00RPAR0000000001", name="Rollover parity", balance=0.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True,
            ),
        ]
    )
    await db.flush()
    db.add_all(
        BudgetEnvelope(
            id=f"env_rp_{month}", month_key=month, category_id="cat_rp", budgeted_amount=amount,
            closing_balance=amount,
        )
        for month, amount in _ASSIGNED
    )
    db.add_all(
        Transaction(
            id=f"rp_{n}", account_id="acc_rp", booking_date=day, amount=amount, currency=currency,
            category_id="cat_rp", is_internal_transfer=False,
        )
        for n, (day, amount, currency) in enumerate(_SPENT)
    )
    await db.commit()


@pytest.mark.asyncio
async def test_the_walk_is_exact_in_the_base_and_reads_the_conversion_it_is_not_handed(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _seed(db_session)
    quotes = {"EUR": Decimal(1), "USD": USD_QUOTE}

    exact = await derive_available_series_in_base(
        db_session, category_ids=["cat_rp"], first_month="2026-06", last_month="2026-09",
        base=base_currency, quotes=quotes,
        plans={"cat_rp": Money(Decimal("75.50"), base_currency)}, plan_months=["2026-09"],
    )
    read = await derive_available_series_in_base(
        db_session, category_ids=["cat_rp"], first_month="2026-06", last_month="2026-09",
        **(await exact_figures.conversion(db_session))._asdict(),
    )

    rows = exact["cat_rp"]
    assert [row.month_key for row in rows] == ["2026-06", "2026-07", "2026-08", "2026-09"]
    for row in rows:
        assert row.opening_balance is not None and row.budgeted_amount is not None
        assert row.spent_amount is not None and row.available is not None
        assert row.available.currency == base_currency
        # The identity, exactly, in whole minor units.
        assert row.opening_balance + row.budgeted_amount - row.spent_amount == row.available
    # July overspends; August opens at zero, not in the red.
    assert rows[1].available is not None and rows[1].available.amount < 0
    assert rows[2].opening_balance == Money(Decimal(0), base_currency)
    assert rows[3].from_plan and rows[3].budgeted_amount == Money(Decimal("75.50"), base_currency)

    # Without the plan, the same walk at the conversion the database holds.
    assert read == await derive_available_series_in_base(
        db_session, category_ids=["cat_rp"], first_month="2026-06", last_month="2026-09",
        base=base_currency, quotes=quotes,
    )


@pytest.mark.asyncio
async def test_a_withheld_spend_withholds_its_month_and_every_month_after_it(
    db_session: AsyncSession,
) -> None:
    await _seed(db_session)

    exact = await derive_available_series_in_base(
        db_session, category_ids=["cat_rp"], first_month="2026-06", last_month="2026-09",
        base="EUR", quotes={"EUR": Decimal(1)},
    )
    june, july, august, september = exact["cat_rp"]
    assert june.available == Money(Decimal("59.70"), "EUR")
    assert july.spent_amount is None and july.available is None
    assert august.opening_balance is None and august.available is None
    assert september.available is None


@pytest.mark.asyncio
async def test_the_pool_takes_the_tracking_accounts_off_in_the_base(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    db_session.add(
        ExchangeRate(currency="USD", rate=USD_RATE, quote=str(USD_QUOTE), source="ecb")
    )
    db_session.add_all(
        [
            Account(
                id="acc_rp_chk", iban="NL00RPAR0000000002", name="Checking", balance=1000.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True,
                manual_account_kind="checking",
            ),
            Account(
                id="acc_rp_broker", iban="NL00RPAR0000000003", name="Broker", balance=400.0,
                currency="EUR", is_active=True, is_manual=True, is_own_account=True,
                manual_account_kind="broker",
            ),
        ]
    )
    await db_session.commit()

    money = await budget_rollover.budget_money_as_of(db_session, on=today_local())

    # The two accounts' 1400 euros less the broker's 400: in dollars 1750.00 - 500.00, where a
    # dollar total less 400 euros (1350.00) was taken before.
    assert money.total == from_float(base_currency.of(1000.0), base_currency)
    assert money.accounts == 1


async def _walk_identities(database: Path) -> int:
    """Every envelope and month the board reads over the last twelve months, held to the identity;
    the rows checked counted."""
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from app.services import fx

    engine = create_async_engine(f"sqlite+aiosqlite:///{database}")
    try:
        maker = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
        async with maker() as session:
            base = await fx.get_base_currency(session)
            months = [
                (_DEMO_DAY.replace(day=1) - timedelta(days=31 * back)).strftime("%Y-%m")
                for back in range(12)
            ]
            boards = await budget_rollover.derived_boards(session, month_keys=months)
            checked = 0
            for month, board in boards.items():
                for category_id, row in board.items():
                    opening, budgeted, spent = (row.opening_balance, row.budgeted_amount, row.spent_amount)
                    if opening is None or budgeted is None or spent is None or row.available is None:
                        continue
                    assert {figure.currency for figure in (opening, budgeted, spent)} == {base}
                    assert opening + budgeted - spent == row.available, (month, category_id)
                    checked += 1
            await session.rollback()
            return checked
    finally:
        await engine.dispose()


@pytest.mark.parametrize("household", ["nl", "us"])
def test_twelve_months_of_rollover_hold_the_identity_on_the_demo_household(
    tmp_path: Path, household: str
) -> None:
    from scripts.money_parity import frozen_clock, seed

    database = tmp_path / f"{household}.db"
    seed(household, database, _DEMO_DAY)
    with frozen_clock(_DEMO_DAY):
        checked = asyncio.run(_walk_identities(database))
    assert checked > 0, "the demo household's board reads envelopes"


# THE COMPARISON WITH STORED MONTHS, in whole minor units (#1849): the gaps are exact differences,
# the decomposition holds with no tolerance, and "holds money" is "not zero on the base's grid",
# so a currency with three decimals is not read as empty below half a cent.


def _eur(minor: int) -> Money:
    return from_minor(minor, "EUR")


def _divergence(available_gap_cents: int) -> budget_rollover.Divergence:
    return budget_rollover.Divergence(
        month_key="2026-02", category_id="cat_rp", category_name="Rollover parity",
        stored_opening=_eur(5000), derived_opening=_eur(0), stored_budgeted=_eur(10000),
        derived_budgeted=_eur(10000), stored_spent=_eur(7500), derived_spent=_eur(0),
        stored_available=_eur(10000 + available_gap_cents), derived_available=_eur(10000),
        reasons=("spend_frozen_by_close",), currency="EUR",
    )


def test_a_divergence_decomposes_exactly_or_not_at_all() -> None:
    exact = _divergence(-2500)
    assert (exact.opening_gap, exact.spend_gap, exact.available_gap) == (
        _eur(5000), _eur(7500), _eur(-2500)
    )
    assert exact.decomposes
    # A cent the two gaps do not account for is a cause neither names, not float noise.
    assert not _divergence(-2501).decomposes


def _month(available: str | None, budgeted: str = "0") -> budget_rollover.DerivedMonthInBase:
    zero = Money(Decimal(0), "KWD")
    return budget_rollover.DerivedMonthInBase(
        month_key="2026-02", category_id="cat_rp", opening_balance=zero,
        budgeted_amount=Money(Decimal(budgeted), "KWD"), spent_amount=zero,
        available=None if available is None else Money(Decimal(available), "KWD"),
    )


def test_three_fils_are_money_in_a_base_with_three_decimals() -> None:
    assert budget_rollover.holds_money(_month("0.003"), "KWD")
    assert not budget_rollover.holds_money(_month("0"), "KWD")
    assert budget_rollover.holds_money(_month(None), "KWD")
    category = Category(id="cat_rp", name="Rollover parity", color="#71717a")
    assert budget_rollover.is_an_envelope_this_month(category, _month("0", budgeted="0.004"), "KWD")


def test_a_shortfall_of_three_fils_was_not_carried() -> None:
    category = Category(id="cat_rp", name="Rollover parity", color="#71717a")
    previous = BudgetEnvelope(
        id="env_prev", month_key="2026-01", category_id="cat_rp", opening_balance=0.0,
        budgeted_amount=0.0, spent_amount=0.003, rollover_out=0.0, status="closed",
    )
    assert budget_rollover.explain_opening_gap(category, previous, base="KWD") == (
        "deficit_not_carried",
    )
