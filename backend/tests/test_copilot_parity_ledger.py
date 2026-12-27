"""Every row of the issue's table, on one ledger (#1453).

`test_copilot_parity_a.py` seeds the ledger the acceptance of #1453 asks for: a split, a
subcategory, a refund, an internal transfer, a hand-kept account, an account the reader hid, a
linked mortgage, a direct debit the reader moved to the Subscriptions tab, a currency with a rate
and one without. It measures rows 2 to 8 there. Part B measured the other rows each on a small
ledger of its own (`test_copilot_parity_b.py`, where each was red first); here they are measured on
the one ledger, each against the card, the board or the endpoint the issue names:

    row 1   how this month ends               the forecast card
    row 6   the biggest shop in a category    the breakdown's slices
    row 9   subscriptions                     the subscriptions card's tab
    row 10  my balance, the accounts          the Safe-to-spend buffer and GET /accounts
    row 11  the wealth composition            the summary's net worth
    row 12  time to a goal                    the goal card
    row 13  the net-worth change              the summary's change and its date
    row 14  the largest one-offs              the biggest expense
    row 15  price creep                       the subscriptions card's year-over-year pair
    row 16  a withheld figure                 the summary's currencies without a rate
    row 17  a listed transaction              the transaction endpoint
    row 18  "this month"                      the calendar month the dashboard opens on, brief and digest too
    row 19  setting a budget                  the category endpoint, on the envelope board
    row 20  the buffer chip                   the Safe-to-spend card

then a recurring cost without a rate, withheld as the subscriptions card withholds one, and the
chart's months, which are the period totals.
"""
from __future__ import annotations

from datetime import date, timedelta

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import dashboard
from app.core.config import get_settings
from app.core.currency_sign import sign_of
from app.core.money import Money
from app.core.timezone import today_local
from app.schemas.assistant import AssistantQuery
from app.services import (
    assistant,
    assistant_agent,
    copilot_digest,
    exact_figures,
    insights,
    recurring_expenses,
)
from app.services.budget_envelopes import month_key_for_date, record_month_plan
from app.services.recurring_expenses import RecurringExpenseGroup
from tests.conftest import BaseCurrency
from tests.test_copilot_parity_a import (
    WATER,
    _bill,
    _last_month,
    _ledger,
    _month,
    _query,
    the_other_at_half,
)
from tests.test_copilot_parity_b import _card_total, _subscriptions_tab


def _number(figure):
    """A figure (`Money`, a plain number, or None where withheld) as a number (#1849)."""
    return float(figure.amount) if isinstance(figure, Money) else figure



async def _summary(client: AsyncClient, first: str, last: str) -> dict:
    """The dashboard summary for one period: the figures its KPI row prints."""
    response = await client.get(
        "/api/v1/dashboard/summary", params={"from_date": first, "to_date": last}
    )
    assert response.status_code == 200, response.text
    return response.json()


# ── row 1: how this month ends ───────────────────────────────────────────────────────────────────


async def test_row1_how_this_month_ends_is_the_forecast_cards(db_session: AsyncSession, base_currency: BaseCurrency) -> None:
    """The month end the copilot states is the forecast card's (#1398): the payment accounts at the
    end of the month, beside the card's projected income and spending."""
    await _ledger(db_session, base_currency)
    card = await dashboard.get_forecast(db=db_session)
    answer = await assistant.execute_query(
        db_session, _query("forecast_month", _month(0), today_local()), source="test"
    )
    rows = {row.key: _number(row.amount) for row in answer.rows}

    assert _number(card.current_balance) is not None and _number(card.projected_balance) is not None
    assert _number(answer.value) == pytest.approx(_number(card.projected_balance), abs=0.01)
    assert rows["proj_income"] == pytest.approx(_number(card.projected_income), abs=0.01)
    assert rows["proj_expenses"] == pytest.approx(_number(card.projected_expenses), abs=0.01)


# ── row 6: the biggest shop in a category ────────────────────────────────────────────────────────


async def test_row6_the_biggest_shop_in_a_category_is_the_first_slice_of_its_breakdown(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """`largest_merchant_in_category` reads the rows the breakdown's pie reads: the report's shops
    inside the category's branch. It grouped the rows filed on the one category, over the payment
    accounts, with a case-folding of its own, so Markt Oost, paid under the subcategory, was no
    Boodschappen shop at all."""
    await _ledger(db_session, base_currency)
    first, last = _last_month()
    slices = await assistant.spend_breakdown(
        db_session, category="Boodschappen", date_from=first, date_to=last
    )
    answer = await assistant.execute_query(
        db_session, _query("largest_merchant_in_category", first, last, "Boodschappen"),
        source="test",
    )

    assert [(row.label, row.amount) for row in answer.rows] == [
        (item["label"], item["value"]) for item in slices
    ][:5]
    assert [_number(row.amount) for row in answer.rows] == [100.0, 60.0]


# ── row 9: subscriptions ─────────────────────────────────────────────────────────────────────────


async def test_row9_the_subscription_answers_are_the_cards_tab(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """The reader moved the water company's direct debit to Subscriptions: the card files it there,
    and so do the copilot's total, count, superlative and `recurring` tool."""
    await _ledger(db_session, base_currency)
    today = today_local()
    tab = await _subscriptions_tab(client)
    total = await assistant.execute_query(
        db_session, _query("subscriptions_total", today, today), source="test"
    )
    count = await assistant.execute_query(
        db_session, _query("recurring_count", today, today), source="test"
    )
    biggest = await assistant.execute_query(
        db_session, _query("biggest_subscription", today, today), source="test"
    )
    listed = exact_figures.json_numbers(await assistant_agent._recurring_list(db_session, today))

    assert WATER in {item["key_value"] for item in tab}, "the reader's choice files it here"
    assert _number(total.value) == pytest.approx(_card_total(tab))
    assert count.value == len(tab)
    assert _number(biggest.value) == pytest.approx(max(item["monthly_equivalent"] for item in tab))
    assert listed["total_monthly_subscriptions"] == pytest.approx(_card_total(tab))


# ── row 10: my balance, the accounts ─────────────────────────────────────────────────────────────


async def test_row10_my_balance_and_the_account_list_are_the_dashboards(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """With no account named, "my balance" and the total under the list are the Safe-to-spend
    buffer, and the list is GET /accounts: the hidden account is not on it, the mortgage is."""
    await _ledger(db_session, base_currency)
    today = today_local()
    card = (await client.get("/api/v1/dashboard/safe-to-spend")).json()
    listed = (await client.get("/api/v1/accounts")).json()
    balance = await assistant.execute_query(
        db_session, _query("account_balance", _month(0), today), source="test"
    )
    accounts = await assistant.execute_query(
        db_session, _query("account_list", _month(0), today), source="test"
    )

    assert _number(balance.value) == pytest.approx(card["buffer"])
    assert _number(accounts.value) == pytest.approx(card["buffer"])
    assert {row.label for row in accounts.rows} == {account["name"] for account in listed}
    assert "Hidden 1453" not in {row.label for row in accounts.rows}


# ── row 11: the wealth composition ───────────────────────────────────────────────────────────────


async def test_row11_the_wealth_composition_is_the_dashboards_net_worth(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """The `holdings` tool is the balance statement, whose total is the summary's net worth, with
    the linked mortgage on the liability side."""
    await _ledger(db_session, base_currency)
    today = today_local()
    summary = await _summary(client, _month(0).isoformat(), today.isoformat())
    holdings = exact_figures.json_numbers(await assistant_agent._holdings(db_session, today))
    liabilities = {line["label"]: line["value"] for line in holdings["liabilities"]}

    assert holdings["net_worth"] == pytest.approx(summary["net_worth"])
    assert holdings["total_assets"] - holdings["total_liabilities"] == pytest.approx(
        summary["net_worth"]
    )
    assert liabilities["Loan accounts"] == pytest.approx(150000.0), "the mortgage is a debt"


# ── row 12: time to a goal ───────────────────────────────────────────────────────────────────────


async def test_row12_time_to_a_goal_without_a_pace_is_not_known(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """Nothing reached the savings account in the last six months, so the goal card measures no
    pace and cannot tell when the goal is reached. The copilot does not know either: no time, and
    no currency to blame, so the chat says it cannot tell yet (the owner's decision of 25 September
    2026)."""
    await _ledger(db_session, base_currency)
    (goal,) = (await client.get("/api/v1/dashboard/savings-goals")).json()
    answer = await assistant.execute_query(
        db_session, _query("time_to_goal", _month(0), today_local()), source="test"
    )
    rows = {row.key: _number(row.amount) for row in answer.rows}

    assert goal["recent_monthly_rate"] is None
    assert rows["remaining"] == pytest.approx(goal["goal"] - goal["current_balance"])
    assert rows["monthly_savings"] is None
    assert answer.value is None
    assert answer.unconvertible_currencies == []


# ── row 13: the net-worth change ─────────────────────────────────────────────────────────────────


async def test_row13_the_net_worth_change_carries_the_date_of_its_base(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """Three months back lies before the first snapshot, so the base is calculated for that day
    (#1559): dated the day asked for, in the summary and the copilot alike. Nothing on this ledger
    is known that far back, so neither states a change."""
    await _ledger(db_session, base_currency)
    today = today_local()
    summary = await _summary(
        client, (_month(3) + timedelta(days=1)).isoformat(), today.isoformat()
    )
    answer = await assistant.execute_query(
        db_session, _query("net_worth_trend", _month(0), today), source="test"
    )

    assert summary["net_worth_delta_since"] == _month(3).isoformat()
    # An account of this ledger has its first booking inside the three months: it entered the
    # series there, and the card marks the period as an entry (#1559).
    assert summary["entry_in_period"] is True
    # A booking in another currency ends an account's walk (#1559): the payment account's dollars
    # of last month leave it unknown on the base day, and no other account is known that early.
    # A base without a figure gives no change, on the card as in the copilot.
    assert summary["net_worth_delta_month"] is None
    assert answer.value is None
    assert answer.as_of is None, "the base is the day asked for, so there is no other date to name"


# ── row 14: the largest one-offs ─────────────────────────────────────────────────────────────────


async def test_row14_the_largest_one_off_is_the_biggest_expense(db_session: AsyncSession, base_currency: BaseCurrency) -> None:
    """The explanation's one-offs are ranked in EUR the way `biggest_expense` is."""
    await _ledger(db_session, base_currency)
    first, last = _last_month()
    explanation = await assistant.build_spending_explanation(
        db_session, date_from=first, date_to=last,
        filters=await assistant._cashflow_filters(db_session),
        conversion=await exact_figures.conversion(db_session),
    )
    explanation = exact_figures.json_numbers(explanation)
    biggest = await assistant.execute_query(
        db_session, _query("biggest_expense", first, last), source="test"
    )

    assert explanation["one_offs"] is not None
    assert explanation["one_offs"][0]["label"] == biggest.entity
    assert explanation["one_offs"][0]["amount"] == pytest.approx(_number(biggest.value))


# ── row 15: price creep ──────────────────────────────────────────────────────────────────────────


async def test_row15_price_creep_is_the_cards_year_over_year(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """The water company went from 30.00 to 34.00 a month: the insight states the two figures the
    subscriptions card shows for it, a month now and a month a year ago."""
    await _ledger(db_session, base_currency)
    items = (await client.get("/api/v1/dashboard/recurring")).json()
    card = next(item for item in items if item["key_value"] == WATER)
    found = await insights.detect_insights(db_session, reference=today_local(), limit=12)
    creep = next(item for item in found if item.id == f"price_creep:iban:{WATER}")

    assert card["monthly_equivalent_year_ago"] is not None
    assert creep.evidence["new_amount"] == pytest.approx(round(card["monthly_equivalent"], 2))
    assert creep.evidence["old_amount"] == pytest.approx(
        round(card["monthly_equivalent_year_ago"], 2)
    )


# ── row 16: a withheld figure ────────────────────────────────────────────────────────────────────


async def test_row16_the_currency_named_beside_a_withheld_figure_is_the_dashboards(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """What was paid to the travel agent cannot be converted: the answer is withheld and names the
    currency the summary names."""
    await _ledger(db_session, base_currency)
    today = today_local()
    summary = await _summary(client, _month(0).isoformat(), today.isoformat())
    answer = await assistant.execute_query(
        db_session, _query("spend_at_merchant", date(2000, 1, 1), today, "Reisbureau West"),
        source="test",
    )

    assert answer.value is None
    assert answer.unconvertible_currencies == summary["fx_estimate_currencies"] == ["GBP"]


# ── row 17: a listed transaction ─────────────────────────────────────────────────────────────────


async def test_row17_a_listed_transaction_carries_its_currency(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """The `transactions` tool sends the barber's own currency as the transaction endpoint lists it."""
    await _ledger(db_session, base_currency)
    day = _month(2).replace(day=15).isoformat()
    (row,) = exact_figures.json_numbers(await assistant_agent._recent_transactions(db_session, merchant="Kapper Zwart"))
    items = (
        await client.get("/api/v1/transactions", params={"from_date": day, "to_date": day})
    ).json()["items"]
    listed = next(item for item in items if item["id"] == "barber")

    assert (row["amount"], row["currency"]) == (listed["amount"], listed["currency"])
    assert (row["amount"], row["currency"]) == (-40.0, the_other_at_half(base_currency)[0])


# ── row 18: "this month" ─────────────────────────────────────────────────────────────────────────


@time_machine.travel("2026-09-10 12:00:00", tick=False)
async def test_row18_this_month_is_the_calendar_month_in_the_brief_and_digest_too(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, base_currency: BaseCurrency
) -> None:
    """With the salary cycle on, "this month" is still the calendar month the dashboard opens on
    (#1579): in an answer, in the brief the agent reads before every question and in the monthly
    digest. All three read the salary period the selector offers first, which on 10 September began
    on 25 August and held August's salary."""
    settings = get_settings()
    monkeypatch.setattr(settings, "SALARY_CYCLE_ENABLED", True)
    monkeypatch.setattr(settings, "SALARY_DAY_AUTO", False)
    monkeypatch.setattr(settings, "SALARY_DAY", 25)
    await _ledger(db_session, base_currency)
    today = today_local()
    first = _month(0)
    salary = (
        await client.get("/api/v1/dashboard/salary-periods", params={"count": 2})
    ).json()[0]
    now = await _summary(client, first.isoformat(), today.isoformat())
    before = await _summary(client, _month(1).isoformat(), (first - timedelta(days=1)).isoformat())
    income = await assistant.execute_query(
        db_session,
        AssistantQuery(
            intent="income_total", period_label="this_month", date_from=first, date_to=today
        ),
        source="test",
    )
    brief = await assistant_agent._recent_brief(db_session, today, share_transactions=False)
    digest = await copilot_digest.build_digest(db_session, period="month")

    assert salary["from_date"] < first.isoformat(), "the salary period does not reach into August"
    assert (income.date_from, income.date_to) == (first, today)
    assert _number(income.value) == pytest.approx(now["total_income_month"])
    assert (
        f"this month so far (partial, since {first.isoformat()}): income {sign_of(base_currency)}"
        f"{now['total_income_month']:,.0f}, spending {sign_of(base_currency)}{now['total_expenses_month']:,.0f}"
    ) in brief
    assert (digest.facts["from"], digest.facts["to"]) == (first.isoformat(), today.isoformat())
    assert digest.facts["income"] == pytest.approx(now["total_income_month"])
    assert digest.facts["expenses"] == pytest.approx(now["total_expenses_month"])
    assert digest.facts["prev_expenses"] == pytest.approx(before["total_expenses_month"])


# ── row 19: setting a budget ─────────────────────────────────────────────────────────────────────


async def test_row19_a_budget_the_copilot_sets_reaches_the_board_as_the_dialogs_does(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """The copilot sets Boodschappen and the dialog sets Auto & Transport, both to 350, after the
    month held them at 400 and 200: the board carries both new amounts."""
    await _ledger(db_session, base_currency)
    # THE MONTH HOLDS A ROW FOR EACH, as its recording or an older read left one. A GET writes none
    # since #1643, and without the rows both would read the new plan however it was set, so this
    # would measure nothing.
    await record_month_plan(db_session, month_key_for_date(today_local()))
    await db_session.commit()
    before = (await client.get("/api/v1/budgets/envelopes")).json()
    budgeted = {item["category_id"]: item["budgeted_amount"] for item in before["items"]}
    assert budgeted["cat_groceries"] == pytest.approx(400.0)
    assert budgeted["cat_transport"] == pytest.approx(200.0)

    ok, message = await assistant_agent.execute_action(
        db_session, "set_category_budget", {"category": "Boodschappen", "monthly_amount": 350}
    )
    response = await client.patch("/api/v1/categories/cat_transport", json={"monthly_budget": 350})
    after = (await client.get("/api/v1/budgets/envelopes")).json()
    budgeted = {item["category_id"]: item["budgeted_amount"] for item in after["items"]}

    assert ok, message
    assert response.status_code == 200, response.text
    assert budgeted["cat_groceries"] == pytest.approx(budgeted["cat_transport"])
    assert budgeted["cat_groceries"] == pytest.approx(350.0)


# ── row 20: the buffer chip ──────────────────────────────────────────────────────────────────────


async def test_row20_the_buffer_chip_is_the_cards_buffer_and_asks_its_question(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _ledger(db_session, base_currency)
    today = today_local()
    card = await dashboard.get_safe_to_spend(db=db_session)
    chips = await assistant.dynamic_suggestions(db_session, today)
    chip = next(c for c in chips if c.intent == "safe_to_spend")
    parsed = await assistant.parse_question_local(db_session, chip.example, today=today)

    assert _number(card.buffer) is not None
    assert chip.params is not None and chip.params["amount"] == pytest.approx(round(_number(card.buffer), 2))
    assert parsed is not None and parsed.intent == chip.intent


# ── a recurring cost without a rate ──────────────────────────────────────────────────────────────


async def test_a_recurring_cost_without_a_rate_is_withheld_not_raised(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, base_currency: BaseCurrency
) -> None:
    """A recurring charge nobody could convert is not zero: the total of the recurring costs and a
    question about that charge answer without a figure and name the currency. `float(None)` raised
    on it, and the copilot answered nothing at all."""
    await _ledger(db_session, base_currency)
    today = today_local()
    charge = _bill(
        "Streaming UK", average=None, last=None, due=today + timedelta(days=5), currency="GBP"
    )

    async def detected(*_args: object, **_kwargs: object) -> list[RecurringExpenseGroup]:
        return [charge]

    monkeypatch.setattr(recurring_expenses, "detect_recurring_expenses", detected)
    total = await assistant.execute_query(
        db_session, _query("recurring_cost", today, today), source="test"
    )
    named = await assistant.execute_query(
        db_session, _query("recurring_cost", today, today, "Streaming UK"), source="test"
    )

    assert total.value is None and "GBP" in total.unconvertible_currencies
    assert named.value is None and "GBP" in named.unconvertible_currencies


# ── the chart's months ───────────────────────────────────────────────────────────────────────────


async def test_the_chart_months_are_the_period_totals(db_session: AsyncSession, base_currency: BaseCurrency) -> None:
    """The chart's months fold through `money_agg.grouped_in_base`, as the Safe-to-spend card's burn
    does, and each is the figure the copilot states for that month on its own. The numbers were the
    same before, from a second implementation; `test_copilot_calls_the_services.py` refuses that."""
    await _ledger(db_session, base_currency)
    filters = await assistant._cashflow_filters(db_session)
    conversion = await exact_figures.conversion(db_session)
    for intent in ("income_total", "expense_total", "cashflow"):
        series = dict(await assistant.build_monthly_series(
            db_session, intent=intent, entity=None, date_from=_month(3),
            date_to=_month(0) - timedelta(days=1), filters=filters, conversion=conversion,
        ))
        for back in (1, 2, 3):
            month = await assistant.execute_query(
                db_session, _query(intent, _month(back), _month(back - 1) - timedelta(days=1)),
                source="test",
            )
            assert _number(series[_month(back).strftime("%Y-%m")]) == pytest.approx(_number(month.value), abs=0.01), (
                intent
            )
