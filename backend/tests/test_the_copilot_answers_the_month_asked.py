"""The copilot answers the period, the bills and the rate it was asked about (#2010).

The clock stands at noon on 10 September 2026. Groceries (Boodschappen) has a standing budget of
100 a month and nothing else is budgeted: 150 went to it in August and 20 so far in September.
"Was I over budget last month?" got September's board under August's label, so the answer that
should have said 150 % said what this month stood at. "How much are my recurring bills?" went to the
subscriptions total and left the rent out. And a period in which nothing came in had a savings rate
of 0 %, where both savings-rate cards draw a dash. Each test was red on the code before the change.
"""
from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import from_float
from app.models.account import Account
from app.models.budget_envelope import BudgetEnvelope
from app.models.category import Category
from app.models.transaction import Transaction

pytestmark = pytest.mark.asyncio

NOW = "2026-09-10 12:00:00"
ACCOUNT = "acc_2010"


def _recorded(month_key: str) -> BudgetEnvelope:
    """Groceries' row of a past month, its 100 as the month's recording writes it: a recorded past
    month without its row assigns 0, never the standing plan (#2260)."""
    return BudgetEnvelope(
        id=f"env_2010_{month_key}", month_key=month_key, category_id="cat_groceries",
        budgeted_amount=100.0,
    )


def _txn(txn_id: str, day: date, amount: float, category_id: str | None = None) -> Transaction:
    return Transaction(
        id=txn_id, account_id=ACCOUNT, booking_date=day, value_date=day, amount=amount,
        currency="EUR", category_id=category_id, counterparty_name="Shop 2010",
        is_internal_transfer=False,
    )


async def _ledger(db: AsyncSession, *rows: Transaction) -> None:
    """One linked payment account, and ``rows`` on it."""
    db.add(Account(id=ACCOUNT, iban="NL91ABNA0000020101", name="Payment 2010", balance=2000.0,
                   currency="EUR", is_active=True, is_manual=False, is_own_account=True))
    await db.flush()
    db.add_all(rows)
    await db.commit()


async def _groceries_over_in_august(db: AsyncSession) -> None:
    """The board of the module docstring: the seed's other budgets are zeroed rather than deleted,
    because other rows refer to those categories."""
    for category in (await db.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
    groceries = await db.get(Category, "cat_groceries")
    assert groceries is not None
    groceries.monthly_budget = 100.0
    # August is past, so its 100 is the row its recording wrote.
    db.add(_recorded("2026-08"))
    await _ledger(
        db,
        _txn("t2010_aug", date(2026, 8, 5), -150.0, "cat_groceries"),
        _txn("t2010_sep", date(2026, 9, 5), -20.0, "cat_groceries"),
    )


async def _ask(client: AsyncClient, question: str) -> dict:
    response = await client.post("/api/v1/assistant/ask", json={"question": question, "locale": "en"})
    assert response.status_code == 200, response.text
    return response.json()


async def _board(client: AsyncClient, month_key: str) -> dict:
    """One month's envelope board, as the Budgets screen reads it."""
    response = await client.get("/api/v1/budgets/envelopes", params={"month_key": month_key})
    assert response.status_code == 200, response.text
    return response.json()


# ── the budget of the period asked ──────────────────────────────────────────────────────────────


@time_machine.travel(NOW, tick=False)
async def test_last_month_at_150_percent_answers_150_percent(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """August's board: 150 spent of the 100 Groceries had. The answer read September's board, where
    20 is spent, and labelled it August."""
    await _groceries_over_in_august(db_session)
    answer = await _ask(client, "Was I over budget last month?")
    august = await _board(client, "2026-08")

    (row,) = august["items"]
    meter = round(row["spent_amount"] / (row["opening_balance"] + row["budgeted_amount"]) * 100)
    assert meter == 150
    assert answer["intent"] == "budget_status"
    assert answer["period_label"] == "last_month"
    assert answer["value"] == pytest.approx(meter)
    assert [(r["label"], r["amount"]) for r in answer["rows"]] == [("Boodschappen", pytest.approx(150.0))]


@time_machine.travel(NOW, tick=False)
async def test_a_span_of_months_is_read_as_welzijn_and_reports_read_it(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """July to September: 170 spent against the first month's carry-in plus the three months'
    assignments, 0 + 300, so 57 %. The answer was September's alone."""
    # July's 100 too, recorded as August's is: a recorded past month without its row assigns 0.
    db_session.add(_recorded("2026-07"))
    await _groceries_over_in_august(db_session)
    answer = await _ask(client, "Am I over budget over the last 3 months?")
    rows = [(await _board(client, month))["items"][0] for month in ("2026-07", "2026-08", "2026-09")]

    spent = sum(row["spent_amount"] for row in rows)
    ceiling = rows[0]["opening_balance"] + sum(row["budgeted_amount"] for row in rows)
    assert (spent, ceiling) == (pytest.approx(170.0), pytest.approx(300.0))
    assert answer["intent"] == "budget_status"
    assert (answer["date_from"], answer["date_to"]) == ("2026-07-01", "2026-09-10")
    assert answer["value"] == pytest.approx(round(spent / ceiling * 100))


@time_machine.travel(NOW, tick=False)
async def test_a_span_longer_than_two_years_is_refused(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """No budget screen reads more than two years (the health score's limit), and a month the board
    cannot name is a caller mistake (#1801): both refused, where both answered September's board."""
    from app.schemas.assistant import AssistantQuery
    from app.services import assistant

    await _groceries_over_in_august(db_session)
    answer = await _ask(client, "Am I over budget over the last 900 days?")
    ancient = await assistant.execute_query(
        db_session,
        AssistantQuery(intent="budget_status", period_label="custom",
                       date_from=date(1850, 1, 1), date_to=date(1850, 12, 31)),
        source="test",
    )

    assert answer["understood"] is False
    assert answer["value"] is None
    assert ancient.understood is False


# ── recurring bills ─────────────────────────────────────────────────────────────────────────────


async def _rent_and_a_subscription(_session, *, reference=None, lookback_days=400, active_only=False):  # noqa: ANN001, ANN202 - the detector's signature, faked
    def group(label: str, monthly: float, *, fixed: bool) -> SimpleNamespace:
        return SimpleNamespace(
            label=label, category_name=label, is_active=True, is_fixed_cost=fixed,
            is_subscription=not fixed, figures=SimpleNamespace(monthly_equivalent=from_float(monthly, "EUR")),
        )

    return [group("Rent", -900.0, fixed=True), group("Netflix", -15.99, fixed=False)]


@pytest.mark.parametrize(
    "question",
    ["How much are my recurring bills?", "What do my recurring charges cost?", "My recurring payments"],
)
@time_machine.travel(NOW, tick=False)
async def test_recurring_bills_are_the_fixed_costs_and_the_subscriptions(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, question: str
) -> None:
    """The rent and Netflix: 915.99 a month. The question went to the subscriptions total, 15.99."""
    monkeypatch.setattr(
        "app.services.recurring_expenses.detect_recurring_expenses", _rent_and_a_subscription
    )
    await _ledger(db_session)
    answer = await _ask(client, question)

    assert answer["intent"] == "recurring_cost"
    assert answer["entity"] is None
    assert answer["value"] == pytest.approx(915.99)
    assert [r["label"] for r in answer["rows"]] == ["Rent", "Netflix"]


@time_machine.travel(NOW, tick=False)
async def test_the_recurring_count_says_it_counts_the_subscriptions(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`recurring_count` counts the Subscriptions tab, Netflix and not the rent; its description,
    which the cloud copilot picks an intent by, said every recurring expense."""
    from app.schemas.assistant import INTENT_GLOSS

    monkeypatch.setattr(
        "app.services.recurring_expenses.detect_recurring_expenses", _rent_and_a_subscription
    )
    await _ledger(db_session)
    answer = await _ask(client, "How many subscriptions do I have?")

    assert answer["intent"] == "recurring_count"
    assert answer["value"] == 1
    assert "subscriptions" in INTENT_GLOSS["recurring_count"]
    assert "recurring expenses" not in INTENT_GLOSS["recurring_count"]


# ── the savings rate without income ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("question", "label"),
    [("What is my savings rate this month?", "this_month"), ("What was my savings rate last month?", "last_month")],
)
@time_machine.travel(NOW, tick=False)
async def test_no_income_has_no_savings_rate(
    client: AsyncClient, db_session: AsyncSession, question: str, label: str
) -> None:
    """Only money went out: no share of an income can be kept, and the cards draw a dash. The answer
    said 0 %, and it is not a figure withheld for a missing rate either."""
    await _ledger(
        db_session,
        _txn("t2010_out_aug", date(2026, 8, 5), -150.0),
        _txn("t2010_out_sep", date(2026, 9, 5), -20.0),
    )
    answer = await _ask(client, question)

    assert answer["intent"] == "savings_rate"
    assert answer["period_label"] == label
    assert answer["value"] is None
    assert answer["unconvertible_currencies"] == []
