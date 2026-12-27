from __future__ import annotations

import json
from datetime import date, datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money, from_float
from app.models.account import Account
from app.models.category import Category
from app.models.investment import Investment
from app.models.manual_asset import ManualAsset
from app.models.notification_channel import NotificationChannel
from app.models.transaction import Transaction

_TODAY = date(2026, 6, 20)
# A test that reads June's budget travels to _TODAY as well: a recorded past month without its
# envelope row assigns 0, never the standing plan (#2260).


def _pin_today(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.services.assistant.today_local", lambda: _TODAY)
    # The cloud agent path resolves periods via its own today_local binding
    # (assistant_agent.py); without pinning it too, "this_month" drifts to the
    # real current month and chat tool tests return empty results.
    monkeypatch.setattr("app.services.assistant_agent.today_local", lambda: _TODAY)
    monkeypatch.setattr(
        "app.api.v1.endpoints._dashboard_helpers.today_local", lambda: _TODAY
    )


def _exact(monthly: float) -> SimpleNamespace:
    """A fake group's exact figures, as `recurring_expenses` hands them on (#1849)."""
    return SimpleNamespace(monthly_equivalent=from_float(monthly, "EUR"))

async def _seed(db_session: AsyncSession) -> None:
    db_session.add(
        Account(
            id="acc_a",
            iban="NL91TESTASSIST0001",
            name="Main",
            balance=2500.0,
            currency="EUR",
            is_active=True,
            is_manual=False,
            is_own_account=True,
            savings_goal=5000.0,
        )
    )
    db_session.add_all(
        [
            Category(id="cat_asst_groceries", name="Groceries", monthly_budget=200.0),
            Category(id="cat_asst_transport", name="Transport"),
        ]
    )
    await db_session.flush()

    def txn(tid: str, day: date, amount: float, cat: str | None, name: str) -> Transaction:
        return Transaction(
            id=tid,
            account_id="acc_a",
            booking_date=day,
            value_date=day,
            amount=amount,
            currency="EUR",
            category_id=cat,
            counterparty_name=name,
            is_internal_transfer=False,
        )

    db_session.add_all(
        [
            txn("t1", date(2026, 6, 3), -100.0, "cat_asst_groceries", "Albert Heijn"),
            txn("t2", date(2026, 6, 10), -50.0, "cat_asst_groceries", "Albert Heijn"),
            txn("t3", date(2026, 6, 12), -30.0, "cat_asst_transport", "NS"),
            txn("t4", date(2026, 6, 5), 2000.0, None, "Employer"),
            txn("t5", date(2026, 5, 8), -80.0, "cat_asst_groceries", "Albert Heijn"),
        ]
    )
    await db_session.commit()


async def _reach_all_of_may(db_session: AsyncSession) -> None:
    """A row on 30 April, so the ledger reaches the whole of May: the compare tool refuses a period
    before the cashflow's first whole month (#2108)."""
    db_session.add(Transaction(
        id="t0", account_id="acc_a", booking_date=date(2026, 4, 30), value_date=date(2026, 4, 30),
        amount=-10.0, currency="EUR", category_id=None, counterparty_name="Earlier shop",
        is_internal_transfer=False,
    ))
    await db_session.commit()


async def _ask(client: AsyncClient, question: str, locale: str = "en") -> dict:
    resp = await client.post(
        "/api/v1/assistant/ask", json={"question": question, "locale": locale}
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


@pytest.mark.asyncio
async def test_assistant_spend_by_category(client, db_session, monkeypatch):
    _pin_today(monkeypatch)
    await _seed(db_session)
    a = await _ask(client, "How much did I spend on groceries this month?")
    assert a["understood"] is True
    assert a["intent"] == "spend_by_category"
    assert a["value"] == pytest.approx(150.0)
    assert a["source"] == "local"


@pytest.mark.asyncio
async def test_assistant_spend_last_month(client, db_session, monkeypatch):
    _pin_today(monkeypatch)
    await _seed(db_session)
    a = await _ask(client, "How much did I spend on groceries last month?")
    assert a["period_label"] == "last_month"
    assert a["value"] == pytest.approx(80.0)


@pytest.mark.asyncio
async def test_assistant_top_categories_and_merchants(client, db_session, monkeypatch):
    _pin_today(monkeypatch)
    await _seed(db_session)
    cats = await _ask(client, "Where did my money go this month?")
    assert cats["intent"] == "top_categories"
    assert cats["rows"][0]["label"] == "Groceries"
    assert cats["rows"][0]["amount"] == pytest.approx(150.0)

    merch = await _ask(client, "Who did I pay the most this month?")
    assert merch["intent"] == "top_merchants"
    assert merch["rows"][0]["label"] == "Albert Heijn"
    assert merch["rows"][0]["amount"] == pytest.approx(150.0)


@pytest.mark.asyncio
async def test_assistant_income_cashflow_networth(client, db_session, monkeypatch):
    _pin_today(monkeypatch)
    await _seed(db_session)
    assert (await _ask(client, "How much did I earn this month?"))["value"] == pytest.approx(2000.0)
    assert (await _ask(client, "How much did I save this month?"))["value"] == pytest.approx(1820.0)
    nw = await _ask(client, "What is my net worth?")
    assert nw["intent"] == "net_worth"
    assert nw["value"] == pytest.approx(2500.0)


@pytest.mark.asyncio
async def test_assistant_biggest_expense_and_merchant(client, db_session, monkeypatch):
    _pin_today(monkeypatch)
    await _seed(db_session)
    big = await _ask(client, "What was my biggest expense this month?")
    assert big["intent"] == "biggest_expense"
    assert big["value"] == pytest.approx(100.0)
    assert big["entity"] == "Albert Heijn"

    at = await _ask(client, "How much did I spend at Albert Heijn this month?")
    assert at["intent"] == "spend_at_merchant"
    assert at["value"] == pytest.approx(150.0)


@pytest.mark.asyncio
async def test_assistant_local_is_english_only(client, db_session, monkeypatch):
    _pin_today(monkeypatch)
    await _seed(db_session)
    monkeypatch.setattr("app.services.llm_providers.active_config", lambda: None)
    # Local parser is English-only by design; non-English goes to the cloud copilot.
    a = await _ask(client, "Hoeveel heb ik vorige maand verdiend?", locale="nl")
    assert a["understood"] is False
    # English still works regardless of the requested UI locale.
    nw = await _ask(client, "What is my net worth?", locale="nl")
    assert nw["intent"] == "net_worth"
    assert nw["value"] == pytest.approx(2500.0)


@pytest.mark.asyncio
async def test_assistant_concept_synonym_matches_dutch_category(client, db_session, monkeypatch):
    _pin_today(monkeypatch)
    await _seed(db_session)
    # Add a Dutch-named category with spending; an English question must still find it.
    db_session.add(Category(id="cat_huur", name="Huur"))
    await db_session.flush()
    db_session.add(Transaction(
        id="t_rent", account_id="acc_a", booking_date=date(2026, 6, 1), value_date=date(2026, 6, 1),
        amount=-1200.0, currency="EUR", category_id="cat_huur", counterparty_name="Landlord",
        is_internal_transfer=False,
    ))
    await db_session.commit()

    a = await _ask(client, "How much did I spend on rent this month?")
    assert a["intent"] == "spend_by_category"
    assert a["entity"] == "Huur"
    assert a["value"] == pytest.approx(1200.0)


@pytest.mark.asyncio
async def test_assistant_no_misleading_total(client, db_session, monkeypatch):
    _pin_today(monkeypatch)
    await _seed(db_session)
    # An entity we don't have must NOT fall back to the month total.
    a = await _ask(client, "How much did I spend on yachts last month?")
    assert a["understood"] is False


@pytest.mark.asyncio
async def test_assistant_new_intents(client, db_session, monkeypatch):
    _pin_today(monkeypatch)
    await _seed(db_session)
    count = await _ask(client, "How many transactions did I make this month?")
    assert count["intent"] == "transaction_count"
    assert count["value"] == pytest.approx(4.0)

    inc = await _ask(client, "What was my biggest income this month?")
    assert inc["intent"] == "biggest_income"
    assert inc["value"] == pytest.approx(2000.0)

    bal = await _ask(client, "What is my account balance?")
    assert bal["intent"] == "account_balance"
    assert bal["value"] == pytest.approx(2500.0)


@pytest.mark.asyncio
async def test_assistant_financial_health(client, db_session, monkeypatch):
    _pin_today(monkeypatch)
    await _seed(db_session)
    a = await _ask(client, "How am I doing financially?")
    assert a["intent"] == "financial_health"
    # The board's own score (#1453): its total is the headline, its four parts are the rows.
    from app.api.v1.endpoints.dashboard import get_financial_health

    board = await get_financial_health(from_date=date(2026, 6, 1), to_date=_TODAY, db=db_session)
    assert a["value"] == (None if board.total is None else float(board.total))
    assert a["entity"] == board.grade
    assert [r["key"] for r in a["rows"]] == [
        "health_score", "health_goals", "health_budget", "health_networth", "health_fixed_costs",
    ]


@time_machine.travel("2026-06-20 12:00:00", tick=False)
@pytest.mark.asyncio
async def test_assistant_savings_rate_and_budget(client, db_session, monkeypatch):
    _pin_today(monkeypatch)
    await _seed(db_session)
    sr = await _ask(client, "What is my savings rate this month?")
    assert sr["intent"] == "savings_rate"
    assert sr["value"] == pytest.approx(91.0)  # (2000-180)/2000*100

    bs = await _ask(client, "Am I over budget this month?")
    assert bs["intent"] == "budget_status"
    # Groceries: 150 spent of 200 budget = 75%
    groceries = next(r for r in bs["rows"] if r["label"] == "Groceries")
    assert groceries["amount"] == pytest.approx(75.0)
    assert groceries["unit"] == "percent"


@pytest.mark.asyncio
async def test_assistant_forecast_month(client, db_session, monkeypatch):
    _pin_today(monkeypatch)
    await _seed(db_session)
    fc = await _ask(client, "How will this month end?")
    assert fc["intent"] == "forecast_month"
    assert {r["key"] for r in fc["rows"]} == {"proj_income", "proj_expenses"}


@pytest.mark.asyncio
async def test_assistant_forecast_month_is_the_cards_forecast(client, db_session, monkeypatch):
    """"How will this month end?" answers with the forecast card's figures (#1398).

    A salary next to a one-off inflow (a sale in April, a refund this month), filed outside the
    income categories. The copilot used to count both as income and average its own baseline over
    them, so its expected income and its month-end figure differed from the card's.
    """
    from app.core.config import get_settings

    _pin_today(monkeypatch)
    # The card's route reads its own `today_local`; unpinned, it would forecast the real month.
    monkeypatch.setattr("app.api.v1.endpoints.dashboard.today_local", lambda: _TODAY)
    # Named rather than auto-detected, so the one-off stays out of income however detection reads a category.
    monkeypatch.setattr(get_settings(), "FORECAST_INCOME_CATEGORY_IDS", "cat_fc_salary")
    db_session.add(
        Account(
            id="acc_fc",
            iban="NL91TESTASSIST0002",
            name="Main",
            balance=3000.0,
            currency="EUR",
            is_active=True,
            is_manual=False,
        )
    )
    db_session.add_all(
        [
            Category(id="cat_fc_salary", name="Salary"),
            Category(id="cat_fc_sales", name="Marketplace"),
        ]
    )
    await db_session.flush()

    def txn(tid: str, day: date, amount: float, cat: str | None, name: str) -> Transaction:
        return Transaction(
            id=tid,
            account_id="acc_fc",
            booking_date=day,
            value_date=day,
            amount=amount,
            currency="EUR",
            category_id=cat,
            counterparty_name=name,
            is_internal_transfer=False,
        )

    rows = []
    for month in range(1, 6):
        rows.append(txn(f"fc_salary_{month}", date(2026, month, 1), 3000.0, "cat_fc_salary", "Employer"))
        rows.append(txn(f"fc_shop_{month}", date(2026, month, 10), -1800.0, None, f"Shop {month}"))
    rows += [
        txn("fc_sale_april", date(2026, 4, 15), 900.0, "cat_fc_sales", "Marketplace buyer"),
        txn("fc_salary_6", date(2026, 6, 1), 3000.0, "cat_fc_salary", "Employer"),
        txn("fc_shop_6", date(2026, 6, 5), -600.0, None, "Shop 6"),
        txn("fc_refund_june", date(2026, 6, 12), 400.0, "cat_fc_sales", "Marketplace buyer"),
    ]
    db_session.add_all(rows)
    await db_session.commit()

    card = (await client.get("/api/v1/dashboard/forecast")).json()
    fc = await _ask(client, "How will this month end?")

    assert fc["intent"] == "forecast_month"
    # The balance leg is what gets compared, not a null on both sides.
    assert card["projected_balance"] is not None
    amounts = {r["key"]: r["amount"] for r in fc["rows"]}
    assert amounts["proj_income"] == pytest.approx(card["projected_income"], abs=0.01)
    # Pinned as well as compared: both sides now come out of one function, so parity alone cannot
    # see a shared defect. The sale and the refund are not income: the salary alone is.
    assert amounts["proj_income"] == pytest.approx(3000.0, abs=0.01)
    assert amounts["proj_expenses"] == pytest.approx(card["projected_expenses"], abs=0.01)
    assert fc["value"] == pytest.approx(card["projected_balance"], abs=0.01)


@pytest.mark.asyncio
async def test_assistant_forecast_month_falls_back_to_net_worth_like_the_card(client, db_session, monkeypatch):
    """With the buffer failing, the card answers projected net worth, and so does the copilot (#1398)."""
    _pin_today(monkeypatch)
    monkeypatch.setattr("app.api.v1.endpoints.dashboard.today_local", lambda: _TODAY)
    await _seed(db_session)

    async def _broken_buffer(*_args, **_kwargs):  # noqa: ANN002, ANN003 — a stand-in that takes whatever the real one takes
        raise RuntimeError("buffer unavailable")

    # The forecast reads the buffer's exact figure (#1849).
    monkeypatch.setattr("app.services.buffer.compute_buffer_in_base", _broken_buffer)

    card = (await client.get("/api/v1/dashboard/forecast")).json()
    fc = await _ask(client, "How will this month end?")

    assert card["projected_balance"] is None
    assert card["projected_net_worth"] is not None
    assert fc["value"] == pytest.approx(card["projected_net_worth"], abs=0.01)


@pytest.mark.asyncio
async def test_assistant_recurring_cost(client, db_session, monkeypatch):
    _pin_today(monkeypatch)
    await _seed(db_session)

    async def _fake_recurring(_session, *, reference=None, lookback_days=400, active_only=False):  # noqa: ANN001
        return [
            SimpleNamespace(
                label="Groceries",
                category_name="Groceries",
                monthly_equivalent=-50.0,
                figures=_exact(-50.0),
            )
        ]

    monkeypatch.setattr(
        "app.services.recurring_expenses.detect_recurring_expenses", _fake_recurring
    )
    a = await _ask(client, "How much does my Groceries cost?")
    assert a["intent"] == "recurring_cost"
    assert a["value"] == pytest.approx(50.0)


@pytest.mark.asyncio
async def test_assistant_fuzzy_entity_typo(client, db_session, monkeypatch):
    _pin_today(monkeypatch)
    await _seed(db_session)
    # "Grocries" (typo) should still resolve to the Groceries category.
    a = await _ask(client, "How much did I spend on grocries this month?")
    assert a["intent"] == "spend_by_category"
    assert a["value"] == pytest.approx(150.0)


@pytest.mark.asyncio
async def test_assistant_last_payment(client, db_session, monkeypatch):
    _pin_today(monkeypatch)
    await _seed(db_session)
    a = await _ask(client, "When did I last pay Albert Heijn?")
    assert a["intent"] == "last_payment"
    assert a["entity"] == "Albert Heijn"
    assert a["value"] == pytest.approx(50.0)  # most recent AH payment (Jun 10)
    assert a["date_from"] == "2026-06-10"


@pytest.mark.asyncio
async def test_assistant_compare_spending(client, db_session, monkeypatch):
    _pin_today(monkeypatch)
    await _seed(db_session)
    a = await _ask(client, "Am I spending more than before?")
    assert a["intent"] == "compare_spending"
    current = next(r for r in a["rows"] if r["key"] == "current_spend")
    assert current["amount"] == pytest.approx(180.0)


@pytest.mark.asyncio
async def test_assistant_safe_to_spend(client, db_session, monkeypatch):
    _pin_today(monkeypatch)
    await _seed(db_session)

    async def _none(_s, *, reference=None, lookback_days=400, active_only=False, loan_payments=False):  # noqa: ANN001
        return []

    monkeypatch.setattr("app.services.recurring_expenses.detect_recurring_expenses", _none)
    a = await _ask(client, "How much can I safely spend?")
    assert a["intent"] == "safe_to_spend"
    assert a["value"] == pytest.approx(2500.0)  # buffer, no upcoming bills


@pytest.mark.asyncio
async def test_assistant_save_tips(client, db_session, monkeypatch):
    _pin_today(monkeypatch)
    await _seed(db_session)

    async def _subs(_s, *, reference=None, lookback_days=400, active_only=False):  # noqa: ANN001
        return [SimpleNamespace(label="Netflix", is_subscription=True, monthly_equivalent=-15.99, figures=_exact(-15.99))]

    monkeypatch.setattr("app.services.recurring_expenses.detect_recurring_expenses", _subs)
    a = await _ask(client, "Where can I save money?")
    assert a["intent"] == "save_tips"
    labels = {r["label"] for r in a["rows"]}
    assert "Netflix" in labels


@pytest.mark.asyncio
async def test_assistant_month_summary_and_sources(client, db_session, monkeypatch):
    _pin_today(monkeypatch)
    await _seed(db_session)
    ms = await _ask(client, "Summarize my month")
    assert ms["intent"] == "month_summary"
    assert ms["value"] == pytest.approx(1820.0)
    assert {"income", "expenses", "net"} <= {r["key"] for r in ms["rows"] if r["key"]}

    src = await _ask(client, "What are my income sources?")
    assert src["intent"] == "income_sources"
    assert src["rows"][0]["label"] == "Employer"
    assert src["rows"][0]["amount"] == pytest.approx(2000.0)


@pytest.mark.asyncio
async def test_income_sources_are_the_income_cards_rows(client, db_session, monkeypatch):
    """The copilot's income sources are the dashboard card's rows (#1453). It folded two spellings of
    one employer ("BOSWORX BV", "BosworX BV") on its own; the card keeps them as two sources, and
    folding them is the card's decision rather than a second version in the copilot."""
    _pin_today(monkeypatch)
    db_session.add(
        Account(id="acc_merge", iban="NL00MERGE0000001", name="Main", balance=0.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True)
    )
    await db_session.flush()

    def inc(tid: str, day: date, amount: float, name: str) -> Transaction:
        return Transaction(id=tid, account_id="acc_merge", booking_date=day, value_date=day,
                           amount=amount, currency="EUR", counterparty_name=name,
                           is_internal_transfer=False)

    db_session.add_all([
        inc("mv1", date(2026, 6, 2), 1500.0, "BOSWORX BV"),
        inc("mv2", date(2026, 6, 9), 2500.0, "BosworX BV"),
    ])
    await db_session.commit()

    src = await _ask(client, "What are my income sources?")
    assert src["intent"] == "income_sources"
    from app.api.v1.endpoints.dashboard_trends import income_sources_in_base

    card = await income_sources_in_base(
        from_date=date(2026, 6, 1), to_date=_TODAY, limit=1000, db=db_session
    )
    assert [(r["label"], r["amount"]) for r in src["rows"]] == [
        (s.name, None if s.total is None else float(s.total.amount)) for s in card
    ][:5]
    assert [r["label"] for r in src["rows"]] == ["BosworX BV", "BOSWORX BV"]


@pytest.mark.asyncio
async def test_category_spend_variation_ranks_volatile_first(db_session: AsyncSession) -> None:
    """'Which category varies most' is answered from data: a category that lurches between €0 and
    a big month ranks above a steady one — so the copilot stops guessing the wrong category."""
    from app.services import exact_figures
    from app.services.assistant import _cashflow_filters, category_spend_variation

    db_session.add(
        Account(id="acc_var", iban="NL00VAR0000000001", name="Main", balance=0.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True)
    )
    db_session.add_all([Category(id="cat_steady", name="Steady"), Category(id="cat_swing", name="Swing")])
    await db_session.flush()

    def tx(tid: str, month: int, amount: float, cat: str) -> Transaction:
        return Transaction(id=tid, account_id="acc_var", booking_date=date(2026, month, 5),
                           value_date=date(2026, month, 5), amount=amount, currency="EUR",
                           category_id=cat, is_internal_transfer=False)

    db_session.add_all([
        tx("st1", 1, -500.0, "cat_steady"), tx("st2", 2, -500.0, "cat_steady"),
        tx("st3", 3, -500.0, "cat_steady"), tx("st4", 4, -500.0, "cat_steady"),
        tx("sw1", 1, -10.0, "cat_swing"), tx("sw2", 4, -2000.0, "cat_swing"),  # €10 then a €2000 month
    ])
    await db_session.commit()

    res = await category_spend_variation(
        db_session, date_from=date(2026, 1, 1), date_to=date(2026, 4, 30),
        filters=await _cashflow_filters(db_session), conversion=await exact_figures.conversion(db_session),
    )
    assert [r["category"] for r in res][0] == "Swing"  # the volatile category ranks first
    swing = next(r for r in res if r["category"] == "Swing")
    assert swing["max"] == Money(Decimal(2000), "EUR") and swing["min"] == Money(Decimal(0), "EUR")
    assert next(r for r in res if r["category"] == "Steady")["std"] == Money(Decimal(0), "EUR")


@pytest.mark.asyncio
async def test_spend_breakdown_is_the_reports_merchant_rows(db_session: AsyncSession) -> None:
    """A per-merchant breakdown is the report's top-merchants rows inside the category, named as the
    dashboard names a merchant (#1453). It cleaned and merged names its own way, so the chip built
    from it and the answer to the question that chip asks could name two different shops. The report
    keys a merchant on its cleaned bank label, so 'Picnic BV' and 'Picnic' are two of its rows and two
    slices here; folding them would be the report's decision, not a second one in the copilot."""
    from app.api.v1.endpoints.dashboard import _resolve_merchant_display_maps
    from app.services import exact_figures, report_planner
    from app.services.assistant import spend_breakdown

    db_session.add(
        Account(id="acc_bd", iban="NL00BD00000000001", name="Main", balance=0.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True)
    )
    db_session.add(Category(id="cat_groc", name="Groceries"))
    await db_session.flush()

    def tx(tid: str, amount: float, name: str) -> Transaction:
        return Transaction(id=tid, account_id="acc_bd", booking_date=date(2026, 6, 5),
                           value_date=date(2026, 6, 5), amount=amount, currency="EUR",
                           category_id="cat_groc", counterparty_name=name, is_internal_transfer=False)

    db_session.add_all([tx("b1", -50.0, "Picnic BV"), tx("b2", -30.0, "Picnic"), tx("b3", -20.0, "Jumbo")])
    await db_session.commit()

    res = await spend_breakdown(
        db_session, category="Groceries", date_from=date(2026, 6, 1), date_to=date(2026, 6, 30),
    )
    report = await report_planner._dataset_for_widget(
        db=db_session, datasource_key="top_merchants", from_date=date(2026, 6, 1),
        to_date=date(2026, 6, 30), dimensions=["merchant"], metrics=["amount", "transaction_count"],
        merged_filters={},
    )
    names, _ = await _resolve_merchant_display_maps(db_session, {str(r["merchant"]) for r in report})
    assert [(s["label"], s["value"]) for s in res] == [
        (names[str(r["merchant"])], exact_figures.read(r["amount"], "EUR")) for r in report
    ]
    assert res[0]["value"] == Money(Decimal(50), "EUR")  # largest slice first


@pytest.mark.asyncio
async def test_assistant_average_and_frequency(client, db_session, monkeypatch):
    _pin_today(monkeypatch)
    await _seed(db_session)
    avg = await _ask(client, "What is my average purchase?")
    assert avg["intent"] == "average_transaction"
    assert avg["value"] == pytest.approx(60.0)  # (100+50+30)/3

    freq = await _ask(client, "How often do I pay Albert Heijn?")
    assert freq["intent"] == "payment_frequency"
    assert freq["value"] == pytest.approx(2.0)  # this month


@time_machine.travel("2026-06-20 12:00:00", tick=False)
@pytest.mark.asyncio
async def test_assistant_remaining_budget_and_change(client, db_session, monkeypatch):
    _pin_today(monkeypatch)
    await _seed(db_session)
    # The change is measured against a month the ledger reached whole (#2147).
    await _reach_all_of_may(db_session)
    rb = await _ask(client, "How much budget do I have left for Groceries?")
    assert rb["intent"] == "remaining_budget"
    assert rb["value"] == pytest.approx(50.0)  # 200 - 150

    chg = await _ask(client, "What changed the most?")
    assert chg["intent"] == "biggest_change"
    assert chg["rows"][0]["label"] == "Groceries"
    assert chg["rows"][0]["amount"] == pytest.approx(70.0)  # 150 vs 80


@pytest.mark.asyncio
async def test_assistant_explain_period(client, db_session, monkeypatch):
    """'Why was last month expensive?' resolves to a period breakdown with the
    category movers as rows (deterministic, no cloud LLM)."""
    _pin_today(monkeypatch)
    await _seed(db_session)
    ans = await _ask(client, "Why was last month so expensive?")
    assert ans["understood"] is True
    assert ans["intent"] == "explain_period"
    assert ans["period_label"] == "last_month"
    # May has a single 80 grocery expense; the prior equal-length window is empty,
    # so total spend is 80 and Groceries is the sole mover (+80 vs the prior period).
    assert ans["value"] == pytest.approx(80.0)
    assert ans["txn_count"] == 1
    assert ans["rows"][0]["label"] == "Groceries"
    assert ans["rows"][0]["amount"] == pytest.approx(80.0)


@pytest.mark.asyncio
async def test_assistant_networth_trend_and_goal(client, db_session, monkeypatch):
    _pin_today(monkeypatch)
    await _seed(db_session)
    nwt = await _ask(client, "Is my net worth growing?")
    assert nwt["intent"] == "net_worth_trend"
    # Three months back nothing was known yet — the first booking is in May — so there is no base
    # and no change (#1559). It used to be the whole balance, a change from an invented 0.
    assert nwt["value"] is None

    goal = await _ask(client, "Am I on track for my savings goal?")
    assert goal["intent"] == "goal_progress"
    assert goal["value"] == pytest.approx(50.0)  # 2500 / 5000


@pytest.mark.asyncio
async def test_assistant_period_granularity(client, db_session, monkeypatch):
    _pin_today(monkeypatch)
    await _seed(db_session)
    today = await _ask(client, "How much did I spend today?")
    assert today["intent"] == "expense_total"
    assert today["period_label"] == "today"
    assert today["value"] == pytest.approx(0.0)  # no transactions on Jun 20

    per_day = await _ask(client, "What's my daily spending this month?")
    assert per_day["intent"] == "spending_per_day"
    assert per_day["value"] == pytest.approx(9.0)  # 180 / 20 days


@pytest.mark.asyncio
async def test_assistant_accounts_and_merchants(client, db_session, monkeypatch):
    _pin_today(monkeypatch)
    await _seed(db_session)
    acc = await _ask(client, "List my accounts")
    assert acc["intent"] == "account_list"
    assert acc["rows"][0]["label"] == "Main"
    assert acc["rows"][0]["amount"] == pytest.approx(2500.0)

    mc = await _ask(client, "How many merchants did I pay this month?")
    assert mc["intent"] == "merchant_count"
    assert mc["value"] == pytest.approx(2.0)  # Albert Heijn + NS


@pytest.mark.asyncio
async def test_assistant_category_share_and_first_payment(client, db_session, monkeypatch):
    _pin_today(monkeypatch)
    await _seed(db_session)
    share = await _ask(client, "What percent of my spending is Groceries?")
    assert share["intent"] == "category_share"
    assert share["value"] == pytest.approx(83.3, abs=0.2)  # 150 / 180

    fp = await _ask(client, "When did I first pay Albert Heijn?")
    assert fp["intent"] == "first_payment"
    assert fp["date_from"] == "2026-05-08"

    lm = await _ask(client, "Where do I spend my Groceries?")
    assert lm["intent"] == "largest_merchant_in_category"
    assert lm["rows"][0]["label"] == "Albert Heijn"


@pytest.mark.asyncio
async def test_assistant_subscriptions_and_goal_eta(client, db_session, monkeypatch):
    _pin_today(monkeypatch)
    await _seed(db_session)

    async def _subs(_s, *, reference=None, lookback_days=400, active_only=False):  # noqa: ANN001
        return [
            SimpleNamespace(label="Netflix", is_subscription=True, monthly_equivalent=-15.99, figures=_exact(-15.99)),
            SimpleNamespace(label="Spotify", is_subscription=True, monthly_equivalent=-9.99, figures=_exact(-9.99)),
        ]

    monkeypatch.setattr("app.services.recurring_expenses.detect_recurring_expenses", _subs)
    big = await _ask(client, "What is my most expensive subscription?")
    assert big["intent"] == "biggest_subscription"
    assert big["entity"] == "Netflix"

    cnt = await _ask(client, "How many subscriptions do I have?")
    assert cnt["intent"] == "recurring_count"
    assert cnt["value"] == pytest.approx(2.0)

    eta = await _ask(client, "When will I reach my goal?")
    assert eta["intent"] == "time_to_goal"
    remaining = next(r for r in eta["rows"] if r["key"] == "remaining")
    assert remaining["amount"] == pytest.approx(2500.0)


@pytest.mark.asyncio
async def test_assistant_stopwords_not_matched_as_merchant(client, db_session, monkeypatch):
    _pin_today(monkeypatch)
    await _seed(db_session)
    # A merchant whose name contains the period word "last" must NOT hijack
    # "last month"; and a merchant containing "DOES" must not hijack "does".
    db_session.add_all([
        Transaction(
            id="m_last", account_id="acc_a", booking_date=date(2026, 6, 6), value_date=date(2026, 6, 6),
            amount=-12.0, currency="EUR", counterparty_name="LAST STOP TRAVEL", is_internal_transfer=False,
        ),
        Transaction(
            id="m_does", account_id="acc_a", booking_date=date(2026, 6, 7), value_date=date(2026, 6, 7),
            amount=-3.7, currency="EUR", counterparty_name="TMC P-VOORBEELDSTAD DOES", is_internal_transfer=False,
        ),
    ])
    await db_session.commit()

    a = await _ask(client, "How much did I spend on groceries last month?")
    assert a["intent"] == "spend_by_category"
    assert a["entity"] == "Groceries"
    assert a["value"] == pytest.approx(80.0)  # groceries last month, not the merchant


@pytest.mark.asyncio
async def test_assistant_not_understood_without_llm(client, db_session, monkeypatch):
    _pin_today(monkeypatch)
    await _seed(db_session)
    monkeypatch.setattr(
        "app.services.llm_providers.get_settings",
        lambda: SimpleNamespace(ASSISTANT_PROVIDER="", ASSISTANT_API_KEY="", ASSISTANT_MODEL=""),
    )
    a = await _ask(client, "tell me a joke about otters")
    assert a["understood"] is False


@pytest.mark.asyncio
async def test_assistant_llm_fallback(client, db_session, monkeypatch):
    _pin_today(monkeypatch)
    await _seed(db_session)
    monkeypatch.setattr(
        "app.services.llm_providers.get_settings",
        lambda: SimpleNamespace(
            ASSISTANT_PROVIDER="openai", ASSISTANT_API_KEY="sk-test", ASSISTANT_MODEL=""
        ),
    )

    async def fake_call(provider, api_key, model, question, today):
        assert provider == "openai"
        return json.dumps({"intent": "cashflow", "period": "this_month"})

    monkeypatch.setattr("app.services.llm_providers._call_provider", fake_call)

    a = await _ask(client, "give me the overall rundown please")
    assert a["source"] == "llm"
    assert a["intent"] == "cashflow"
    assert a["value"] == pytest.approx(1820.0)


@pytest.mark.asyncio
async def test_chat_local_fallback(client, db_session, monkeypatch):
    _pin_today(monkeypatch)
    await _seed(db_session)
    monkeypatch.setattr("app.services.llm_providers.active_config", lambda: None)

    resp = await client.post(
        "/api/v1/assistant/chat",
        json={"messages": [{"role": "user", "content": "What is my net worth?"}], "locale": "en"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["source"] == "local"
    assert body["answer"]["intent"] == "net_worth"
    assert body["answer"]["value"] == pytest.approx(2500.0)


@pytest.mark.asyncio
async def test_chat_agentic_with_action(client, db_session, monkeypatch):
    _pin_today(monkeypatch)
    await _seed(db_session)
    monkeypatch.setattr(
        "app.services.llm_providers.active_config", lambda: ("openai", "k", "gpt-4o-mini")
    )

    scripted = [
        json.dumps({"tool": "query", "args": {"intent": "cashflow", "period": "this_month"}}),
        json.dumps({
            "final": {
                "reply": "You saved 1820 this month. Want a tighter grocery budget?",
                "actions": [{
                    "kind": "set_category_budget",
                    "summary": "Set Groceries budget to 300",
                    "params": {"category": "Groceries", "monthly_amount": 300},
                }],
            }
        }),
    ]
    calls = {"n": 0}

    async def fake_chat(*args, **kwargs):
        out = scripted[calls["n"]]
        calls["n"] += 1
        return out

    monkeypatch.setattr("app.services.llm_providers.chat_completion", fake_chat)

    resp = await client.post(
        "/api/v1/assistant/chat",
        json={"messages": [{"role": "user", "content": "where can I save?"}], "locale": "en"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["source"] == "llm"
    assert "saved" in body["reply"].lower()
    assert len(body["actions"]) == 1
    assert body["actions"][0]["kind"] == "set_category_budget"
    assert calls["n"] == 2  # one tool call + one final


@pytest.mark.asyncio
async def test_act_set_category_budget(client, db_session, monkeypatch):
    _pin_today(monkeypatch)
    await _seed(db_session)

    resp = await client.post(
        "/api/v1/assistant/act",
        json={"kind": "set_category_budget", "params": {"category": "Groceries", "monthly_amount": 350}},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["ok"] is True
    assert "Groceries" in body["message"]

    from app.models.category import Category as _Cat
    db_session.expire_all()
    cat = await db_session.get(_Cat, "cat_asst_groceries")
    assert cat is not None and cat.monthly_budget == pytest.approx(350.0)


@pytest.mark.asyncio
async def test_act_rename_category_and_savings_date(client, db_session, monkeypatch):
    _pin_today(monkeypatch)
    await _seed(db_session)

    r1 = await client.post(
        "/api/v1/assistant/act",
        json={"kind": "rename_category", "params": {"from": "Groceries", "to": "Food"}},
    )
    assert r1.status_code == 200 and r1.json()["ok"] is True
    from app.models.category import Category as _Cat
    db_session.expire_all()
    cat = await db_session.get(_Cat, "cat_asst_groceries")
    assert cat is not None and cat.name == "Food"

    r2 = await client.post(
        "/api/v1/assistant/act",
        json={"kind": "set_savings_target_date", "params": {"account": "Main", "target_date": "2027-01-01"}},
    )
    assert r2.status_code == 200 and r2.json()["ok"] is True


@pytest.mark.asyncio
async def test_act_rename_names_the_category_a_loose_match_found(client, db_session):
    """A loose match: "boodschap" finds Boodschappen; the line names what was renamed (#2068)."""
    resp = await client.post(
        "/api/v1/assistant/act",
        json={"kind": "rename_category", "params": {"from": "boodschap", "to": "Supermarkt"}},
    )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["ok"] is True, body
    assert "'Boodschappen'" in body["message"] and "'Supermarkt'" in body["message"], body
    assert "'boodschap'" not in body["message"], body
    from app.models.category import Category as _Cat
    db_session.expire_all()
    cat = await db_session.get(_Cat, "cat_groceries")
    assert cat is not None and cat.name == "Supermarkt"


@pytest.mark.asyncio
async def test_act_create_rule(client, db_session, monkeypatch):
    _pin_today(monkeypatch)
    await _seed(db_session)

    resp = await client.post(
        "/api/v1/assistant/act",
        json={"kind": "create_rule", "params": {"merchant": "Albert Heijn", "category": "Groceries"}},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["ok"] is True

    from sqlalchemy import select as _select

    from app.models.rule import Rule
    db_session.expire_all()
    rules = (await db_session.execute(_select(Rule))).scalars().all()
    assert any(r.category_id == "cat_asst_groceries" for r in rules)


@pytest.mark.asyncio
async def test_chat_agent_transactions_tool(client, db_session, monkeypatch):
    _pin_today(monkeypatch)
    await _seed(db_session)
    monkeypatch.setattr(
        "app.services.llm_providers.active_config", lambda: ("openai", "k", "gpt-4o-mini")
    )
    scripted = [
        json.dumps({"tool": "transactions", "args": {"merchant": "Albert Heijn", "limit": 3}}),
        json.dumps({"final": {"reply": "Your recent Albert Heijn purchases.", "actions": []}}),
    ]
    calls = {"n": 0}

    async def fake_chat(*args, **kwargs):
        out = scripted[calls["n"]]
        calls["n"] += 1
        return out

    monkeypatch.setattr("app.services.llm_providers.chat_completion", fake_chat)
    resp = await client.post(
        "/api/v1/assistant/chat",
        json={"messages": [{"role": "user", "content": "show my albert heijn purchases"}], "locale": "en"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["source"] == "llm"
    assert "Albert Heijn" in body["reply"]
    assert calls["n"] == 2  # transactions tool call + final


@pytest.mark.asyncio
async def test_chat_transactions_tool_blocked_when_sharing_off(client, db_session, monkeypatch):
    """With ASSISTANT_SHARE_TRANSACTIONS off, the row-level tool is refused."""
    _pin_today(monkeypatch)
    await _seed(db_session)
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "ASSISTANT_SHARE_TRANSACTIONS", False)
    monkeypatch.setattr(
        "app.services.llm_providers.active_config", lambda: ("openai", "k", "gpt-4o-mini")
    )
    seen_system: dict[str, str] = {}
    scripted = [
        json.dumps({"tool": "transactions", "args": {"merchant": "Albert Heijn", "limit": 3}}),
        json.dumps({"final": {"reply": "Here are your totals.", "actions": []}}),
    ]
    calls = {"n": 0}

    async def fake_chat(*args, **kwargs):
        seen_system["system"] = kwargs.get("system", "")
        out = scripted[calls["n"]]
        calls["n"] += 1
        return out

    monkeypatch.setattr("app.services.llm_providers.chat_completion", fake_chat)
    resp = await client.post(
        "/api/v1/assistant/chat",
        json={"messages": [{"role": "user", "content": "show my albert heijn purchases"}], "locale": "en"},
    )
    assert resp.status_code == 200, resp.text
    # The transactions tool must not be advertised in the system prompt…
    assert "`transactions`" not in seen_system["system"]
    # …and a transactions call is answered with a tool error, so the loop still finishes.
    assert resp.json()["reply"] == "Here are your totals."


def _parse_sse(text: str) -> list[dict]:
    events = []
    for block in text.strip().split("\n\n"):
        for line in block.splitlines():
            if line.startswith("data: "):
                events.append(json.loads(line[6:]))
    return events


@pytest.mark.asyncio
async def test_chat_stream_tokens_and_actions(client, db_session, monkeypatch):
    """The streaming endpoint emits prose tokens then actions then done."""
    _pin_today(monkeypatch)
    await _seed(db_session)
    monkeypatch.setattr(
        "app.services.llm_providers.active_config", lambda: ("openai", "k", "gpt-4o-mini")
    )

    async def fake_chat(*args, **kwargs):
        return json.dumps({"final": {"reply": "ignored", "actions": [
            {"kind": "set_category_budget", "summary": "Set Groceries to 300",
             "params": {"category": "Groceries", "monthly_amount": 300}},
        ], "followups": ["And last month?", "Where can I save?"]}})

    async def fake_stream(*args, **kwargs):
        for chunk in ["You ", "could ", "save."]:
            yield chunk

    monkeypatch.setattr("app.services.llm_providers.chat_completion", fake_chat)
    monkeypatch.setattr("app.services.llm_providers.stream_completion", fake_stream)

    resp = await client.post(
        "/api/v1/assistant/chat/stream",
        json={"messages": [{"role": "user", "content": "where can I save?"}], "locale": "en"},
    )
    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"].startswith("text/event-stream")
    events = _parse_sse(resp.text)
    tokens = "".join(e["text"] for e in events if e["type"] == "token")
    assert tokens == "You could save."
    assert any(e["type"] == "actions" and e["actions"][0]["kind"] == "set_category_budget" for e in events)
    assert any(e["type"] == "followups" and e["followups"][0] == "And last month?" for e in events)
    assert any(e == {"type": "done", "source": "llm"} for e in events)
    # The turn is persisted and the conversation id is returned to the client.
    conv = next(e for e in events if e["type"] == "conversation")
    assert conv["id"].startswith("cnv_")


@pytest.mark.asyncio
async def test_chat_stream_recovers_leaked_json_envelope(client, db_session, monkeypatch):
    """If the final-stream model wrongly emits its JSON envelope (a recurring Haiku slip),
    the client must receive the clean prose, never the raw ```json {"final": ...} block."""
    _pin_today(monkeypatch)
    await _seed(db_session)
    monkeypatch.setattr(
        "app.services.llm_providers.active_config", lambda: ("anthropic", "k", "claude-haiku-4-5")
    )

    async def fake_chat(*args, **kwargs):
        return json.dumps({"final": {"reply": "Your first salary year is 2018.", "actions": []}})

    async def fake_stream(*args, **kwargs):
        envelope = '```json\n{"final": {"reply": "Your first salary year is 2018.", "followups": []}}\n```'
        for ch in envelope:
            yield ch

    monkeypatch.setattr("app.services.llm_providers.chat_completion", fake_chat)
    monkeypatch.setattr("app.services.llm_providers.stream_completion", fake_stream)

    resp = await client.post(
        "/api/v1/assistant/chat/stream",
        json={"messages": [{"role": "user", "content": "what is my first salary year?"}], "locale": "en"},
    )
    assert resp.status_code == 200, resp.text
    events = _parse_sse(resp.text)
    tokens = "".join(e["text"] for e in events if e["type"] == "token")
    assert tokens.strip() == "Your first salary year is 2018."
    assert "```" not in tokens and '"final"' not in tokens and '"reply"' not in tokens


@pytest.mark.asyncio
async def test_chat_stream_local_fallback(client, db_session, monkeypatch):
    """With no provider, the stream emits a structured local answer event."""
    _pin_today(monkeypatch)
    await _seed(db_session)
    monkeypatch.setattr("app.services.llm_providers.active_config", lambda: None)

    resp = await client.post(
        "/api/v1/assistant/chat/stream",
        json={"messages": [{"role": "user", "content": "what is my net worth?"}], "locale": "en"},
    )
    assert resp.status_code == 200, resp.text
    events = _parse_sse(resp.text)
    answer = next(e for e in events if e["type"] == "answer")
    assert answer["answer"]["intent"] == "net_worth"
    assert any(e == {"type": "done", "source": "local"} for e in events)


@pytest.mark.asyncio
async def test_chat_affordability_tool(client, db_session, monkeypatch):
    """The copilot can answer 'can I afford X' via the deterministic affordability tool."""
    _pin_today(monkeypatch)
    await _seed(db_session)
    monkeypatch.setattr(
        "app.services.llm_providers.active_config", lambda: ("openai", "k", "gpt-4o-mini")
    )
    seen: dict[str, object] = {}
    scripted = [
        json.dumps({"tool": "affordability", "args": {"amount": 2000}}),
        json.dumps({"final": {"reply": "Yes, you can afford it.", "actions": []}}),
    ]
    calls = {"n": 0}

    async def fake_chat(*args, **kwargs):
        # Capture the second turn's TOOL_RESULT to confirm the tool ran.
        for m in kwargs.get("messages", []):
            if isinstance(m.get("content"), str) and m["content"].startswith("TOOL_RESULT:"):
                seen["tool_result"] = m["content"]
        out = scripted[calls["n"]]
        calls["n"] += 1
        return out

    monkeypatch.setattr("app.services.llm_providers.chat_completion", fake_chat)
    resp = await client.post(
        "/api/v1/assistant/chat",
        json={"messages": [{"role": "user", "content": "can I afford 2000 extra this month?"}], "locale": "en"},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["reply"] == "Yes, you can afford it."
    assert calls["n"] == 2
    assert "safe_to_spend_after" in str(seen.get("tool_result", ""))


@pytest.mark.asyncio
async def test_chat_holdings_tool(client, db_session, monkeypatch):
    """The copilot can reason over wealth composition (investments + liabilities)."""
    _pin_today(monkeypatch)
    await _seed(db_session)
    db_session.add_all(
        [
            Investment(
                id="inv_1", name="World ETF", kind="etf",
                current_value=10000.0, currency="EUR", is_active=True,
            ),
            ManualAsset(
                id="ma_1", name="House", kind="property",
                current_value=300000.0, currency="EUR", is_active=True,
            ),
            ManualAsset(
                id="ma_2", name="Mortgage", kind="mortgage",
                current_value=200000.0, currency="EUR", is_active=True,
            ),
        ]
    )
    await db_session.commit()
    monkeypatch.setattr(
        "app.services.llm_providers.active_config", lambda: ("openai", "k", "gpt-4o-mini")
    )
    seen: dict[str, object] = {}
    scripted = [
        json.dumps({"tool": "holdings", "args": {}}),
        json.dumps({"final": {"reply": "Your net worth is solid.", "actions": []}}),
    ]
    calls = {"n": 0}

    async def fake_chat(*args, **kwargs):
        for m in kwargs.get("messages", []):
            if isinstance(m.get("content"), str) and m["content"].startswith("TOOL_RESULT:"):
                seen["tool_result"] = m["content"]
        out = scripted[calls["n"]]
        calls["n"] += 1
        return out

    monkeypatch.setattr("app.services.llm_providers.chat_completion", fake_chat)
    resp = await client.post(
        "/api/v1/assistant/chat",
        json={"messages": [{"role": "user", "content": "how is my net worth split up?"}], "locale": "en"},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["reply"] == "Your net worth is solid."
    assert calls["n"] == 2
    payload = json.loads(str(seen.get("tool_result", "")).removeprefix("TOOL_RESULT: "))
    # The balance statement's own lines (#1453).
    assets = {line["label"]: line["value"] for line in payload["assets"]}
    liabilities = {line["label"]: line["value"] for line in payload["liabilities"]}
    assert assets["Investments"] == 10000.0
    assert assets["Property"] == 300000.0
    assert liabilities["mortgage"] == 200000.0
    assert payload["top_investments"][0]["name"] == "World ETF"


@pytest.mark.asyncio
async def test_chat_recurring_tool(client, db_session, monkeypatch):
    """The copilot can list recurring expenses / subscriptions via the recurring tool."""
    _pin_today(monkeypatch)
    await _seed(db_session)
    monkeypatch.setattr(
        "app.services.llm_providers.active_config", lambda: ("openai", "k", "gpt-4o-mini")
    )
    seen: dict[str, object] = {}
    scripted = [
        json.dumps({"tool": "recurring", "args": {}}),
        json.dumps({"final": {"reply": "Here are your recurring costs.", "actions": []}}),
    ]
    calls = {"n": 0}

    async def fake_chat(*args, **kwargs):
        for m in kwargs.get("messages", []):
            if isinstance(m.get("content"), str) and m["content"].startswith("TOOL_RESULT:"):
                seen["tool_result"] = m["content"]
        out = scripted[calls["n"]]
        calls["n"] += 1
        return out

    monkeypatch.setattr("app.services.llm_providers.chat_completion", fake_chat)
    resp = await client.post(
        "/api/v1/assistant/chat",
        json={"messages": [{"role": "user", "content": "which subscriptions do I have?"}], "locale": "en"},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["reply"] == "Here are your recurring costs."
    assert calls["n"] == 2
    payload = json.loads(str(seen.get("tool_result", "")).removeprefix("TOOL_RESULT: "))
    assert "items" in payload  # well-formed, even if empty for the seed data


@pytest.mark.asyncio
async def test_chat_explain_tool(client, db_session, monkeypatch):
    """The copilot can narrate WHY a period was expensive via the explain tool."""
    _pin_today(monkeypatch)
    await _seed(db_session)
    monkeypatch.setattr(
        "app.services.llm_providers.active_config", lambda: ("openai", "k", "gpt-4o-mini")
    )
    seen: dict[str, object] = {}
    scripted = [
        json.dumps({"tool": "explain", "args": {"period": "this_month"}}),
        json.dumps({"final": {"reply": "Groceries drove it.", "actions": []}}),
    ]
    calls = {"n": 0}

    async def fake_chat(*args, **kwargs):
        for m in kwargs.get("messages", []):
            if isinstance(m.get("content"), str) and m["content"].startswith("TOOL_RESULT:"):
                seen["tool_result"] = m["content"]
        out = scripted[calls["n"]]
        calls["n"] += 1
        return out

    monkeypatch.setattr("app.services.llm_providers.chat_completion", fake_chat)
    resp = await client.post(
        "/api/v1/assistant/chat",
        json={"messages": [{"role": "user", "content": "why was this month so expensive?"}], "locale": "en"},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["reply"] == "Groceries drove it."
    assert calls["n"] == 2
    payload = json.loads(str(seen.get("tool_result", "")).removeprefix("TOOL_RESULT: "))
    assert "category_movers" in payload
    # THIS ASSERTED `"one_offs" in payload` AND THAT WAS THE BUG (#469). ASSISTANT_SHARE_TRANSACTIONS
    # defaults to False, so this test ran with the switch OFF and required the per-transaction list
    # — counterparty, amount, booking date — to reach the provider anyway. A test that demands the
    # leak is worse than no test: it makes the fix look like the regression.
    assert "one_offs" not in payload, "individual payments must not go up with the switch off"
    assert "new_recurring" not in payload
    # The answer is still an answer without them.
    assert payload["category_movers"]
    assert "total" in payload
    assert payload["total"] == pytest.approx(180.0)  # June: 100 + 50 + 30
    assert any(m["category"] == "Groceries" for m in payload["category_movers"])


def test_build_query_custom_year():
    """A specific year must resolve to its real range, never silently fall back to
    this month. Explicit ISO dates win; a custom period without dates is rejected."""
    from app.services.assistant_agent import _build_query

    today = date(2026, 6, 20)
    # Explicit 2015 range is honoured verbatim.
    q = _build_query(
        {"intent": "income_total", "period": "custom", "date_from": "2015-01-01", "date_to": "2015-12-31"},
        today,
    )
    assert q is not None
    assert q.date_from == date(2015, 1, 1) and q.date_to == date(2015, 12, 31)
    assert q.period_label == "custom"
    # Explicit dates win even if the label is missing/wrong.
    q2 = _build_query({"intent": "income_total", "date_from": "2010-01-01", "date_to": "2010-12-31"}, today)
    assert q2 is not None and q2.date_from == date(2010, 1, 1)
    # custom with no usable range → None (the loop then asks for dates), NOT this month.
    assert _build_query({"intent": "income_total", "period": "custom"}, today) is None
    # A normal named period still works.
    q3 = _build_query({"intent": "income_total", "period": "this_month"}, today)
    assert q3 is not None and q3.date_from == date(2026, 6, 1)
    # A non-string entity (e.g. a list) must not stringify into junk → treated as no entity.
    q4 = _build_query({"intent": "spend_by_category", "entity": ["a", "b"], "period": "this_month"}, today)
    assert q4 is not None and q4.entity is None


@time_machine.travel("2026-06-20 12:00:00", tick=False)
@pytest.mark.asyncio
async def test_remaining_budget_total_no_entity(db_session, monkeypatch):
    """'How much budget do I have left?' (no category) returns the total remaining across
    all budgeted categories, instead of 'not understood'."""
    _pin_today(monkeypatch)
    await _seed(db_session)
    from app.schemas.assistant import AssistantQuery
    from app.services.assistant import execute_query

    q = AssistantQuery(
        intent="remaining_budget", entity=None, period_label="this_month",
        date_from=date(2026, 6, 1), date_to=date(2026, 6, 30),
    )
    a = await execute_query(db_session, q, source="test")
    assert a.understood is True  # previously returned understood=False
    assert a.value is not None and a.rows
    # Groceries budget 200 − June spend 150 (100 + 50) = 50 remaining.
    groceries = next((r for r in a.rows if r.label == "Groceries"), None)
    assert groceries is not None and groceries.amount == Money(Decimal(50), "EUR")


def test_intent_gloss_covers_all_intents():
    """Every intent must have a one-line gloss (and vice versa) so the LLM's INTENT
    MENU stays complete and never lists an undescribed or stale intent."""
    from app.schemas.assistant import INTENT_GLOSS, INTENTS

    assert set(INTENT_GLOSS) == set(INTENTS)
    assert all(g.strip() for g in INTENT_GLOSS.values())


def test_build_query_week_and_day_periods():
    """today/yesterday/this_week/last_week are advertised in the agent's system prompt
    and so must resolve to a real range — not fall through to None (which produced a
    TOOL_ERROR loop and an irrelevant answer for 'what did I spend this week')."""
    from app.services.assistant_agent import _build_query

    today = date(2026, 6, 20)  # a Saturday (weekday() == 5)
    cases = {
        "today": (today, today),
        "yesterday": (date(2026, 6, 19), date(2026, 6, 19)),
        "this_week": (date(2026, 6, 15), today),            # Mon..today
        "last_week": (date(2026, 6, 8), date(2026, 6, 14)),  # prev Mon..prev Sun
    }
    for label, (df, dt) in cases.items():
        q = _build_query({"intent": "expense_total", "period": label}, today)
        assert q is not None, f"{label} must resolve to a range, not None"
        assert (q.date_from, q.date_to) == (df, dt), label
        assert q.period_label == label


@pytest.mark.asyncio
async def test_chat_historical_year_is_honest(client, db_session, monkeypatch):
    """Asking about a year with no data returns €0 for THAT year, not this year's figure."""
    _pin_today(monkeypatch)
    await _seed(db_session)  # only 2026 transactions
    monkeypatch.setattr(
        "app.services.llm_providers.active_config", lambda: ("openai", "k", "gpt-4o-mini")
    )
    seen: dict[str, object] = {}
    scripted = [
        json.dumps({"tool": "query", "args": {
            "intent": "income_total", "period": "custom",
            "date_from": "2015-01-01", "date_to": "2015-12-31",
        }}),
        json.dumps({"final": {"reply": "No income is recorded for 2015.", "actions": []}}),
    ]
    calls = {"n": 0}

    async def fake_chat(*args, **kwargs):
        for m in kwargs.get("messages", []):
            if isinstance(m.get("content"), str) and m["content"].startswith("TOOL_RESULT:"):
                seen["tool_result"] = m["content"]
        out = scripted[calls["n"]]
        calls["n"] += 1
        return out

    monkeypatch.setattr("app.services.llm_providers.chat_completion", fake_chat)
    resp = await client.post(
        "/api/v1/assistant/chat",
        json={"messages": [{"role": "user", "content": "hoeveel heb ik verdiend in 2015?"}], "locale": "nl"},
    )
    assert resp.status_code == 200, resp.text
    assert calls["n"] == 2
    payload = json.loads(str(seen.get("tool_result", "")).removeprefix("TOOL_RESULT: "))
    assert payload["period"] == "custom"  # not "this_month"
    assert payload["value"] in (0, 0.0)   # no 2015 income, reported honestly


@pytest.mark.asyncio
async def test_chat_chart_tool(client, db_session, monkeypatch):
    """The copilot can produce a monthly chart series via the chart tool."""
    _pin_today(monkeypatch)
    await _seed(db_session)
    monkeypatch.setattr(
        "app.services.llm_providers.active_config", lambda: ("openai", "k", "gpt-4o-mini")
    )
    scripted = [
        json.dumps({"tool": "chart", "args": {"intent": "expense_total", "period": "this_year"}}),
        json.dumps({"final": {"reply": "Hier is het verloop.", "actions": []}}),
    ]
    calls = {"n": 0}
    seen_messages: list = []

    async def fake_chat(*args, **kwargs):
        seen_messages.append(kwargs.get("messages") or [])
        out = scripted[calls["n"]]
        calls["n"] += 1
        return out

    monkeypatch.setattr("app.services.llm_providers.chat_completion", fake_chat)
    resp = await client.post(
        "/api/v1/assistant/chat",
        json={"messages": [{"role": "user", "content": "maak een grafiek van mijn uitgaven dit jaar"}], "locale": "nl"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["reply"] == "Hier is het verloop."
    assert calls["n"] == 2
    series = body["answer"]["series"]
    by = {p["label"]: p["value"] for p in series}
    # this_year is Jan..Jun (today pinned to 2026-06-20), drawn from the ledger's first month, May:
    # a month before the first row is not a month of 0 (#2147).
    assert list(by) == ["2026-05", "2026-06"]
    assert by["2026-06"] == pytest.approx(180.0)  # June: 100 + 50 groceries + 30 transport
    assert by["2026-05"] == pytest.approx(80.0)   # May: 80 groceries
    # The TOOL_RESULT fed back to the model carries precomputed extremes so it never has to
    # eyeball a long series to find the highest/lowest month (which produced wrong maxima).
    tool_result = next(
        m["content"] for m in seen_messages[1] if str(m.get("content", "")).startswith("TOOL_RESULT")
    )
    payload = json.loads(tool_result[len("TOOL_RESULT: "):])
    assert payload["summary"]["peak_month"] == {"label": "2026-06", "value": pytest.approx(180.0)}
    assert payload["summary"]["lowest_month"] == {"label": "2026-05", "value": pytest.approx(80.0)}


@pytest.mark.asyncio
async def test_chat_surfaces_provider_error(client, db_session, monkeypatch):
    _pin_today(monkeypatch)
    await _seed(db_session)
    monkeypatch.setattr(
        "app.services.llm_providers.active_config", lambda: ("anthropic", "k", "m")
    )

    async def boom(*args, **kwargs):
        raise RuntimeError("nope")

    monkeypatch.setattr("app.services.llm_providers.chat_completion", boom)
    resp = await client.post(
        "/api/v1/assistant/chat",
        json={"messages": [{"role": "user", "content": "which phone plans do I have?"}], "locale": "en"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["source"] == "llm"
    assert "couldn't reach" in (body["reply"] or "").lower()


@pytest.mark.asyncio
async def test_assistant_test_endpoint(client, monkeypatch):
    monkeypatch.setattr(
        "app.services.llm_providers.active_config", lambda: ("openai", "k", "gpt-4o-mini")
    )

    async def ok_call(*args, **kwargs):
        return "OK"

    monkeypatch.setattr("app.services.llm_providers.chat_completion", ok_call)
    good = (await client.post("/api/v1/assistant/test")).json()
    assert good["ok"] is True

    async def bad_call(*args, **kwargs):
        raise RuntimeError("bad key")

    monkeypatch.setattr("app.services.llm_providers.chat_completion", bad_call)
    bad = (await client.post("/api/v1/assistant/test")).json()
    assert bad["ok"] is False
    assert "openai" in bad["message"]


@pytest.mark.asyncio
async def test_assistant_status_and_suggestions(client, monkeypatch):
    monkeypatch.setattr(
        "app.api.v1.endpoints.assistant.get_settings",
        lambda: SimpleNamespace(ASSISTANT_PROVIDER="openai", ASSISTANT_API_KEY="k", ASSISTANT_MODEL=""),
    )
    status = (await client.get("/api/v1/assistant/status")).json()
    assert status["llm_enabled"] is True
    assert status["provider"] == "openai"

    sugg = (await client.get("/api/v1/assistant/suggestions")).json()
    assert any(s["intent"] == "net_worth" for s in sugg)


def test_share_transactions_default_is_off():
    """Privacy default: a fresh install must not share transaction rows with a cloud LLM.
    Regression for the on-by-default contradiction with the 'only if you allow it' promise."""
    from app.core.config import Settings

    assert Settings().ASSISTANT_SHARE_TRANSACTIONS is False


@pytest.mark.asyncio
async def test_status_reports_enabled_from_per_provider_key(client, monkeypatch):
    """/status must honour the per-provider key the Settings UI actually writes, not only the
    legacy ASSISTANT_API_KEY — otherwise a UI-configured cloud install shows 'Connect AI' while
    /chat works. Regression for the legacy-key-only status check."""
    monkeypatch.setattr(
        "app.api.v1.endpoints.assistant.get_settings",
        lambda: SimpleNamespace(
            ASSISTANT_PROVIDER="anthropic",
            ASSISTANT_API_KEY="",  # legacy key deliberately empty
            ASSISTANT_API_KEY_ANTHROPIC="sk-ant",
            ASSISTANT_API_KEY_OPENAI="",
            ASSISTANT_MODEL="",
            ASSISTANT_SHARE_TRANSACTIONS=False,
        ),
    )
    status = (await client.get("/api/v1/assistant/status")).json()
    assert status["llm_enabled"] is True
    assert status["provider"] == "anthropic"
    assert status["share_transactions"] is False


def test_active_config_per_provider_key(monkeypatch):
    """active_config picks the active provider's own key; legacy single key still works."""
    from app.services import llm_providers

    def cfg(provider, **keys):
        base = {
            "ASSISTANT_PROVIDER": provider, "ASSISTANT_MODEL": "",
            "ASSISTANT_API_KEY": "", "ASSISTANT_API_KEY_ANTHROPIC": "", "ASSISTANT_API_KEY_OPENAI": "",
        }
        base.update(keys)
        return SimpleNamespace(**base)

    monkeypatch.setattr(
        llm_providers, "get_settings",
        lambda: cfg("openai", ASSISTANT_API_KEY_OPENAI="sk-o", ASSISTANT_API_KEY_ANTHROPIC="sk-a"),
    )
    assert llm_providers.active_config() == ("openai", "sk-o", llm_providers.DEFAULT_MODELS["openai"])
    monkeypatch.setattr(
        llm_providers, "get_settings",
        lambda: cfg("anthropic", ASSISTANT_API_KEY_OPENAI="sk-o", ASSISTANT_API_KEY_ANTHROPIC="sk-a"),
    )
    assert llm_providers.active_config() == ("anthropic", "sk-a", llm_providers.DEFAULT_MODELS["anthropic"])
    # Legacy single-key fallback (installs that only set ASSISTANT_API_KEY).
    monkeypatch.setattr(llm_providers, "get_settings", lambda: cfg("openai", ASSISTANT_API_KEY="legacy"))
    assert llm_providers.active_config() == ("openai", "legacy", llm_providers.DEFAULT_MODELS["openai"])


@pytest.mark.asyncio
async def test_conversation_persistence_and_history(client, db_session, monkeypatch):
    """A chat turn is saved; the history list and detail return it; delete removes it."""
    _pin_today(monkeypatch)
    await _seed(db_session)
    monkeypatch.setattr("app.services.llm_providers.active_config", lambda: None)

    # First turn (no provider → local structured answer) creates a conversation.
    r1 = await client.post(
        "/api/v1/assistant/chat",
        json={"messages": [{"role": "user", "content": "what is my net worth?"}], "locale": "en"},
    )
    assert r1.status_code == 200, r1.text
    conv_id = r1.json()["conversation_id"]
    assert conv_id and conv_id.startswith("cnv_")

    # A second turn appends to the same conversation.
    r2 = await client.post(
        "/api/v1/assistant/chat",
        json={
            "messages": [
                {"role": "user", "content": "what is my net worth?"},
                {"role": "assistant", "content": "net_worth: 2500"},
                {"role": "user", "content": "and my income this month?"},
            ],
            "locale": "en",
            "conversation_id": conv_id,
        },
    )
    assert r2.json()["conversation_id"] == conv_id

    history = (await client.get("/api/v1/assistant/conversations")).json()
    assert [c["id"] for c in history] == [conv_id]
    assert history[0]["title"]

    detail = (await client.get(f"/api/v1/assistant/conversations/{conv_id}")).json()
    roles = [m["role"] for m in detail["messages"]]
    assert roles == ["user", "assistant", "user", "assistant"]
    assert detail["messages"][1]["answer"]["intent"] == "net_worth"

    deleted = await client.delete(f"/api/v1/assistant/conversations/{conv_id}")
    assert deleted.status_code == 200 and deleted.json()["deleted"] is True
    assert (await client.get("/api/v1/assistant/conversations")).json() == []


@pytest.mark.asyncio
async def test_memory_crud_and_remember_action(client, db_session, monkeypatch):
    """Manual memory CRUD plus the copilot's confirmed `remember` action."""
    _pin_today(monkeypatch)
    await _seed(db_session)

    created = await client.post("/api/v1/assistant/memory", json={"content": "Saving for a house."})
    assert created.status_code == 201, created.text
    mem_id = created.json()["id"]
    assert mem_id.startswith("mem_")

    listed = (await client.get("/api/v1/assistant/memory")).json()
    assert [m["content"] for m in listed] == ["Saving for a house."]

    # The confirmed `remember` action stores a new fact.
    act = await client.post(
        "/api/v1/assistant/act",
        json={"kind": "remember", "params": {"text": "Pays rent on the 1st."}},
    )
    assert act.status_code == 200 and act.json()["ok"] is True
    contents = {m["content"] for m in (await client.get("/api/v1/assistant/memory")).json()}
    assert contents == {"Saving for a house.", "Pays rent on the 1st."}

    # Edit a fact in place; a missing id 404s.
    edited = await client.patch(f"/api/v1/assistant/memory/{mem_id}", json={"content": "Saving for a car."})
    assert edited.status_code == 200, edited.text
    assert edited.json()["content"] == "Saving for a car."
    assert edited.json()["id"] == mem_id
    missing = await client.patch("/api/v1/assistant/memory/mem_nope", json={"content": "x"})
    assert missing.status_code == 404

    gone = await client.delete(f"/api/v1/assistant/memory/{mem_id}")
    assert gone.status_code == 200 and gone.json()["deleted"] is True


@pytest.mark.asyncio
async def test_memory_injected_into_agent_prompt(client, db_session, monkeypatch):
    """Remembered facts are grounded into the agent's system prompt."""
    _pin_today(monkeypatch)
    await _seed(db_session)
    await client.post("/api/v1/assistant/memory", json={"content": "Saving for a house."})
    monkeypatch.setattr(
        "app.services.llm_providers.active_config", lambda: ("openai", "k", "gpt-4o-mini")
    )
    seen: dict[str, str] = {}

    async def fake_chat(*args, **kwargs):
        seen["system"] = kwargs.get("system", "")
        return json.dumps({"final": {"reply": "ok", "actions": []}})

    monkeypatch.setattr("app.services.llm_providers.chat_completion", fake_chat)
    resp = await client.post(
        "/api/v1/assistant/chat",
        json={"messages": [{"role": "user", "content": "how am I doing?"}], "locale": "en"},
    )
    assert resp.status_code == 200, resp.text
    assert "Saving for a house." in seen["system"]


@pytest.mark.asyncio
async def test_copilot_digest_endpoint(client, db_session, monkeypatch):
    """The digest endpoint returns a headline + body + structured facts (local, no AI)."""
    _pin_today(monkeypatch)
    await _seed(db_session)
    monkeypatch.setattr("app.services.llm_providers.active_config", lambda: None)
    monkeypatch.setattr("app.services.copilot_digest.today_local", lambda: _TODAY)

    resp = await client.get("/api/v1/assistant/digest", params={"period": "month"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["period"] == "month"
    assert body["ai"] is False
    assert body["headline"]
    assert body["body"]
    assert "income" in body["facts"] and "expenses" in body["facts"]


@pytest.mark.asyncio
async def test_digest_cloud_call_does_not_spend_the_interactive_cap(
    client, db_session, monkeypatch
):
    """Item 13: the digest has its own budget and must never touch the interactive one.

    The digest is passive (weekly scheduler + any dashboard poll), so charging it to
    ASSISTANT_DAILY_CALL_CAP would let background polling exhaust what the operator is
    actually typing into.
    """
    from app.api.v1.endpoints import assistant as assistant_endpoints
    from app.services import copilot_digest

    _pin_today(monkeypatch)
    await _seed(db_session)
    monkeypatch.setattr("app.services.copilot_digest.today_local", lambda: _TODAY)
    monkeypatch.setattr(
        "app.services.llm_providers.active_config", lambda: ("openai", "k", "gpt-4o-mini")
    )

    async def fake_completion(*args, **kwargs):
        return "All good this week."

    monkeypatch.setattr("app.services.llm_providers.chat_completion", fake_completion)
    copilot_digest._PROSE_CACHE.clear()
    copilot_digest._daily_date = None
    copilot_digest._daily_count = 0
    assistant_endpoints._daily_date = _TODAY
    assistant_endpoints._daily_count = 0

    resp = await client.get("/api/v1/assistant/digest", params={"period": "month"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["ai"] is True  # the cloud call really happened

    # The digest spent its own budget…
    assert copilot_digest._daily_count == 1
    # …and left the interactive budget untouched.
    assert assistant_endpoints._daily_count == 0


@pytest.mark.asyncio
async def test_digest_falls_back_to_deterministic_prose_when_its_own_cap_is_spent(
    client, db_session, monkeypatch
):
    """The digest's cap bounds cost without ever failing the digest itself."""
    from app.core.config import get_settings
    from app.services import copilot_digest

    _pin_today(monkeypatch)
    await _seed(db_session)
    monkeypatch.setattr("app.services.copilot_digest.today_local", lambda: _TODAY)
    monkeypatch.setattr(
        "app.services.llm_providers.active_config", lambda: ("openai", "k", "gpt-4o-mini")
    )

    async def fail_if_called(*args, **kwargs):
        raise AssertionError("the cap was spent — no cloud call may be made")

    monkeypatch.setattr("app.services.llm_providers.chat_completion", fail_if_called)
    copilot_digest._PROSE_CACHE.clear()
    cap = get_settings().ASSISTANT_DIGEST_DAILY_CALL_CAP
    copilot_digest._daily_date = _TODAY
    copilot_digest._daily_count = cap

    resp = await client.get("/api/v1/assistant/digest", params={"period": "month"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["ai"] is False  # deterministic summary, not an error
    assert body["headline"] and body["body"]


@pytest.mark.asyncio
async def test_copilot_digest_dispatch_no_channels(client, db_session, monkeypatch):
    """Dispatch is a no-op (0 sent) when no notification channels are configured."""
    _pin_today(monkeypatch)
    await _seed(db_session)
    monkeypatch.setattr("app.services.copilot_digest.today_local", lambda: _TODAY)
    from app.services import copilot_digest

    sent = await copilot_digest.dispatch_digest(db_session, period="week")
    assert sent == 0


@pytest.mark.asyncio
async def test_digest_dispatch_uses_explicit_trigger(db_session, monkeypatch):
    """The monthly report reuses digest content but must dispatch under
    TRIGGER_MONTHLY_REPORT, not the default TRIGGER_COPILOT_DIGEST, so a user can
    toggle the two independently. Mocks build_digest directly -- no real LLM call,
    no dependency on whether the seeded fixture data falls inside "this week"."""
    from app.services import copilot_digest
    from app.services import notification_channels as nc

    fake_result = copilot_digest.DigestResult(
        period="month", headline="Headline", body="Body", facts={"income": 100.0, "expenses": 50.0}
    )

    async def _fake_build_digest(_db, *, period="week", locale="en", closed=False):  # noqa: ANN001
        return fake_result

    monkeypatch.setattr(copilot_digest, "build_digest", _fake_build_digest)

    captured: dict[str, object] = {}

    async def _fake_dispatch(_db, *, trigger, title, body, url=None):  # noqa: ANN001
        captured["trigger"] = trigger
        return 1

    monkeypatch.setattr(nc, "dispatch_apprise_notification", _fake_dispatch)
    # A digest is only built for a channel that lists its trigger (#2070).
    db_session.add(NotificationChannel(name="Both", target_encrypted="x",
                                       triggers="copilot_digest,monthly_report"))
    await db_session.flush()

    sent = await copilot_digest.dispatch_digest(
        db_session, period="month", trigger=nc.TRIGGER_MONTHLY_REPORT
    )
    assert sent == 1
    assert captured["trigger"] == nc.TRIGGER_MONTHLY_REPORT

    sent2 = await copilot_digest.dispatch_digest(db_session, period="week")
    assert sent2 == 1
    assert captured["trigger"] == nc.TRIGGER_COPILOT_DIGEST


@pytest.mark.asyncio
async def test_models_discovery(client, db_session, monkeypatch):
    """POST /assistant/models returns the chat-capable models from the provider."""
    async def fake_list(provider, api_key):
        assert provider == "anthropic" and api_key == "sk-test"
        return ["claude-opus-4-8", "claude-haiku-4-5-20251001"]

    monkeypatch.setattr("app.services.llm_providers.list_models", fake_list)
    resp = await client.post(
        "/api/v1/assistant/models", json={"provider": "anthropic", "api_key": "sk-test"}
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["models"][0] == "claude-opus-4-8"
    assert resp.json()["error"] is None


@pytest.mark.asyncio
async def test_models_discovery_surfaces_error(client, db_session, monkeypatch):
    """A provider failure is returned as an `error` string, not a 500."""
    import httpx

    async def boom(provider, api_key):
        req = httpx.Request("GET", "https://api")
        resp = httpx.Response(429, json={"error": {"message": "quota exceeded"}}, request=req)
        raise httpx.HTTPStatusError("429", request=req, response=resp)

    monkeypatch.setattr("app.services.llm_providers.list_models", boom)
    resp = await client.post(
        "/api/v1/assistant/models", json={"provider": "openai", "api_key": "k"}
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["models"] == []
    assert "429" in body["error"]


@pytest.mark.asyncio
async def test_chat_completion_retries_on_429(monkeypatch):
    """chat_completion retries a transient 429 then succeeds."""
    import httpx

    from app.services import llm_providers

    calls = {"n": 0}

    async def fake_request(self, method, url, **kwargs):
        calls["n"] += 1
        req = httpx.Request(method, url)
        if calls["n"] == 1:
            return httpx.Response(429, headers={"retry-after": "0"}, request=req)
        return httpx.Response(200, json={"content": [{"text": "ok"}]}, request=req)

    monkeypatch.setattr(httpx.AsyncClient, "request", fake_request)
    out = await llm_providers.chat_completion(
        "anthropic", "k", "m", system="s", messages=[{"role": "user", "content": "hi"}]
    )
    assert out == "ok"
    assert calls["n"] == 2  # one 429 + one success


def test_extract_json_robust():
    """_extract_json tolerates code fences, prose wrappers and multiple objects."""
    from app.services.llm_providers import _extract_json

    assert _extract_json('{"tool":"query"}') == {"tool": "query"}
    assert _extract_json('```json\n{"a":1}\n```') == {"a": 1}
    assert _extract_json('Sure! Here you go:\n{"final":{"reply":"hi"}}\nHope that helps.') == {
        "final": {"reply": "hi"}
    }
    # First complete object wins when several are present.
    assert _extract_json('{"tool":"query","args":{"intent":"net_worth"}} {"x":2}')["tool"] == "query"
    # A brace inside a string must not break balance tracking.
    assert _extract_json('{"reply":"use {curly} braces"}') == {"reply": "use {curly} braces"}
    assert _extract_json("no json here") is None


@pytest.mark.asyncio
async def test_chat_compare_tool(client, db_session, monkeypatch):
    """The compare tool computes one metric over two periods in a single call."""
    _pin_today(monkeypatch)
    await _seed(db_session)
    await _reach_all_of_may(db_session)
    monkeypatch.setattr(
        "app.services.llm_providers.active_config", lambda: ("openai", "k", "gpt-4o-mini")
    )
    seen: dict[str, str] = {}
    scripted = [
        json.dumps({"tool": "compare", "args": {"intent": "spend_by_category", "entity": "Groceries",
                                                 "period_a": "this_month", "period_b": "last_month"}}),
        json.dumps({"final": {"reply": "Groceries are up versus last month.", "actions": []}}),
    ]
    calls = {"n": 0}

    async def fake_chat(*args, **kwargs):
        for m in kwargs.get("messages", []):
            if isinstance(m.get("content"), str) and m["content"].startswith("TOOL_RESULT:"):
                seen["tool_result"] = m["content"]
        out = scripted[calls["n"]]
        calls["n"] += 1
        return out

    monkeypatch.setattr("app.services.llm_providers.chat_completion", fake_chat)
    resp = await client.post(
        "/api/v1/assistant/chat",
        json={"messages": [{"role": "user", "content": "how do groceries compare to last month?"}], "locale": "en"},
    )
    assert resp.status_code == 200, resp.text
    assert calls["n"] == 2
    tr = seen.get("tool_result", "")
    # current groceries (150) vs last month (80) → delta 70
    assert '"delta": 70.0' in tr and '"this_month"' in tr and '"last_month"' in tr
    # this_month is partial (day 20), so side B (last_month) is clipped to the same elapsed
    # window — the result carries a note so the model compares like-for-like, not full vs half.
    assert '"note"' in tr and "like-for-like" in tr


def test_strip_phantom_opener():
    """Leading phantom acknowledgements are removed without eating the real answer — crucially
    a Dutch thousands-dot (€24.402) must NOT be treated as a sentence end."""
    from app.services.assistant_agent import _strip_phantom_opener as strip

    assert strip("Dank je voor de data. Je vermogen is €24.402.") == "Je vermogen is €24.402."
    assert strip("Je hebt gelijk, je vermogen is €24.402.") == "Je vermogen is €24.402."
    assert strip("Thanks for the correction. Your balance is €3,500.") == "Your balance is €3,500."
    assert strip("Mijn excuses voor de fout. Je saldo is €3.500.") == "Je saldo is €3.500."
    # A clean answer is untouched.
    assert strip("Je vermogen is €24.402.") == "Je vermogen is €24.402."


@pytest.mark.asyncio
async def test_chat_compare_two_entities(client, db_session, monkeypatch):
    """compare can pit two entities against each other in the same period."""
    _pin_today(monkeypatch)
    await _seed(db_session)
    monkeypatch.setattr(
        "app.services.llm_providers.active_config", lambda: ("openai", "k", "gpt-4o-mini")
    )
    seen: dict[str, str] = {}
    scripted = [
        json.dumps({"tool": "compare", "args": {"intent": "spend_by_category",
                                                 "entity_a": "Groceries", "entity_b": "Transport",
                                                 "period": "this_month"}}),
        json.dumps({"final": {"reply": "Groceries dominate.", "actions": []}}),
    ]
    calls = {"n": 0}

    async def fake_chat(*args, **kwargs):
        for m in kwargs.get("messages", []):
            if isinstance(m.get("content"), str) and m["content"].startswith("TOOL_RESULT:"):
                seen["tr"] = m["content"]
        out = scripted[calls["n"]]
        calls["n"] += 1
        return out

    monkeypatch.setattr("app.services.llm_providers.chat_completion", fake_chat)
    resp = await client.post(
        "/api/v1/assistant/chat",
        json={"messages": [{"role": "user", "content": "groceries vs transport this month?"}], "locale": "en"},
    )
    assert resp.status_code == 200, resp.text
    tr = seen.get("tr", "")
    # groceries 150 vs transport 30 → delta 120
    assert '"delta": 120.0' in tr and '"Groceries"' in tr and '"Transport"' in tr


@pytest.mark.asyncio
async def test_chat_recovers_from_malformed_json(client, db_session, monkeypatch):
    """A first non-JSON reply gets one corrective nudge, then the loop continues."""
    _pin_today(monkeypatch)
    await _seed(db_session)
    monkeypatch.setattr(
        "app.services.llm_providers.active_config", lambda: ("openai", "k", "gpt-4o-mini")
    )
    scripted = [
        "Sure, let me think about that...",  # malformed (no JSON) → nudge
        json.dumps({"final": {"reply": "Net worth is healthy.", "actions": []}}),
    ]
    calls = {"n": 0}

    async def fake_chat(*args, **kwargs):
        out = scripted[calls["n"]]
        calls["n"] += 1
        return out

    async def fake_stream(*args, **kwargs):
        yield "Net worth is healthy."

    monkeypatch.setattr("app.services.llm_providers.chat_completion", fake_chat)
    monkeypatch.setattr("app.services.llm_providers.stream_completion", fake_stream)
    resp = await client.post(
        "/api/v1/assistant/chat",
        json={"messages": [{"role": "user", "content": "how am I doing?"}], "locale": "en"},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["reply"] == "Net worth is healthy."
    assert calls["n"] == 2  # recovered on the second attempt rather than falling back


@pytest.mark.asyncio
async def test_assistant_provenance_txn_count(client, db_session, monkeypatch):
    """Answers carry a 'computed from N transactions' provenance count."""
    _pin_today(monkeypatch)
    await _seed(db_session)
    a = await _ask(client, "How much did I spend on groceries this month?")
    assert a["intent"] == "spend_by_category"
    assert a["txn_count"] == 2  # two June groceries txns at Albert Heijn
    inc = await _ask(client, "How much did I earn this month?")
    assert inc["txn_count"] == 1  # one income txn


@pytest.mark.asyncio
async def test_assistant_chat_rate_limit(client, db_session, monkeypatch):
    """A per-IP sliding-window limit returns 429 (with Retry-After) on /chat."""
    import time as _time
    from collections import deque

    from app.api.v1.endpoints import assistant as assistant_endpoints
    from app.core.config import get_settings

    _pin_today(monkeypatch)
    await _seed(db_session)
    monkeypatch.setattr(assistant_endpoints, "resolve_client_ip", lambda req: "rl-test")
    limit = get_settings().ASSISTANT_RATE_LIMIT_PER_MINUTE
    # Fill the window to the limit with fresh timestamps; the next call must be denied.
    assistant_endpoints._chat_rate_history["rl-test"] = deque([_time.monotonic()] * limit)
    resp = await client.post(
        "/api/v1/assistant/chat",
        json={"messages": [{"role": "user", "content": "hi"}], "locale": "en"},
    )
    assert resp.status_code == 429
    assert resp.headers.get("Retry-After") == "60"


@pytest.mark.asyncio
async def test_assistant_daily_cap(client, db_session, monkeypatch):
    """When a cloud provider is configured, the per-day cap returns 429 once spent."""
    from app.api.v1.endpoints import assistant as assistant_endpoints
    from app.core.config import get_settings
    from app.core.timezone import today_local

    _pin_today(monkeypatch)
    await _seed(db_session)
    monkeypatch.setattr(
        "app.services.llm_providers.active_config", lambda: ("openai", "k", "gpt-4o-mini")
    )
    cap = get_settings().ASSISTANT_DAILY_CALL_CAP
    assistant_endpoints._daily_date = today_local()
    assistant_endpoints._daily_count = cap
    resp = await client.post(
        "/api/v1/assistant/chat",
        json={"messages": [{"role": "user", "content": "hi"}], "locale": "en"},
    )
    assert resp.status_code == 429
    assert "Daily" in resp.json()["detail"]
    assert resp.headers.get("Retry-After") == "3600"


@pytest.mark.asyncio
async def test_assistant_agent_wall_clock_budget(db_session, monkeypatch):
    """The agent loop stops when its wall-clock budget is exhausted and falls back
    to a local answer instead of making further (paid) provider round-trips."""
    from app.services import assistant_agent

    _pin_today(monkeypatch)
    await _seed(db_session)
    monkeypatch.setattr(
        "app.services.llm_providers.active_config", lambda: ("openai", "k", "gpt-4o-mini")
    )

    # Isolated fake clock for the agent module only (don't touch the global `time`,
    # which asyncio relies on): first read sets the deadline, the next is far past it.
    class _FakeClock:
        def __init__(self, ticks: list[float]) -> None:
            self._it = iter(ticks)

        def monotonic(self) -> float:
            try:
                return next(self._it)
            except StopIteration:
                return 1_000_000.0

    monkeypatch.setattr(assistant_agent, "time", _FakeClock([1000.0, 1_000_000.0]))
    calls = {"n": 0}

    async def fake_chat(*args, **kwargs):
        calls["n"] += 1
        return json.dumps({"tool": "query", "args": {"intent": "cashflow", "period": "this_month"}})

    monkeypatch.setattr("app.services.llm_providers.chat_completion", fake_chat)
    result = await assistant_agent.run_agent(
        db_session, [{"role": "user", "content": "how much did I save?"}], "en"
    )
    assert calls["n"] == 0  # budget exhausted before the first LLM call
    assert result.source == "local"  # graceful fallback


@pytest.mark.asyncio
async def test_agent_forced_final_salvages_gathered_data(db_session, monkeypatch):
    """When the loop runs out of steps but has already gathered tool data, it must
    compose a final answer from that data (one forced call) instead of discarding the
    whole conversation and falling back to a context-free local answer."""
    from app.services import assistant_agent

    _pin_today(monkeypatch)
    await _seed(db_session)
    monkeypatch.setattr(
        "app.services.llm_providers.active_config", lambda: ("openai", "k", "gpt-4o-mini")
    )
    calls = {"n": 0}

    async def fake_chat(*args, **kwargs):
        calls["n"] += 1
        msgs = kwargs.get("messages") or []
        last = str(msgs[-1]["content"]) if msgs else ""
        if "no more tool calls" in last:  # the forced-final nudge
            return json.dumps({"final": {"reply": "You spent 180 this month."}})
        # Never volunteer a final → the loop keeps calling tools until it runs out.
        return json.dumps({"tool": "query", "args": {"intent": "expense_total", "period": "this_month"}})

    monkeypatch.setattr("app.services.llm_providers.chat_completion", fake_chat)
    result = await assistant_agent.run_agent(
        db_session, [{"role": "user", "content": "what did I spend?"}], "en"
    )
    assert result.source == "llm"
    assert result.reply is not None and "180" in result.reply
    assert calls["n"] == assistant_agent._MAX_STEPS + 1  # 8 loop steps + 1 forced final


@pytest.mark.asyncio
async def test_agent_accepts_prose_final_after_tool(db_session, monkeypatch):
    """If the model returns its final answer as plain prose (not the JSON envelope) after
    a tool call, accept it as the answer instead of nudging twice and dropping to local."""
    _pin_today(monkeypatch)
    await _seed(db_session)
    from app.services import assistant_agent

    monkeypatch.setattr(
        "app.services.llm_providers.active_config", lambda: ("openai", "k", "gpt-4o-mini")
    )
    calls = {"n": 0}

    async def fake_chat(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            return json.dumps({"tool": "query", "args": {"intent": "expense_total", "period": "this_month"}})
        return "You spent **180** this month on everyday costs."  # plain prose, no JSON

    monkeypatch.setattr("app.services.llm_providers.chat_completion", fake_chat)
    r = await assistant_agent.run_agent(
        db_session, [{"role": "user", "content": "what did I spend?"}], "en"
    )
    assert r.source == "llm"
    assert r.reply is not None and "180" in r.reply
    assert calls["n"] == 2  # tool call + prose final accepted, no nudge loop


@pytest.mark.asyncio
async def test_net_worth_chart_plots_net_worth_not_expenses(db_session, monkeypatch):
    """A net-worth chart must plot the net-worth value at each month-end (from snapshots),
    not a sum of that month's transactions (which would graph expenses)."""
    _pin_today(monkeypatch)
    await _seed(db_session)
    from app.models.net_worth_snapshot import NetWorthSnapshot
    from app.services import exact_figures
    from app.services.assistant import _cashflow_filters, build_monthly_series

    db_session.add_all([
        NetWorthSnapshot(snapshot_date=date(2026, 4, 30), total_balance=10000.0),
        NetWorthSnapshot(snapshot_date=date(2026, 5, 31), total_balance=12000.0),
    ])
    # The account existed when both snapshots were taken (#1559): one created after a snapshot is
    # added to it as a late entry, and this test is about the snapshots themselves.
    (await db_session.get(Account, "acc_a")).created_at = datetime(2026, 1, 1, 12)
    await db_session.commit()
    filters = await _cashflow_filters(db_session)
    pts = dict(await build_monthly_series(
        db_session, intent="net_worth", entity=None, date_from=date(2026, 4, 1),
        date_to=date(2026, 5, 31), filters=filters, conversion=await exact_figures.conversion(db_session),
    ))
    assert pts["2026-04"] == Money(Decimal(10000), "EUR")
    assert pts["2026-05"] == Money(Decimal(12000), "EUR")


@pytest.mark.asyncio
async def test_recent_transactions_excludes_internal_transfers(db_session, monkeypatch):
    """The transactions tool must not surface internal transfers between the user's own
    accounts as 'biggest transactions' — they are not real spending."""
    _pin_today(monkeypatch)
    await _seed(db_session)
    from app.models.transaction import Transaction
    from app.services.assistant_agent import _recent_transactions

    db_session.add(Transaction(
        id="itx_big", account_id="acc_a", booking_date=date(2026, 6, 11), amount=-5000.0,
        currency="EUR", counterparty_name="Own Savings", is_internal_transfer=True,
    ))
    await db_session.commit()
    txns = await _recent_transactions(db_session, min_amount=Decimal(100))
    assert txns and all("Own Savings" not in (t["name"] or "") for t in txns)


@pytest.mark.asyncio
async def test_recent_transactions_scoping(db_session, monkeypatch):
    """The transactions tool can scope by date range and absolute-amount bounds, so the
    model can find a specific payment or list a period's items — not just the latest few."""
    _pin_today(monkeypatch)
    await _seed(db_session)
    from app.services.assistant_agent import _recent_transactions

    # Absolute-amount lower bound: the ≥€100 items are the −100 grocery and the +2000 salary.
    big = await _recent_transactions(db_session, min_amount=Decimal(100))
    assert sorted(abs(r["amount"].amount) for r in big) == [100, 2000]
    # Date range + category: only June groceries, not the May one.
    june = await _recent_transactions(
        db_session, category="Groceries", date_from=date(2026, 6, 1), date_to=date(2026, 6, 30)
    )
    assert {r["amount"].amount for r in june} == {-100, -50}
    # Upper bound.
    small = await _recent_transactions(db_session, max_amount=Decimal(60))
    assert {r["amount"].amount for r in small} == {-50, -30}
    # order="amount" ranks by absolute value (biggest first) — so "biggest transactions"
    # finds the actual largest, not the newest (the old date-ordered default would miss them).
    biggest = await _recent_transactions(db_session, order="amount", limit=3)
    assert [abs(r["amount"].amount) for r in biggest] == [2000, 100, 80]


@pytest.mark.asyncio
async def test_net_worth_before_the_first_snapshot_is_calculated_not_clamped(db_session, monkeypatch):
    """A date before the earliest snapshot is calculated for its own day (#1559), never answered
    with that snapshot's figure: the clamp put a later net worth under an earlier date. With
    nothing known on that day there is no figure at all — not the snapshot, and not a 0."""
    _pin_today(monkeypatch)
    from app.api.v1.endpoints._dashboard_helpers import _net_worth_as_of_in_base
    from app.models.net_worth_snapshot import NetWorthSnapshot

    db_session.add(NetWorthSnapshot(snapshot_date=date(2026, 5, 31), total_balance=25000.0))
    await db_session.commit()
    value, as_of = await _net_worth_as_of_in_base(db_session, date(2026, 3, 1))
    assert value is None
    assert as_of == date(2026, 3, 1)


@pytest.mark.asyncio
async def test_recent_brief_is_populated(db_session, monkeypatch):
    """The grounding brief must actually render. It silently returned '' for real data
    because a column labelled 't' collided with SQLAlchemy's Row.t accessor — so none of
    the snapshot (baseline, net worth, top category) ever reached the model."""
    _pin_today(monkeypatch)
    # The typical month's spending is the Safe-to-spend card's burn, which reads the dashboard's
    # own clock: pinned too, or its six months slide past the seeded ones as the real date moves.
    monkeypatch.setattr("app.api.v1.endpoints.dashboard.today_local", lambda: _TODAY)
    await _seed(db_session)
    # And the burn counts only months the ledger saw whole (#1622): `_seed` begins on 8 May, so a
    # booking on 1 May puts that month inside it.
    db_session.add(
        Transaction(
            id="t_may_first", account_id="acc_a", booking_date=date(2026, 5, 1),
            value_date=date(2026, 5, 1), amount=-20.0, currency="EUR",
            counterparty_name="Bakery", is_internal_transfer=False,
        )
    )
    await db_session.commit()
    from app.services.assistant_agent import _recent_brief

    brief = await _recent_brief(db_session, _TODAY, share_transactions=True)
    assert brief.strip(), "brief must not be empty"
    assert "typical month" in brief
    assert "net worth" in brief
    assert "biggest category this month" in brief


@pytest.mark.asyncio
async def test_net_worth_includes_investments_and_assets(db_session, monkeypatch):
    """'What's my net worth?' today must include investments, crypto and manual
    assets minus liabilities — not just account balances — and match the figure the
    daily snapshot would store (else net-worth-trend shows a fake cliff vs history)."""
    _pin_today(monkeypatch)
    from app.api.v1.endpoints._dashboard_helpers import _net_worth_as_of_in_base
    from app.services.sync_service import compute_net_worth_eur

    db_session.add(Account(
        id="acc_nw", iban="NL00NETWORTH00001", name="Main", balance=2500.0,
        currency="EUR", is_active=True, is_manual=False, is_own_account=True,
    ))
    db_session.add(Investment(
        id="inv_nw", name="World ETF", kind="etf", current_value=10000.0,
        currency="EUR", is_active=True,
    ))
    db_session.add_all([
        ManualAsset(id="ast_h", name="House", kind="property", current_value=300000.0, currency="EUR", is_active=True),
        ManualAsset(id="ast_m", name="Mortgage", kind="mortgage", current_value=200000.0, currency="EUR", is_active=True),
    ])
    await db_session.commit()

    # 2500 (account) + 10000 (ETF) + 300000 (house) − 200000 (mortgage) = 112500
    nw, _as_of = await _net_worth_as_of_in_base(db_session, _TODAY)
    assert nw == Money(Decimal(112500), "EUR")
    assert float(nw.amount) == pytest.approx(await compute_net_worth_eur(db_session))


@pytest.mark.asyncio
async def test_compare_custom_date_ranges(db_session, monkeypatch):
    """compare must accept explicit ISO ranges per side ('June vs May', 'March 2024 vs
    March 2023'); previously a non-named period dropped its dates and hit TOOL_ERROR."""
    _pin_today(monkeypatch)
    await _seed(db_session)
    await _reach_all_of_may(db_session)
    from app.services import assistant_agent

    monkeypatch.setattr(
        "app.services.llm_providers.active_config", lambda: ("openai", "k", "gpt-4o-mini")
    )
    captured: dict[str, object] = {}

    async def fake_chat(*args, **kwargs):
        msgs = kwargs["messages"]
        tool_results = [m for m in msgs if str(m["content"]).startswith("TOOL_RESULT")]
        if tool_results:  # the compare result is in; finish.
            captured["cmp"] = json.loads(str(tool_results[-1]["content"])[len("TOOL_RESULT: "):])
            return json.dumps({"final": {"reply": "June was higher than May."}})
        return json.dumps({"tool": "compare", "args": {
            "intent": "expense_total",
            "period_a": "custom", "date_from_a": "2026-06-01", "date_to_a": "2026-06-30",
            "period_b": "custom", "date_from_b": "2026-05-01", "date_to_b": "2026-05-31",
        }})

    monkeypatch.setattr("app.services.llm_providers.chat_completion", fake_chat)
    result = await assistant_agent.run_agent(
        db_session, [{"role": "user", "content": "compare June vs May spending"}], "en"
    )
    assert result.source == "llm"
    cmp = captured["cmp"]
    assert cmp["a"]["value"] == 180.0  # June: 100 + 50 + 30
    assert cmp["b"]["value"] == 80.0   # May: 80
    assert cmp["delta"] == 100.0
    assert cmp["pct"] == 125.0


@pytest.mark.asyncio
async def test_prepare_caps_conversation_history(db_session, monkeypatch):
    """A long chat must not replay unbounded history to the provider; only the most
    recent messages are sent, and the latest user turn is always preserved."""
    _pin_today(monkeypatch)
    await _seed(db_session)
    from app.core.config import get_settings
    from app.services import assistant_agent

    # With sharing on the whole history goes; with it off only the reader's questions (#1567).
    monkeypatch.setattr(get_settings(), "ASSISTANT_SHARE_TRANSACTIONS", True)
    msgs = [
        {"role": "user" if i % 2 == 0 else "assistant", "content": f"m{i}"}
        for i in range(40)
    ]
    msgs.append({"role": "user", "content": "the latest question"})
    convo, _system, _share, _ground = await assistant_agent._prepare(
        db_session, msgs, "en", date(2026, 6, 20)
    )
    assert len(convo) == assistant_agent._MAX_HISTORY_MESSAGES
    assert convo[-1]["content"] == "the latest question"


@pytest.mark.asyncio
async def test_prepare_sends_no_earlier_answer_with_sharing_off(db_session, monkeypatch):
    """A local answer comes back in the history as plain text with the shop in it; with the
    transactions switch off no earlier assistant turn leaves, only the reader's questions (#1567)."""
    _pin_today(monkeypatch)
    await _seed(db_session)
    from app.core.config import get_settings
    from app.services import assistant_agent

    monkeypatch.setattr(get_settings(), "ASSISTANT_SHARE_TRANSACTIONS", False)
    msgs = [
        {"role": "user", "content": "who did I pay the most?"},
        {"role": "assistant", "content": "top merchant: 312 Bakkerij Stroop"},
        {"role": "user", "content": "and last month?"},
    ]
    convo, _system, share, _ground = await assistant_agent._prepare(
        db_session, msgs, "en", date(2026, 6, 20)
    )
    assert share is False
    assert all(m["role"] == "user" for m in convo)
    assert "Bakkerij Stroop" not in " ".join(m["content"] for m in convo)
    # One turn, the earlier question marked as answered so the model does not answer it again.
    assert convo == [{
        "role": "user",
        "content": "Earlier questions in this conversation, already answered (context only; do not "
        "answer them again):\n- who did I pay the most?\n\nCurrent question: and last month?",
    }]


def test_resolve_model_tiers_raw_and_default() -> None:
    """S7: ASSISTANT_MODEL accepts a tier keyword (resolved per provider), a raw id (verbatim),
    or empty (provider default)."""
    from app.services.llm_providers import resolve_model

    assert resolve_model("anthropic", "fast") == "claude-haiku-4-5-20251001"
    assert resolve_model("anthropic", "balanced") == "claude-sonnet-4-6"
    assert resolve_model("anthropic", "powerful") == "claude-opus-4-8"
    assert resolve_model("openai", "balanced") == "gpt-4o"
    assert resolve_model("anthropic", "claude-custom-raw") == "claude-custom-raw"  # escape hatch
    assert resolve_model("anthropic", "") == "claude-haiku-4-5-20251001"  # default


# ── Ollama (on-box / local) provider ────────────────────────────────────────────


def _ollama_settings(**over: object) -> SimpleNamespace:
    base = {
        "ASSISTANT_PROVIDER": "ollama",
        "ASSISTANT_MODEL": "llama3.1",
        "ASSISTANT_OLLAMA_URL": "http://localhost:11434",
        "ASSISTANT_API_KEY": "",
        "ASSISTANT_API_KEY_ANTHROPIC": "",
        "ASSISTANT_API_KEY_OPENAI": "",
        "BALANCE_DEPLOYMENT": "selfhost",
    }
    base.update(over)
    return SimpleNamespace(**base)


def test_active_config_ollama_needs_model_not_key(monkeypatch):
    """Ollama needs a model (no key); the api_key slot carries the server base URL."""
    from app.services import llm_providers

    # Model set, no key required → enabled; api_key slot holds the normalised URL.
    monkeypatch.setattr(
        llm_providers, "get_settings",
        lambda: _ollama_settings(ASSISTANT_OLLAMA_URL="http://localhost:11434/"),
    )
    assert llm_providers.active_config() == ("ollama", "http://localhost:11434", "llama3.1")

    # No model → not configured (Ollama has no default model).
    monkeypatch.setattr(
        llm_providers, "get_settings", lambda: _ollama_settings(ASSISTANT_MODEL="")
    )
    assert llm_providers.active_config() is None

    # Empty URL falls back to the default localhost endpoint.
    monkeypatch.setattr(
        llm_providers, "get_settings", lambda: _ollama_settings(ASSISTANT_OLLAMA_URL="")
    )
    assert llm_providers.active_config() == ("ollama", "http://localhost:11434", "llama3.1")


@pytest.mark.asyncio
async def test_ollama_chat_completion(monkeypatch):
    """chat_completion(ollama) POSTs to {url}/v1/chat/completions and returns the content."""
    import httpx

    from app.services import llm_providers

    seen: dict[str, object] = {}

    async def fake_request(self, method, url, **kwargs):
        seen["url"] = url
        seen["json"] = kwargs.get("json")
        req = httpx.Request(method, url)
        return httpx.Response(
            200, json={"choices": [{"message": {"content": '{"tool":"query"}'}}]}, request=req
        )

    monkeypatch.setattr(httpx.AsyncClient, "request", fake_request)
    out = await llm_providers.chat_completion(
        "ollama", "http://localhost:11434", "llama3.1",
        system="s", messages=[{"role": "user", "content": "hi"}], json_mode=True,
    )
    assert out == '{"tool":"query"}'
    assert seen["url"] == "http://localhost:11434/v1/chat/completions"
    assert seen["json"]["model"] == "llama3.1"
    assert seen["json"]["format"] == "json"


@pytest.mark.asyncio
async def test_ollama_list_models(monkeypatch):
    """list_models(ollama) lists locally-pulled models from {url}/api/tags."""
    import httpx

    from app.services import llm_providers

    async def fake_request(self, method, url, **kwargs):
        assert url == "http://localhost:11434/api/tags"
        req = httpx.Request(method, url)
        return httpx.Response(
            200,
            json={"models": [{"name": "llama3.1:latest"}, {"name": "mistral:7b"}]},
            request=req,
        )

    monkeypatch.setattr(httpx.AsyncClient, "request", fake_request)
    found = await llm_providers.list_models("ollama", "http://localhost:11434")
    assert found == ["llama3.1:latest", "mistral:7b"]


@pytest.mark.asyncio
async def test_ollama_down_raises_so_caller_can_fall_back(monkeypatch):
    """A connection error to a down Ollama propagates as an httpx error (caught upstream
    by the agent loop, which then falls back to the local engine)."""
    import httpx

    from app.services import llm_providers

    async def fake_request(self, method, url, **kwargs):
        raise httpx.ConnectError("connection refused")

    monkeypatch.setattr(httpx.AsyncClient, "request", fake_request)
    with pytest.raises(httpx.HTTPError):
        await llm_providers.chat_completion(
            "ollama", "http://localhost:11434", "llama3.1",
            system="s", messages=[{"role": "user", "content": "hi"}],
        )


@pytest.mark.asyncio
async def test_chat_falls_back_gracefully_when_ollama_down(client, db_session, monkeypatch):
    """When Ollama is configured but unreachable, /chat degrades gracefully (no hang, no 500):
    the agent loop catches the error and returns a friendly on-box error reply."""
    _pin_today(monkeypatch)
    await _seed(db_session)
    monkeypatch.setattr(
        "app.services.llm_providers.active_config",
        lambda: ("ollama", "http://localhost:11434", "llama3.1"),
    )

    async def boom(*args, **kwargs):
        import httpx

        raise httpx.ConnectError("connection refused")

    monkeypatch.setattr("app.services.llm_providers.chat_completion", boom)
    resp = await client.post(
        "/api/v1/assistant/chat",
        json={"messages": [{"role": "user", "content": "what did I spend?"}], "locale": "en"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["source"] == "llm"
    reply = (body["reply"] or "").lower()
    assert "ollama" in reply and "couldn't reach" in reply


@pytest.mark.asyncio
async def test_ollama_models_endpoint_uses_url_not_key(client, monkeypatch):
    """POST /assistant/models for ollama probes the server URL (no API key required)."""
    async def fake_list(provider, api_key):
        assert provider == "ollama"
        assert api_key == "http://localhost:11434"
        return ["llama3.1:latest"]

    monkeypatch.setattr("app.services.llm_providers.list_models", fake_list)
    resp = await client.post(
        "/api/v1/assistant/models",
        json={"provider": "ollama", "api_key": "http://localhost:11434"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["models"] == ["llama3.1:latest"]
    assert body["error"] is None


@pytest.mark.asyncio
async def test_ollama_status_enabled_without_key(client, monkeypatch):
    """Assistant status reports enabled for ollama once a model is set — no API key needed."""
    monkeypatch.setattr(
        "app.api.v1.endpoints.assistant.get_settings",
        lambda: SimpleNamespace(
            ASSISTANT_PROVIDER="ollama", ASSISTANT_MODEL="llama3.1",
            ASSISTANT_API_KEY="", ASSISTANT_SHARE_TRANSACTIONS=True,
        ),
    )
    status = (await client.get("/api/v1/assistant/status")).json()
    assert status["llm_enabled"] is True
    assert status["provider"] == "ollama"


async def test_merchant_label_prefers_the_readable_spelling(db_session: AsyncSession):
    """A name in a sentence gets the display form, not the source text.

    The same party arrives from the bank in two spellings. The largest debit carries the
    capitals version; the label the reader gets to see in a question ought to be the readable one.
    """
    from app.services.assistant import spend_breakdown

    await _seed(db_session)

    def txn(tid: str, day: date, amount: float, name: str) -> Transaction:
        return Transaction(
            id=tid,
            account_id="acc_a",
            booking_date=day,
            value_date=day,
            amount=amount,
            currency="EUR",
            counterparty_name=name,
            is_internal_transfer=False,
        )

    db_session.add_all(
        [
            txn("cap", date(2026, 6, 2), -500.0, "AXUS NEDERLAND"),
            txn("mix", date(2026, 6, 9), -50.0, "Axus Nederland"),
        ]
    )
    await db_session.flush()

    slices = await spend_breakdown(
        db_session,
        category=None,
        date_from=date(2026, 6, 1),
        date_to=date(2026, 6, 30),
        top=8,
    )
    labels = [s["label"] for s in slices]
    assert "Axus Nederland" in labels, labels
    assert "AXUS NEDERLAND" not in labels
    # The breakdown is the report's rows (#1453), and the report keys a merchant on its cleaned bank
    # label: the two spellings are two of its rows, so two slices here, each under a display name.
    assert sum(1 for label in labels if label.lower() == "axus nederland") == 2
