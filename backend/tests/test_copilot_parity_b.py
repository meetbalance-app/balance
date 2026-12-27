"""#1453, part B: the copilot answers with what Balance already has.

The owner's rule of 24 September 2026: the copilot uses the same services, definitions and
endpoints as the rest of the app and keeps no version of its own; where no service exists it says
it does not know. Each test seeds one ledger with what its row of the issue needs (a tab the reader
chose, a hidden account, a linked loan, a currency without a rate, a salary-period month) and
asserts that the copilot's answer is the figure the card, the board or the endpoint gives on that
same ledger. Every row test was red on the code before. The two tests for the section "same
outcome, own code" are the exception by construction: they pin a call where a second
implementation happened to agree.

Dates are relative to the real today, so no module clock has to be pinned for an endpoint and the
copilot to agree; a test that needs a particular day pins it everywhere it is read. A test that
compares amounts runs on both bases (#1849), its ledger seeded in the base (`_seeds_in_the_base`),
so its figures are the same numbers on either.
"""
from __future__ import annotations

import calendar
import json
from collections.abc import Iterator
from datetime import date, timedelta

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.money import Money
from app.core.timezone import today_local
from app.models.account import Account
from app.models.category import Category
from app.models.exchange_rate import ExchangeRate
from app.models.investment import Investment
from app.models.manual_asset import ManualAsset
from app.models.net_worth_snapshot import NetWorthSnapshot
from app.models.recurring_tab_override import RecurringTabOverride
from app.models.transaction import Transaction
from app.schemas.assistant import AssistantAnswer, AssistantQuery
from app.services import (
    assistant,
    assistant_agent,
    budget_envelopes,
    exact_figures,
    insights,
    llm_providers,
)
from app.services.recurring_expenses import detect_recurring_expenses
from tests.conftest import USD_QUOTE, BaseCurrency
from tests.test_copilot_parity_a import the_other_at_half


def _number(figure):
    """A figure (`Money`, a plain number, or None where withheld) as a number (#1849)."""
    return float(figure.amount) if isinstance(figure, Money) else figure


#: The currency `_account`, `_txn` and `_monthly` seed in when a test names none: the base of a
#: test on both bases, the euro otherwise.
_SEEDED_IN = ["EUR"]


@pytest.fixture(autouse=True)
def _seeds_in_the_base(request: pytest.FixtureRequest) -> Iterator[None]:
    callspec = getattr(request.node, "callspec", None)
    _SEEDED_IN[0] = callspec.params.get("base_currency", "EUR") if callspec is not None else "EUR"
    yield
    _SEEDED_IN[0] = "EUR"


def _account(
    account_id: str,
    *,
    balance: float = 0.0,
    currency: str | None = None,
    kind: str | None = "checking",
    manual: bool = False,
    hidden: bool = False,
    **extra: object,
) -> Account:
    """An active account of the reader's own, synced unless `manual`."""
    return Account(
        id=account_id,
        iban=f"NL00PARB{account_id.upper()}",
        name=extra.pop("name", account_id),
        balance=balance,
        currency=currency or _SEEDED_IN[0],
        is_active=True,
        is_manual=manual,
        is_own_account=True,
        hidden_by_user=hidden,
        manual_account_kind=kind,
        **extra,
    )


def _txn(
    txn_id: str,
    account_id: str,
    day: date,
    amount: float,
    *,
    currency: str | None = None,
    name: str = "Someone",
    **extra: object,
) -> Transaction:
    return Transaction(
        id=txn_id,
        account_id=account_id,
        booking_date=day,
        value_date=day,
        amount=amount,
        currency=currency or _SEEDED_IN[0],
        counterparty_name=name,
        is_internal_transfer=extra.pop("is_internal_transfer", False),
        **extra,
    )


def _monthly(
    prefix: str,
    account_id: str,
    *,
    iban: str,
    name: str,
    amount: float,
    currency: str | None = None,
    count: int = 4,
    last: date | None = None,
) -> list[Transaction]:
    """`count` charges thirty days apart, the last one on `last` (today when not given)."""
    end = last or today_local()
    return [
        _txn(
            f"{prefix}{i}", account_id, end - timedelta(days=30 * i), amount,
            currency=currency, name=name, counterparty_iban=iban,
        )
        for i in range(count)
    ]


async def _ask(
    db: AsyncSession, intent: str, date_from: date, date_to: date, *, label: str = "custom"
) -> AssistantAnswer:
    query = AssistantQuery(intent=intent, period_label=label, date_from=date_from, date_to=date_to)
    return await assistant.execute_query(db, query, source="test")


def _card_tab(item: dict) -> str:
    """The subscriptions card's rule (`frontend/src/lib/recurring-tab.ts`) over the rows it reads."""
    if item["tab_override"] in ("subscriptions", "fixed"):
        return str(item["tab_override"])
    if item["is_fixed_cost"]:
        return "fixed"
    if item["is_subscription"]:
        return "subscriptions"
    return "fixed"


def _card_total(items: list[dict]) -> float | None:
    """The card's `sumOrNull`: no total at all when one amount could not be converted."""
    amounts = [item["monthly_equivalent"] for item in items]
    return None if any(amount is None for amount in amounts) else sum(amounts)


async def _subscriptions_tab(client: AsyncClient) -> list[dict]:
    """The active rows the subscriptions card files under Subscriptions."""
    items = (await client.get("/api/v1/dashboard/recurring")).json()
    return [item for item in items if item["is_active"] and _card_tab(item) == "subscriptions"]


# ── Same outcome, own code ───────────────────────────────────────────────────────────────────────


async def test_the_period_totals_are_the_dashboards(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """`_sum_over` is `money_agg.sum_amount_in_base` and the cashflow answer is
    `cashflow.compute_cashflow_in_base`.

    One month holding a split, a refund, an internal transfer and a hidden account: the split
    changes no total, the refund is money in, the transfer is in neither, and a payment from an
    account the reader hid is in no cashflow figure (#1621). The copilot's three figures, and the
    three rows of its month summary, are the summary's KPI row.
    """
    today = today_local()
    first = today.replace(day=1)
    db_session.add_all([_account("sumchk"), _account("sumhid", hidden=True)])
    await db_session.flush()
    db_session.add_all([
        _txn("sum_pay", "sumchk", today, 2500.0, name="Parity Employer"),
        _txn(
            "sum_split", "sumchk", today, -120.0, name="Parity Market",
            category_id="cat_groceries",
            splits=[
                {"category_id": "cat_groceries", "amount": -80.0},
                {"category_id": "cat_uncategorized", "amount": -40.0},
            ],
        ),
        _txn("sum_refund", "sumchk", today, 30.0, name="Parity Market", category_id="cat_groceries"),
        _txn("sum_move", "sumchk", today, -500.0, name="Parity Savings", is_internal_transfer=True),
        _txn("sum_hidden", "sumhid", today, -60.0, name="Parity Bakery"),
    ])
    await db_session.commit()

    kpis = (await client.get("/api/v1/dashboard/summary")).json()
    income = await _ask(db_session, "income_total", first, today, label="this_month")
    expenses = await _ask(db_session, "expense_total", first, today, label="this_month")
    net = await _ask(db_session, "cashflow", first, today, label="this_month")
    month = await _ask(db_session, "month_summary", first, today, label="this_month")
    rows = {row.key: _number(row.amount) for row in month.rows if row.key}

    # 2500 + 30 - 120: the hidden account's 60 is in no cashflow figure (#1621); it read 2350.
    assert kpis["cashflow_month"] == pytest.approx(2410.0)
    assert _number(income.value) == pytest.approx(kpis["total_income_month"])
    assert _number(expenses.value) == pytest.approx(kpis["total_expenses_month"])
    assert _number(net.value) == pytest.approx(kpis["cashflow_month"])
    assert (rows["income"], rows["expenses"], rows["net"]) == pytest.approx(
        (kpis["total_income_month"], kpis["total_expenses_month"], kpis["cashflow_month"])
    )


async def test_average_spend_is_the_safe_to_spend_cards_monthly_burn(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """`_monthly_baseline(income=False)` gave way to the card's own `monthly_burn`."""
    today = today_local()
    first = today.replace(day=1)
    db_session.add(_account("burnchk", balance=1000.0))
    await db_session.flush()
    month_start = first
    for back, amount in enumerate((-300.0, -450.0, -600.0), start=1):
        month_start = (month_start - timedelta(days=1)).replace(day=1)
        db_session.add(_txn(f"burn{back}", "burnchk", month_start + timedelta(days=4), amount))
    await db_session.commit()

    card = (await client.get("/api/v1/dashboard/safe-to-spend")).json()
    answer = await _ask(db_session, "average_spend", first, today, label="this_month")

    assert card["monthly_burn"] is not None
    assert _number(answer.value) == pytest.approx(card["monthly_burn"])


# ── Row 9: subscriptions ─────────────────────────────────────────────────────────────────────────


async def test_row9_the_subscription_answers_are_the_cards_tab(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """`subscriptions_total`, `recurring_count`, `biggest_subscription` and the `recurring` tool
    file a charge where the subscriptions card does (the reader's own choice first) and total what
    that tab totals. The tool read the two detector flags, and nested its extremes where the
    sharing-off filter could not reach their names."""
    today = today_local()
    db_session.add(_account("subchk", balance=500.0))
    await db_session.flush()
    db_session.add_all([
        *_monthly("suba", "subchk", iban="NL00PSUBA000000009", name="Parity Streamflix", amount=-12.99),
        *_monthly("subb", "subchk", iban="NL00PSUBB000000009", name="Parity Energie", amount=-95.0),
        *_monthly("subc", "subchk", iban="NL00PSUBC000000009", name="Parity Gym", amount=-30.0),
    ])
    # The reader moved the energy contract to Subscriptions and the gym to Fixed costs.
    await db_session.merge(
        RecurringTabOverride(key_kind="iban", key_value="NL00PSUBB000000009", tab="subscriptions")
    )
    await db_session.merge(
        RecurringTabOverride(key_kind="iban", key_value="NL00PSUBC000000009", tab="fixed")
    )
    await db_session.commit()

    tab = await _subscriptions_tab(client)
    total = await _ask(db_session, "subscriptions_total", today, today)
    count = await _ask(db_session, "recurring_count", today, today)
    biggest = await _ask(db_session, "biggest_subscription", today, today)
    listed = exact_figures.json_numbers(await assistant_agent._recurring_list(db_session, today))

    keys = {item["key_value"] for item in tab}
    assert "NL00PSUBB000000009" in keys, "the reader's choice files the energy contract here"
    assert "NL00PSUBC000000009" not in keys, "and takes the gym out"
    assert _number(total.value) == pytest.approx(_card_total(tab))
    assert count.value == len(tab)
    assert _number(biggest.value) == pytest.approx(max(item["monthly_equivalent"] for item in tab))
    assert listed["total_monthly_subscriptions"] == pytest.approx(_card_total(tab))
    assert sum(1 for item in listed["items"] if item["tab"] == "subscriptions") == len(tab)
    assert "Parity" not in str(assistant_agent._without_counterparties(listed)), (
        "with sharing off no counterparty name reaches the provider"
    )


async def test_row9_a_subscription_without_a_rate_withholds_the_total_as_the_card_does(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """An amount nobody could convert is not zero: the card prints no total over it, and the
    copilot's total, superlative and tool total are withheld with it. `float(None)` raised here."""
    today = today_local()
    db_session.add_all([_account("subeur2", balance=500.0), _account("subchf2", currency="CHF")])
    await db_session.flush()
    db_session.add_all([
        *_monthly("sube", "subeur2", iban="NL00PSUBE000000009", name="Parity Streamflix", amount=-12.99),
        *_monthly(
            "subf", "subchf2", iban="CH00PSUBF000000009", name="Parity Swiss Cloud",
            amount=-9.0, currency="CHF",
        ),
    ])
    await db_session.merge(
        RecurringTabOverride(key_kind="iban", key_value="NL00PSUBE000000009", tab="subscriptions")
    )
    await db_session.merge(
        RecurringTabOverride(key_kind="iban", key_value="CH00PSUBF000000009", tab="subscriptions")
    )
    await db_session.commit()

    tab = await _subscriptions_tab(client)
    total = await _ask(db_session, "subscriptions_total", today, today)
    biggest = await _ask(db_session, "biggest_subscription", today, today)
    listed = exact_figures.json_numbers(await assistant_agent._recurring_list(db_session, today))

    assert len(tab) == 2
    assert _card_total(tab) is None, "the card prints no total over an amount it cannot convert"
    assert total.value is None
    assert "CHF" in total.unconvertible_currencies
    assert biggest.value is None
    assert listed["total_monthly_subscriptions"] is None


# ── Row 10: my balance, the account list ─────────────────────────────────────────────────────────


async def test_row10_my_balance_and_the_account_list_are_the_dashboards(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """With no account named, "my balance" is the Safe-to-spend buffer, and the list is `GET
    /accounts`: an account the reader hid is not listed, and savings, the card and the linked loan
    are not in the total. The copilot's own walk counted savings and listed the hidden account."""
    today = today_local()
    db_session.add_all([
        _account("balchk", balance=1000.0, name="Parity Current"),
        _account("balhid", balance=700.0, name="Parity Hidden", hidden=True),
        _account("balsav", balance=5000.0, name="Parity Savings", kind="savings"),
        _account("balcard", balance=-250.0, name="Parity Card", kind="card"),
        _account(
            "balloan", balance=-150000.0, name="Parity Mortgage", kind="debt", balance_source="provider"
        ),
    ])
    await db_session.commit()

    card = (await client.get("/api/v1/dashboard/safe-to-spend")).json()
    listed = (await client.get("/api/v1/accounts")).json()
    balance = await _ask(db_session, "account_balance", today.replace(day=1), today)
    accounts = await _ask(db_session, "account_list", today.replace(day=1), today)

    assert _number(balance.value) == pytest.approx(card["buffer"])
    assert _number(accounts.value) == pytest.approx(card["buffer"])
    assert {row.label for row in accounts.rows} == {account["name"] for account in listed}
    assert "Parity Hidden" not in {row.label for row in accounts.rows}


# ── Row 11: the wealth composition ───────────────────────────────────────────────────────────────


async def test_row11_the_wealth_composition_is_the_balance_statement(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """The `holdings` tool reads the balance statement, whose total is the dashboard's net worth:
    the linked loan and the card are debts, not money in the accounts line."""
    today = today_local()
    db_session.add_all([
        _account("hldchk", balance=2000.0),
        _account("hldsav", balance=5000.0, kind="savings"),
        _account("hldcard", balance=-250.0, kind="card"),
        _account("hldloan", balance=-150000.0, kind="debt", balance_source="provider"),
        Investment(
            id="hld_inv", name="Parity World ETF", kind="etf", current_value=10000.0,
            currency=base_currency, is_active=True,
        ),
        ManualAsset(
            id="hld_house", name="Parity House", kind="property", current_value=300000.0,
            currency=base_currency, is_active=True,
        ),
        ManualAsset(
            id="hld_loan", name="Parity Car Loan", kind="loan", current_value=20000.0,
            currency=base_currency, is_active=True,
        ),
    ])
    await db_session.commit()

    summary = (await client.get("/api/v1/dashboard/summary")).json()
    holdings = exact_figures.json_numbers(await assistant_agent._holdings(db_session, today))
    assets = {line["label"]: line["value"] for line in holdings["assets"]}
    liabilities = {line["label"]: line["value"] for line in holdings["liabilities"]}

    assert holdings["net_worth"] == pytest.approx(summary["net_worth"])
    assert holdings["total_assets"] - holdings["total_liabilities"] == pytest.approx(summary["net_worth"])
    assert liabilities["Loan accounts"] == pytest.approx(150000.0), "the linked loan is a debt"
    assert liabilities["Credit cards"] == pytest.approx(250.0)
    assert assets["Cash & bank"] == pytest.approx(2000.0), "and neither is money held"


# ── Row 12: time to a goal ───────────────────────────────────────────────────────────────────────


async def test_row12_time_to_goal_reads_the_goal_card(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """The gap is the card's goal in the base minus its converted balance and the pace is the card's
    `recent_monthly_rate`. The copilot set the goal in the base against a balance in another currency."""
    today = today_local()
    other, rate = the_other_at_half(base_currency)
    db_session.add_all([
        rate,
        _account(
            "goalusd", balance=2000.0, currency=other, kind="savings", manual=True,
            name="Parity Foreign Goal", savings_goal=5000.0,
        ),
    ])
    await db_session.flush()
    db_session.add_all([
        _txn(f"goalin{i}", "goalusd", today - timedelta(days=10 + 30 * i), 300.0, currency=other)
        for i in range(3)
    ])
    await db_session.commit()

    (goal,) = (await client.get("/api/v1/dashboard/savings-goals")).json()
    answer = await _ask(db_session, "time_to_goal", today.replace(day=1), today)
    rows = {row.key: _number(row.amount) for row in answer.rows}
    remaining = goal["goal"] - goal["current_balance"]

    assert rows["remaining"] == pytest.approx(remaining)
    assert rows["monthly_savings"] == pytest.approx(goal["recent_monthly_rate"])
    assert _number(answer.value) == pytest.approx(round(remaining / goal["recent_monthly_rate"], 1))


# ── Row 13: the net-worth change ─────────────────────────────────────────────────────────────────


async def test_row13_the_net_worth_change_carries_the_date_of_its_base(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """Asked about three months back while the first snapshot is younger, the base is calculated
    for that day from the bookings (#1559) and dated that day, in the summary and in the copilot
    alike. Before #1559 it was the first snapshot, and the copilot called a change since then a
    change over three months."""
    today = today_local()
    past = today.replace(day=1)
    for _ in range(3):
        past = (past - timedelta(days=1)).replace(day=1)
    first_snapshot = today - timedelta(days=20)
    db_session.add_all([
        _account("trendchk", balance=2500.0),
        NetWorthSnapshot(snapshot_date=first_snapshot, total_balance=1000.0),
    ])
    await db_session.flush()
    db_session.add_all([
        _txn("trend_opening", "trendchk", past - timedelta(days=10), 2200.0),
        _txn("trend_since", "trendchk", past + timedelta(days=5), 300.0),
    ])
    await db_session.commit()

    summary = (
        await client.get(
            "/api/v1/dashboard/summary",
            params={"from_date": (past + timedelta(days=1)).isoformat(), "to_date": today.isoformat()},
        )
    ).json()
    answer = await _ask(db_session, "net_worth_trend", today.replace(day=1), today, label="this_month")

    assert summary["net_worth_delta_since"] == past.isoformat()
    assert _number(answer.value) == pytest.approx(summary["net_worth_delta_month"])
    assert _number(answer.value) == pytest.approx(300.0), "the balance walked back to the base"
    assert answer.as_of is None, "the base is the day asked for, so there is no other date to name"


# ── Row 14: the explanation's one-offs ───────────────────────────────────────────────────────────


async def test_row14_the_largest_one_offs_are_ranked_in_the_base(db_session: AsyncSession, base_currency: BaseCurrency) -> None:
    """The one-offs are `_extreme_in_base`, the ranking `biggest_expense` answers with. The copilot
    took the 25 largest by their own-currency amount, so the pound never entered the set."""
    today = today_local()
    db_session.add_all([
        # With its ECB quote: a rate typed without one is withheld, as on the dashboard (#1849).
        ExchangeRate(currency="GBP", rate=1.25, quote="0.8", source="ecb"),
        ExchangeRate(currency="USD", rate=1 / float(USD_QUOTE), quote=str(USD_QUOTE), source="ecb"),
        _account("oneeur", balance=1000.0),
        _account("onegbp", balance=500.0, currency="GBP"),
    ])
    await db_session.flush()
    # Twenty-six at 100.00 in the base, every one larger in RAW magnitude than the pound beside them.
    db_session.add_all([_txn(f"one{i}", "oneeur", today, -100.0, name=f"Local {i}") for i in range(26)])
    # 96.00 GBP is 120.00 EUR (150.00 USD): the true largest, and twenty-seventh by raw magnitude.
    db_session.add(_txn("one_gbp", "onegbp", today, -96.0, currency="GBP", name="London Landlord"))
    await db_session.commit()

    explanation = await assistant.build_spending_explanation(
        db_session, date_from=today, date_to=today,
        filters=await assistant._cashflow_filters(db_session), conversion=await exact_figures.conversion(db_session),
    )
    explanation = exact_figures.json_numbers(explanation)
    biggest = await _ask(db_session, "biggest_expense", today, today)

    top = explanation["one_offs"][0]
    assert top["label"] == biggest.entity == "London Landlord"
    assert top["amount"] == pytest.approx(_number(biggest.value))
    assert [one["amount"] for one in explanation["one_offs"][1:]] == [100.0, 100.0]


async def test_row14_a_currency_without_a_rate_withholds_the_ranking_and_breaks_nothing(
    db_session: AsyncSession,
) -> None:
    """A ranking with an unconvertible amount in it is not a ranking, so the one-offs are withheld;
    a new recurring charge in that currency keeps its row with the amount withheld. `float(None)`
    raised on that charge and took the whole explanation with it."""
    today = today_local()
    db_session.add_all([_account("wheur", balance=1000.0), _account("whchf", currency="CHF")])
    await db_session.flush()
    db_session.add_all([
        _txn("wh_eur", "wheur", today, -50.0, name="Local shop"),
        *_monthly(
            "whcloud", "whchf", iban="CH00PWHCLOUD00009", name="Parity Swiss Cloud",
            amount=-9.0, currency="CHF", count=3,
        ),
    ])
    await db_session.commit()

    explanation = await assistant.build_spending_explanation(
        db_session, date_from=today - timedelta(days=89), date_to=today,
        filters=await assistant._cashflow_filters(db_session), conversion=await exact_figures.conversion(db_session),
    )
    explanation = exact_figures.json_numbers(explanation)

    assert explanation["one_offs"] is None
    assert [row for row in explanation["new_recurring"] if row["monthly"] is None]


# ── Row 15: insights ─────────────────────────────────────────────────────────────────────────────


async def test_row15_price_creep_is_the_cards_year_over_year(db_session: AsyncSession, base_currency: BaseCurrency) -> None:
    """Price creep compares `monthly_equivalent` with `monthly_equivalent_year_ago`, the pair the
    subscriptions card reads. Its own medians made this bill 30 to 36 (+20%) where the card says
    30 to 33 (+10%): the recent level has not settled far enough from the median to be the price."""
    reference = date(2026, 6, 1)
    db_session.add(_account("creepchk"))
    await db_session.flush()
    for i in range(13):
        month = 5 + i
        booking = date(2025 + (month - 1) // 12, (month - 1) % 12 + 1, 15)
        amount = -30.0 if i < 4 else (-33.0 if i < 8 else -36.0)
        db_session.add(_txn(
            f"creep{i}", "creepchk", booking, amount, name="Parity Waterworks",
            sepa_mandate_ref="MND-PARITY-1453",
        ))
    await db_session.commit()

    groups = await detect_recurring_expenses(db_session, reference=reference)
    group = next(g for g in groups if g.mandate_ref == "MND-PARITY-1453")
    found = await insights.detect_insights(db_session, reference=reference, limit=12)
    creep = next(item for item in found if item.kind == "price_creep")

    assert group.figures is not None and group.figures.monthly_equivalent_year_ago is not None
    now, then = group.figures.monthly_equivalent.amount, group.figures.monthly_equivalent_year_ago.amount
    rise = float((now - then) / then)
    assert creep.evidence["new_amount"] == pytest.approx(float(now))
    assert creep.evidence["old_amount"] == pytest.approx(float(then))
    assert creep.metric == pytest.approx(round(rise * 100, 1))


async def test_row15_a_recurring_charge_without_a_rate_breaks_no_insight(
    db_session: AsyncSession,
) -> None:
    """A new and a stopped charge in a currency without a rate: no claim is made about either, and
    every other insight still arrives. `abs(None)` raised and took all of them down."""
    today = today_local()
    db_session.add(_account("insichf", currency="CHF"))
    await db_session.flush()
    db_session.add_all([
        *_monthly(
            "insnew", "insichf", iban="CH00PINSNEW000009", name="Parity Swiss New",
            amount=-20.0, currency="CHF", count=3,
        ),
        *_monthly(
            "insold", "insichf", iban="CH00PINSOLD000009", name="Parity Swiss Old",
            amount=-20.0, currency="CHF", count=5, last=today - timedelta(days=150),
        ),
    ])
    await db_session.commit()

    groups = await detect_recurring_expenses(db_session, reference=today)
    found = await insights.detect_insights(db_session, reference=today, limit=12)

    assert sorted(g.unconvertible_currency or "" for g in groups) == ["CHF", "CHF"]
    assert not [item for item in found if item.kind in ("new_recurring", "dormant_recurring")]
    assert all("nan" not in item.detail.lower() for item in found)


# ── Row 16: the currency named beside a withheld figure ──────────────────────────────────────────


async def test_row16_the_currency_named_beside_a_withheld_figure_is_one_the_conversion_lacks(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """`assistant._currencies_without_rate`: a held currency the copilot's one conversion has no quote
    or price for, an investment's included, which on this ledger the summary names too. The copilot
    asked transactions and accounts only, and named nothing."""
    today = today_local()
    db_session.add_all([
        # The dollar's quote, as every dollar installation holds it: a base without its own quote
        # withholds every other currency, and the copilot names the base beside them.
        ExchangeRate(currency="USD", rate=1 / float(USD_QUOTE), quote=str(USD_QUOTE), source="ecb"),
        _account("fxchk", balance=1000.0),
        Investment(
            id="fx_inv", name="Parity Swiss Fund", kind="etf", current_value=5000.0,
            currency="CHF", is_active=True,
        ),
    ])
    await db_session.commit()

    summary = (await client.get("/api/v1/dashboard/summary")).json()
    answer = await _ask(db_session, "net_worth", today, today)

    assert summary["net_worth"] is None
    assert answer.value is None
    assert answer.unconvertible_currencies == summary["fx_estimate_currencies"] == ["CHF"]


# ── Row 17: a listed transaction ─────────────────────────────────────────────────────────────────


async def test_row17_a_listed_transaction_carries_its_currency(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """The `transactions` tool sends the amount with its currency, as the transaction endpoint
    does. Without it the model read 900 AED as EUR 900."""
    today = today_local()
    db_session.add(_account("txaed", currency="AED"))
    await db_session.flush()
    db_session.add(_txn("tx_aed", "txaed", today, -900.0, currency="AED", name="Parity Dubai Gym"))
    await db_session.commit()

    (row,) = exact_figures.json_numbers(await assistant_agent._recent_transactions(db_session, merchant="Parity Dubai Gym"))
    items = (await client.get("/api/v1/transactions")).json()["items"]
    listed = next(item for item in items if item["id"] == "tx_aed")

    assert (row["amount"], row["currency"]) == (listed["amount"], listed["currency"]) == (-900.0, "AED")


# ── Row 18: the bounds of a period ───────────────────────────────────────────────────────────────


@time_machine.travel("2026-09-10 12:00:00", tick=False)
async def test_row18_this_month_is_the_calendar_month_the_dashboard_opens_on(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, base_currency: BaseCurrency
) -> None:
    """With the salary cycle on, the dashboard still opens on the calendar month, the 1st to today,
    and its Income covers that (#1579). The copilot answered "this month" with the salary period the
    selector offers first, from 25 August, and counted the 100 paid on 31 August that the dashboard
    beside it did not."""
    settings = get_settings()
    monkeypatch.setattr(settings, "SALARY_CYCLE_ENABLED", True)
    monkeypatch.setattr(settings, "SALARY_DAY_AUTO", False)
    monkeypatch.setattr(settings, "SALARY_DAY", 25)
    today = today_local()
    first = today.replace(day=1)
    db_session.add(_account("salchk"))
    await db_session.flush()
    db_session.add_all([
        _txn("sal_prev", "salchk", first - timedelta(days=1), 100.0, name="Parity Client"),
        _txn("sal_now", "salchk", today, 40.0, name="Parity Client"),
    ])
    await db_session.commit()

    salary = (await client.get("/api/v1/dashboard/salary-periods", params={"count": 2})).json()[0]
    summary = (
        await client.get(
            "/api/v1/dashboard/summary",
            params={"from_date": first.isoformat(), "to_date": today.isoformat()},
        )
    ).json()
    answer = await _ask(db_session, "income_total", first, today, label="this_month")

    assert salary["from_date"] < first.isoformat(), "the salary period does not reach into August"
    assert (answer.date_from, answer.date_to) == (first, today)
    assert _number(answer.value) == pytest.approx(summary["total_income_month"])
    assert _number(answer.value) == pytest.approx(40.0)


def test_row18_a_models_own_range_ends_today_as_a_named_month_does() -> None:
    """`resolve_period` ends a month named before it is over on today; the cloud parser and the
    agent now end a range the model wrote that way too. It ran on into days that had not happened."""
    today = today_local()
    first = today.replace(day=1)
    args = {
        "intent": "expense_total", "period": "custom",
        "date_from": first.isoformat(), "date_to": (today + timedelta(days=40)).isoformat(),
    }
    named = assistant.resolve_period(f"what did I spend in {calendar.month_name[today.month]}", "en", today)
    agent_query = assistant_agent._build_query(args, today)
    llm_query = llm_providers._to_query(args, today)

    assert named[:2] == (first, today)
    assert agent_query is not None and (agent_query.date_from, agent_query.date_to) == (first, today)
    assert llm_query is not None and (llm_query.date_from, llm_query.date_to) == (first, today)


@pytest.mark.parametrize(
    ("label", "phrase"),
    [
        ("today", "what did I spend today"),
        ("yesterday", "what did I spend yesterday"),
        ("this_week", "what did I spend this week"),
        ("last_week", "what did I spend last week"),
        ("this_month", "what did I spend this month"),
        ("last_month", "what did I spend last month"),
        ("this_year", "what did I spend this year"),
        ("last_year", "what did I spend last year"),
        ("last_3_months", "what did I spend in the last 3 months"),
    ],
)
def test_row18_one_table_of_named_periods(label: str, phrase: str) -> None:
    """The cloud parser's period labels are the local parser's own table, not a second copy."""
    today = today_local()
    date_from, date_to, resolved = assistant.resolve_period(phrase, "en", today)

    assert resolved == label
    assert llm_providers._period_from_label(label, today) == (date_from, date_to)


async def test_row18_last_month_in_a_comparison_ends_where_last_month_ends(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, base_currency: BaseCurrency
) -> None:
    """On 31 March, "this month against last month" clips last month to the same elapsed span but
    never past its own end. Thirty days on from 1 February is 3 March, and March's spending was
    counted as February's."""
    pinned = date(2026, 3, 31)
    monkeypatch.setattr("app.services.assistant.today_local", lambda: pinned)
    monkeypatch.setattr("app.services.assistant_agent.today_local", lambda: pinned)
    monkeypatch.setattr("app.api.v1.endpoints._dashboard_helpers.today_local", lambda: pinned)
    db_session.add(_account("cmpchk", balance=1000.0))
    await db_session.flush()
    db_session.add_all([
        # The ledger reaches the whole of February: the tool refuses a month before that (#2108).
        _txn("cmp_jan", "cmpchk", date(2026, 1, 20), -10.0, name="January shop"),
        _txn("cmp_feb", "cmpchk", date(2026, 2, 10), -50.0, name="February shop"),
        _txn("cmp_mar", "cmpchk", date(2026, 3, 2), -70.0, name="March shop"),
    ])
    await db_session.commit()
    monkeypatch.setattr(
        "app.services.llm_providers.active_config", lambda: ("openai", "k", "gpt-4o-mini")
    )
    captured: dict[str, dict] = {}

    async def fake_chat(*_args: object, **kwargs: object) -> str:
        messages = kwargs["messages"]
        assert isinstance(messages, list)
        results = [m for m in messages if str(m["content"]).startswith("TOOL_RESULT")]
        if results:
            captured["cmp"] = json.loads(str(results[-1]["content"])[len("TOOL_RESULT: "):])
            return json.dumps({"final": {"reply": "March against February."}})
        return json.dumps({"tool": "compare", "args": {
            "intent": "expense_total", "period_a": "this_month", "period_b": "last_month",
        }})

    monkeypatch.setattr("app.services.llm_providers.chat_completion", fake_chat)
    await assistant_agent.run_agent(
        db_session, [{"role": "user", "content": "March against February"}], "en"
    )

    assert captured["cmp"]["a"]["value"] == 70.0
    assert captured["cmp"]["b"]["value"] == 50.0, "last month stops on 28 February, not on 3 March"


# ── Row 19: a budget the copilot sets ────────────────────────────────────────────────────────────


async def test_row19_a_budget_the_copilot_sets_reaches_the_board_as_the_dialogs_does(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """Through the category endpoint, so `resync_default_budget` carries the new amount into the
    open month the board holds. The copilot wrote `monthly_budget` alone and the board kept the old
    figure."""
    db_session.add_all([
        Category(id="cat_p19_copilot", name="Parity Hobby Copilot", monthly_budget=200.0),
        Category(id="cat_p19_dialog", name="Parity Hobby Dialog", monthly_budget=200.0),
    ])
    await db_session.commit()
    # THE MONTH HOLDS A ROW FOR EACH, at the 200 they were given, as the last close's carry or an
    # older read left one. A GET writes none since #1643, and without the rows both would read the
    # new plan however it was set, so this would measure nothing.
    await budget_envelopes.record_month_plan(
        db_session, budget_envelopes.month_key_for_date(today_local())
    )
    await db_session.commit()
    before = (await client.get("/api/v1/budgets/envelopes")).json()
    budgeted = {item["category_id"]: item["budgeted_amount"] for item in before["items"]}
    assert budgeted["cat_p19_copilot"] == budgeted["cat_p19_dialog"] == pytest.approx(200.0)

    ok, message = await assistant_agent.execute_action(
        db_session, "set_category_budget", {"category": "Parity Hobby Copilot", "monthly_amount": 350}
    )
    response = await client.patch("/api/v1/categories/cat_p19_dialog", json={"monthly_budget": 350})
    after = (await client.get("/api/v1/budgets/envelopes")).json()
    budgeted = {item["category_id"]: item["budgeted_amount"] for item in after["items"]}

    assert ok, message
    assert response.status_code == 200, response.text
    assert budgeted["cat_p19_copilot"] == pytest.approx(budgeted["cat_p19_dialog"])
    assert budgeted["cat_p19_copilot"] == pytest.approx(350.0)


# ── Row 20: the buffer chip ──────────────────────────────────────────────────────────────────────


async def test_row20_the_buffer_chip_asks_what_its_label_says(db_session: AsyncSession, base_currency: BaseCurrency) -> None:
    """The chip's label asks whether the buffer lasts to the end of the month and is keyed on the
    chip's intent; the question it sends has to resolve to that same intent. It sent a cashflow
    question about savings."""
    today = today_local()
    db_session.add(_account("chipchk", balance=1500.0))
    await db_session.commit()

    chips = await assistant.dynamic_suggestions(db_session, today)
    chip = next(c for c in chips if c.params and c.params.get("amount") == pytest.approx(1500.0))
    parsed = await assistant.parse_question_local(db_session, chip.example, today=today)

    assert chip.intent == "safe_to_spend"
    assert parsed is not None and parsed.intent == chip.intent
