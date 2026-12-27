"""The copilot's own figures, exact and in the installation's base: parity with the float arithmetic
(#1849, #1811).

`assistant` and `copilot_digest` compute their sums, differences and averages from the exact
variants of the converted modules (`money_agg.*_in_base`, `cashflow.compute_cashflow_in_base`,
`buffer.compute_buffer_in_base`), add and subtract without rounding, divide once by the one rule,
and read a figure a module ADR-0003 still governs once onto the base's grid
(`financial_health.from_unconverted`). The answers stay JSON numbers.

This file holds each answer to the arithmetic it replaced — the period's totals as `money_agg`
folds them, rounded to the cent — on a ledger of euros and dollars, with EUR and with USD as the
base. The one
place the two part is a quotient on half a cent, where the one rule rounds away from zero
(`test_a_figure_on_half_a_cent_rounds_away_from_zero`).
"""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money, round_money, to_minor
from app.core.timezone import today_local
from app.models.account import Account
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from app.schemas.assistant import AssistantQuery
from app.schemas.money import money_number
from app.services import assistant, assistant_agent, copilot_digest, exact_figures, money_agg
from tests.conftest import USD_QUOTE, BaseCurrency

pytestmark = pytest.mark.asyncio


def _cents(value: Money | float, base: str) -> int:
    """A figure in minor units of the base: an exact one as it is (#1850), a float read once, a half
    away from zero."""
    if isinstance(value, Money):
        assert value.currency == base
        return to_minor(value)
    return to_minor(round_money(Decimal(repr(value)), base))


def _last_month() -> tuple[date, date]:
    first_this = today_local().replace(day=1)
    last = first_this - timedelta(days=1)
    return last.replace(day=1), last


async def _ledger(db: AsyncSession, base: str) -> tuple[date, date]:
    first, last = _last_month()
    days = [first + timedelta(days=i) for i in (1, 3, 6, 9, 12)]
    db.add_all([
        ExchangeRate(currency="USD", rate=1.0 / float(USD_QUOTE), quote=str(USD_QUOTE), source="ecb"),
        Account(id="acc_par_eur", iban="NL00APAR0000000001", name="Pay", balance=1234.56,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True),
        Account(id="acc_par_usd", iban="NL00APAR0000000002", name="Dollars", balance=987.65,
                currency="USD", is_active=True, is_manual=False, is_own_account=True),
    ])
    rows = (
        ("e1", "acc_par_eur", 2500.0, "EUR", "cat_salary", days[0]),
        ("e2", "acc_par_eur", -45.67, "EUR", "cat_groceries", days[1]),
        ("e3", "acc_par_eur", -120.02, "EUR", "cat_groceries", days[2]),
        ("u1", "acc_par_usd", -19.99, "USD", "cat_groceries", days[3]),
        ("u2", "acc_par_usd", -250.03, "USD", None, days[4]),
        ("u3", "acc_par_usd", 333.33, "USD", "cat_salary", days[4]),
    )
    db.add_all([
        Transaction(id=f"txn_par_{tid}", account_id=acc, booking_date=day, value_date=day,
                    amount=amount, currency=cur, category_id=cat, counterparty_name=f"Party {tid}")
        for tid, acc, amount, cur, cat, day in rows
    ])
    await db.commit()
    return first, last


async def _fold(db: AsyncSession, first: date, last: date) -> tuple[float, float]:
    """The period's income and expenses as `money_agg` folds them in the base, each currency's total
    converted once (#1849), as the numbers the old answers are computed from below."""
    conversion = await exact_figures.conversion(db)
    filters = await assistant._cashflow_filters(db)
    period = [Transaction.booking_date >= first, Transaction.booking_date <= last]
    earned = await money_agg.sum_amount_in_base(
        db, [*period, Transaction.amount > 0, *filters], *conversion
    )
    spent = await money_agg.sum_amount_in_base(
        db, [*period, Transaction.amount < 0, *filters], *conversion, absolute=True
    )
    assert earned is not None and spent is not None
    return float(earned.amount), float(spent.amount)


async def _ask(db: AsyncSession, intent: str, first: date, last: date):
    query = AssistantQuery(intent=intent, date_from=first, date_to=last, period_label="custom")
    return await assistant.execute_query(db, query, source="local")


async def test_the_copilot_totals_hold_to_the_float_fold(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    first, last = await _ledger(db_session, base_currency.code)
    earned, spent = await _fold(db_session, first, last)
    payments = 4
    old = {
        "income_total": round(earned, 2),
        "expense_total": round(spent, 2),
        "cashflow": round(earned - spent, 2),
        "month_summary": round(earned - spent, 2),
        "average_transaction": round(spent / payments, 2),
        "explain_period": round(spent, 2),
    }
    for intent, figure in old.items():
        answer = await _ask(db_session, intent, first, last)
        assert answer.value is not None, intent
        assert _cents(answer.value, base_currency) == _cents(figure, base_currency), intent
    summary = await _ask(db_session, "month_summary", first, last)
    income, expenses, net = (row.amount for row in summary.rows[:3])
    assert income is not None and expenses is not None and net is not None
    # Exact: the net is the income less the expenses to the minor unit, nothing rounded between.
    assert _cents(net, base_currency) == _cents(income, base_currency) - _cents(expenses, base_currency)


async def test_the_digest_holds_to_the_float_fold(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _ledger(db_session, base_currency.code)
    digest = await copilot_digest.build_digest(db_session, period="month", closed=True)
    first, last = _last_month()
    earned, spent = await _fold(db_session, first, last)
    facts = digest.facts
    assert facts["currency"] == base_currency.code
    for field, figure in (("income", earned), ("expenses", spent), ("net", earned - spent)):
        assert facts[field] is not None, field
        assert _cents(facts[field], base_currency) == _cents(round(figure, 2), base_currency), field
    top = facts["top_category"]
    assert top is not None
    filters = await assistant._cashflow_filters(db_session)
    period = [Transaction.booking_date >= first, Transaction.booking_date <= last]
    groceries = (
        await assistant._category_spend_in_base(
            db_session, [*period, *filters], await exact_figures.conversion(db_session)
        )
    )["cat_groceries"]
    assert groceries is not None
    assert _cents(top["amount"], base_currency) == _cents(groceries, base_currency)


async def test_a_figure_on_half_a_cent_rounds_away_from_zero(db_session: AsyncSession) -> None:
    """10.01 over two days is 5.005: the float quotient lies just below it and rounded to 5.00; the
    exact quotient is divided once, a half away from zero, to 5.01 (ADR-0045, decision 4)."""
    day = today_local() - timedelta(days=40)
    db_session.add_all([
        Account(id="acc_par_half", iban="NL00APAR0000000003", name="Half", balance=0.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True),
        Transaction(id="txn_par_half", account_id="acc_par_half", booking_date=day, value_date=day,
                    amount=-10.01, currency="EUR", category_id="cat_groceries", counterparty_name="Shop"),
    ])
    await db_session.commit()
    assert round(10.01 / 2, 2) == 5.0, "the float quotient this replaced"
    answer = await _ask(db_session, "spending_per_day", day, day + timedelta(days=1))
    assert answer.value == Money(Decimal("5.01"), "EUR")


async def test_the_agent_tools_hold_to_the_float_fold(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _ledger(db_session, base_currency.code)
    today = today_local()
    card = await assistant._safe_to_spend_card(db_session)
    one_off = await assistant_agent._affordability(db_session, amount=Decimal("123.45"), recurring=False, today=today)
    assert one_off["currency"] == base_currency.code
    assert card.safe_to_spend is not None and card.buffer is not None
    assert _cents(one_off["safe_to_spend_after"], base_currency) == _cents(
        round(money_number(card.safe_to_spend) - 123.45, 2), base_currency
    )
    assert one_off["affordable"] is (card.safe_to_spend.amount - Decimal("123.45") >= 0)
    holdings = await assistant_agent._holdings(db_session, today)
    assert holdings["currency"] == base_currency.code
    listed = await assistant_agent._recurring_list(db_session, today)
    assert listed["currency"] == base_currency.code
    # A booking keeps its own currency in the search tool, exactly as it was booked.
    found = await assistant_agent._recent_transactions(db_session, merchant="Party u2")
    assert [(row["amount"], row["currency"]) for row in found] == [(Money(Decimal("-250.03"), "USD"), "USD")]


async def test_the_answers_that_read_a_card_hold_to_its_figures(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """The answers that read another card hold, to the cent, to that card's figures (#1849): the
    goals, the income sources, net worth, the month's forecast, the balance statement and the
    category ranking."""
    from app.api.v1.endpoints._dashboard_helpers import (
        _net_worth_as_of_in_base,
        build_month_forecast,
    )
    from app.api.v1.endpoints.dashboard_trends import income_sources_in_base, savings_goals_in_base
    from app.services import report_planner

    first, last = await _ledger(db_session, base_currency.code)
    saving = await db_session.get(Account, "acc_par_eur")
    assert saving is not None
    saving.savings_goal = 5000.0
    await db_session.commit()
    today = today_local()

    goal = (await savings_goals_in_base(db_session, today))[0]
    assert goal.current_balance is not None
    still = {row.key: row.amount for row in (await _ask(db_session, "time_to_goal", first, last)).rows}
    assert _cents(still["remaining"], base_currency) == _cents(goal.goal - goal.current_balance, base_currency)

    sources = await income_sources_in_base(first, last, 1000, db=db_session)
    paid_in = await _ask(db_session, "income_sources", first, last)
    assert paid_in.rows
    assert [_cents(row.amount, base_currency) for row in paid_in.rows] == [
        _cents(source.total, base_currency) for source in sources[:5] if source.total is not None
    ]

    worth, _as_of = await _net_worth_as_of_in_base(db_session, today)
    assert worth is not None
    assert _cents((await _ask(db_session, "net_worth", first, last)).value, base_currency) == _cents(worth, base_currency)

    figures = await build_month_forecast(db_session, today)
    ends = (await _ask(db_session, "forecast_month", first, last))
    end = (
        figures.projected
        if figures.balance is not None and figures.projected is not None
        else figures.exact.projected_net_worth
    )
    assert end is not None
    assert figures.exact.projected_income is not None and figures.exact.projected_expenses is not None
    assert _cents(ends.value, base_currency) == _cents(end, base_currency)
    assert [_cents(row.amount, base_currency) for row in ends.rows] == [
        _cents(figures.exact.projected_income, base_currency),
        _cents(figures.exact.projected_expenses, base_currency),
    ]

    sheet = await report_planner._net_worth_breakdown_in_base(db_session)
    holdings = await assistant_agent._holdings(db_session, today)
    for key in ("total_assets", "total_liabilities", "net_worth"):
        assert _cents(holdings[key], base_currency) == _cents(sheet[key], base_currency), key

    filters = await assistant._cashflow_filters(db_session)
    left_out = await assistant._cashflow_excluded_category_ids(db_session)
    period = [Transaction.booking_date >= first, Transaction.booking_date <= last, *filters]
    totals = await money_agg.category_totals_in_base(
        db_session, [*assistant._per_part(period, left_out), Transaction.amount < 0],
        *await exact_figures.conversion(db_session), absolute=True, excluded_category_ids=left_out,
    )
    ranked = await _ask(db_session, "top_categories", first, last)
    assert ranked.rows
    names = await assistant._category_labels(db_session)
    by_name = {names[str(cid)]: total for cid, total in totals.items() if cid is not None}
    for row in ranked.rows:
        figure = by_name[row.label]
        assert figure is not None, row.label
        assert _cents(row.amount, base_currency) == _cents(figure, base_currency), row.label
