"""The running balance hands on `Money` of the base, at one conversion (#1849, plan #1811).

WHAT WAS WRONG. The board's functions in `budget_rollover` handed on floats (`DerivedMonth`, a NaN
where withheld), each caller read them back once, and they converted at the float rates
(`fx.load_rates` through `money_agg.conversion_from_rates`). A rate typed by hand without an ECB
quote is a rate there, while every exact answer withholds it (`exact_figures.conversion`): the
copilot's board answers valued a spend that its next answer withheld. The pool on a past day
walked the accounts through the float face of the net-worth history (`walked_eur`) at the float
rates of that day, and the comparison with the stored months carried floats.

WHAT HOLDS NOW. Every month of the walk is `Money` of the base or None; the board reads one
conversion, so a rate without a quote is withheld there too; the pool on a past day is the
history's exact walk (`Holding.walked_on`) at the board's one conversion (#2826, APP-16; it was
the quotes of that day, `quotes_as_of`), each currency's total converted once; a divergence carries `Money`. The figures are the float code's
to the cent, on both bases (`_BOARD_BEFORE`, `_POOL_BEFORE`: the float code's own, recorded).
"""
from __future__ import annotations

import math
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

import time_machine
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money
from app.models.account import Account
from app.models.budget_envelope import BudgetEnvelope
from app.models.category import Category
from app.models.exchange_rate import ExchangeRate, ExchangeRateHistory
from app.models.transaction import Transaction
from app.services import budget_rollover
from tests.conftest import USD_QUOTE, USD_RATE, BaseCurrency

_TODAY = "2026-09-15 12:00:00"
_MONTHS = ["2026-06", "2026-07", "2026-08", "2026-09"]
_FIGURES = ("opening_balance", "budgeted_amount", "spent_amount", "available")


def _cents(value: object) -> int | None:
    """A figure in whole cents: `Money` as it is, a float as `money_parity` records it; None where
    withheld (None, NaN)."""
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    amount = value.amount if isinstance(value, Money) else Decimal(repr(value))
    return int(amount.scaleb(2).quantize(Decimal(1), rounding=ROUND_HALF_UP))


async def _ledger(db: AsyncSession) -> None:
    """Two envelopes: one assigned from June, overspent in July, refunded in August, with a dollar
    spend in two months; one budgeted with no row, spending dollars in September."""
    db.add(ExchangeRate(currency="USD", rate=USD_RATE, quote=str(USD_QUOTE), source="ecb"))
    db.add_all(
        [
            Category(id="cat_rw", name="Groceries", color="#71717a", monthly_budget=75.5),
            Category(id="cat_rw2", name="Dining", color="#71717a", monthly_budget=20.0),
            Account(
                id="acc_rw", iban="NL00RWAL0000000001", name="Checking", balance=0.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True,
            ),
        ]
    )
    await db.flush()
    db.add_all(
        BudgetEnvelope(
            id=f"env_rw_{month}", month_key=month, category_id="cat_rw", budgeted_amount=amount,
            closing_balance=amount,
        )
        for month, amount in (("2026-06", 100.0), ("2026-07", 50.25), ("2026-08", 0.0))
    )
    spent = (
        (date(2026, 6, 3), -40.1, "EUR", "cat_rw"),
        (date(2026, 7, 2), -150.0, "EUR", "cat_rw"),
        (date(2026, 7, 20), -30.01, "USD", "cat_rw"),
        (date(2026, 8, 5), 12.5, "EUR", "cat_rw"),
        (date(2026, 8, 6), -7.77, "USD", "cat_rw"),
        (date(2026, 9, 2), -12.34, "USD", "cat_rw2"),
    )
    db.add_all(
        Transaction(
            id=f"rw_{n}", account_id="acc_rw", booking_date=day, amount=amount, currency=currency,
            category_id=category, is_internal_transfer=False,
        )
        for n, (day, amount, currency, category) in enumerate(spent)
    )
    await db.commit()


def _board_cents(boards: dict[str, dict[str, object]]) -> dict[str, dict[str, tuple[int | None, ...]]]:
    """The ledger's two envelopes on each board, in whole cents (the seed's categories are empty)."""
    return {
        month: {
            category_id: tuple(_cents(getattr(board[category_id], field)) for field in _FIGURES)
            for category_id in ("cat_rw", "cat_rw2")
        }
        for month, board in sorted(boards.items())
    }


_ZERO = (0, 0, 0, 0)
#: The float code before this change, on the ledger above, in whole cents per base as (opening,
#: assigned, spent, available): the walk (`derived_boards`, the same for a category list) and the
#: board with the standing budgets, which since #2260 (the owner's decision of 9 November 2026) is
#: the walk's too: Dining's recorded past months without a row read 0 there, not its plan of 20.
_BOARD_BEFORE = {
    "EUR": {
        "2026-06": {"cat_rw": (0, 10000, 4010, 5990), "cat_rw2": _ZERO},
        "2026-07": {"cat_rw": (5990, 5025, 17401, -6386), "cat_rw2": _ZERO},
        "2026-08": {"cat_rw": (0, 0, -628, 628), "cat_rw2": _ZERO},
        "2026-09": {"cat_rw": (628, 7550, 0, 8178), "cat_rw2": (0, 2000, 987, 1013)},
    },
    "USD": {
        "2026-06": {"cat_rw": (0, 10000, 5013, 4987), "cat_rw2": _ZERO},
        "2026-07": {"cat_rw": (4987, 5025, 21751, -11739), "cat_rw2": _ZERO},
        "2026-08": {"cat_rw": (0, 0, -786, 786), "cat_rw2": _ZERO},
        "2026-09": {"cat_rw": (786, 7550, 0, 8336), "cat_rw2": (0, 2000, 1234, 766)},
    },
}


@time_machine.travel(_TODAY, tick=False)
async def test_every_board_is_the_float_walks_to_the_cent(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """The walk, the standing board and the walk for a category list, to the cent of the float
    code. June to August are recorded past months, so since #2260 (the owner's decision of
    9 November 2026) the standing board reads Dining's months without a row at 0 assigned, as the
    walk does, where it read the plan of 20."""
    await _ledger(db_session)
    categories = await budget_rollover.board_categories(db_session)

    found = {
        "derived": _board_cents(await budget_rollover.derived_boards(db_session, month_keys=_MONTHS)),
        "standing": _board_cents(
            await budget_rollover.boards_with_standing_budgets(db_session, month_keys=_MONTHS)
        ),
        "categories": _board_cents(
            await budget_rollover.derived_months_for_categories(
                db_session, categories, month_keys=_MONTHS
            )
        ),
    }

    before = _BOARD_BEFORE[base_currency.code]
    standing = before
    assert found == {"derived": before, "standing": standing, "categories": before}


@time_machine.travel(_TODAY, tick=False)
async def test_every_month_of_the_walk_is_money_of_the_base(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _ledger(db_session)

    boards = await budget_rollover.boards_with_standing_budgets(db_session, month_keys=_MONTHS)
    single = await budget_rollover.board_with_standing_budgets(db_session, month_key="2026-09")

    rows = [row for board in boards.values() for row in board.values()]
    assert rows and single
    for row in (*rows, *single.values()):
        assert isinstance(row, budget_rollover.DerivedMonthInBase)
        for field in _FIGURES:
            figure = getattr(row, field)
            assert isinstance(figure, Money) and figure.currency == base_currency, field
        assert row.opening_balance + row.budgeted_amount - row.spent_amount == row.available


@time_machine.travel(_TODAY, tick=False)
async def test_a_rate_typed_without_a_quote_is_withheld_on_the_board(
    db_session: AsyncSession,
) -> None:
    """Francs at a rate typed by hand, no ECB quote: the exact answers withhold them, and the
    board does too, whatever float rates its caller hands it (the copilot's board answers)."""
    await _ledger(db_session)
    db_session.add(ExchangeRate(currency="CHF", rate=0.9, source="manual"))
    db_session.add(
        Transaction(
            id="rw_chf", account_id="acc_rw", booking_date=date(2026, 9, 3), amount=-10.0,
            currency="CHF", category_id="cat_rw2", is_internal_transfer=False,
        )
    )
    await db_session.commit()

    board = await budget_rollover.board_with_standing_budgets(
        db_session, month_key="2026-09"
    )

    assert board["cat_rw2"].spent_amount is None and board["cat_rw2"].available is None
    # The envelope without francs keeps its figure.
    assert board["cat_rw"].available is not None


async def _accounts(db: AsyncSession) -> None:
    """A checking account in euros and one in dollars, each with bookings after the last day of
    August, a broker the pool leaves out, and the dollar's quote of August beside today's."""
    db.add(ExchangeRate(currency="USD", rate=USD_RATE, quote=str(USD_QUOTE), source="ecb"))
    db.add(
        ExchangeRateHistory(
            currency="USD", day=date(2026, 8, 3), rate=1.0 / 1.2, quote="1.2", source="ecb"
        )
    )
    db.add_all(
        [
            Account(
                id="acc_rw_eur", iban="NL00RWAL0000000002", name="Checking", balance=1000.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True,
                manual_account_kind="checking",
            ),
            Account(
                id="acc_rw_usd", iban="NL00RWAL0000000003", name="Dollars", balance=200.0,
                currency="USD", is_active=True, is_manual=False, is_own_account=True,
                manual_account_kind="checking",
            ),
            Account(
                id="acc_rw_broker", iban="NL00RWAL0000000004", name="Broker", balance=400.0,
                currency="EUR", is_active=True, is_manual=True, is_own_account=True,
                manual_account_kind="broker",
            ),
        ]
    )
    await db.flush()
    db.add_all(
        Transaction(
            id=f"rw_acc_{n}", account_id=account, booking_date=day, amount=amount,
            currency=currency, is_internal_transfer=False,
        )
        for n, (account, day, amount, currency) in enumerate(
            (
                ("acc_rw_eur", date(2026, 7, 1), -10.0, "EUR"),
                ("acc_rw_eur", date(2026, 9, 10), -100.0, "EUR"),
                ("acc_rw_eur", date(2026, 9, 12), 50.0, "EUR"),
                ("acc_rw_usd", date(2026, 7, 1), -5.0, "USD"),
                ("acc_rw_usd", date(2026, 9, 11), -20.01, "USD"),
            )
        )
    )
    await db.commit()


#: The float code before this change: the pool's accounts on (today, the last day of August) in
#: whole cents, per base. August's at today's quote since #2826 APP-16 (the float code's, at
#: August's 1.20: 123334 and 148001), the conversion the board's envelopes are valued at.
_POOL_BEFORE = {"EUR": (116000, 122601), "USD": (145000, 153251)}


@time_machine.travel(_TODAY, tick=False)
async def test_the_pool_is_the_float_codes_to_the_cent(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _accounts(db_session)

    today = await budget_rollover.budget_money_as_of(
        db_session, on=date(2026, 9, 15)
    )
    august = await budget_rollover.budget_money_as_of(
        db_session, on=date(2026, 8, 31)
    )

    assert (_cents(today.total), _cents(august.total)) == _POOL_BEFORE[base_currency.code]
    assert today.accounts == august.accounts == 2


@time_machine.travel(_TODAY, tick=False)
async def test_a_past_day_is_the_historys_exact_walk_at_the_boards_conversion(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """The euro account's 1050.00 and the dollar account's 220.01 on the last day of August, each
    currency's total converted once at the board's quote of 1.25, never at the float rates, and not
    at August's 1.20 either: the envelopes it is set against are valued at the board's (#2826,
    APP-16)."""
    await _accounts(db_session)

    august = await budget_rollover.budget_money_as_of(
        db_session, on=date(2026, 8, 31)
    )

    expected = {"EUR": Decimal("1226.01"), "USD": Decimal("1532.51")}[base_currency.code]
    assert august.total == Money(expected, base_currency.code)
    assert august.unconvertible == frozenset()


@time_machine.travel(_TODAY, tick=False)
async def test_a_rate_typed_without_a_quote_withholds_a_past_pool(db_session: AsyncSession) -> None:
    await _accounts(db_session)
    db_session.add(ExchangeRate(currency="CHF", rate=0.9, source="manual"))
    db_session.add(
        Account(
            id="acc_rw_chf", iban="CH00RWAL0000000005", name="Francs", balance=300.0,
            currency="CHF", is_active=True, is_manual=False, is_own_account=True,
            manual_account_kind="checking",
        )
    )
    await db_session.commit()

    for day in (date(2026, 8, 31), date(2026, 9, 15)):
        money = await budget_rollover.budget_money_as_of(
            db_session, on=day
        )
        assert money.total is None, day
        assert money.unconvertible == frozenset({"CHF"}), day


@time_machine.travel(_TODAY, tick=False)
async def test_a_divergence_carries_money_of_the_base(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """August's stored row says it opened at 30.00 and spent nothing; the walk opens it at zero
    (July was overspent) and folds its refund and its dollar spend."""
    await _ledger(db_session)
    august = await db_session.get(BudgetEnvelope, "env_rw_2026-08")
    assert august is not None
    august.opening_balance = 30.0
    august.status = "closed"
    await db_session.commit()

    divergences = {d.month_key: d for d in await budget_rollover.compare_with_stored(
        db_session, month_key="2026-08"
    )}

    found = divergences["2026-08"]
    for figure in (
        found.stored_opening, found.derived_opening, found.stored_spent, found.derived_spent,
        found.stored_available, found.derived_available, found.opening_gap, found.spend_gap,
        found.available_gap,
    ):
        assert isinstance(figure, Money) and figure.currency == base_currency
    assert found.opening_gap == Money(Decimal("30.00"), base_currency.code)
    assert found.decomposes
