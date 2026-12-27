"""The copilot counts, lists and acts on what it was asked (#2116).

The clock stands at noon on Friday 2 October 2026. "How many recurring payments do I have?" was
answered with the month's transaction count, where the copilot's own "recurring payments" total is
every recurring expense, fixed costs and subscriptions. With 'Food' and 'food' both on the ledger,
renaming 'FOOD' or setting its budget answered 500. And a weekly bill was a row of the upcoming
bills for each Monday still due, pushing the other bills out of the top five. Each test was red on
the code before the change; the two actions' tests on the code before #2108 item 2, which fixed
them first in this run.
"""
from __future__ import annotations

from datetime import date

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.category import Category
from app.models.recurring_tab_override import RecurringTabOverride
from app.models.transaction import Transaction
from app.schemas.assistant import INTENT_GLOSS, AssistantQuery
from app.services import assistant

pytestmark = pytest.mark.asyncio

NOW = "2026-10-02 12:00:00"
ACCOUNT = "acc_2116"
STREAMING = "NL00SUBS2116000001"
INSURANCE = "NL00FIXD2116000001"


def _txn(txn_id: str, day: date, amount: float, name: str, iban: str) -> Transaction:
    return Transaction(
        id=txn_id, account_id=ACCOUNT, booking_date=day, value_date=day, amount=amount,
        currency="EUR", counterparty_name=name, counterparty_iban=iban, is_internal_transfer=False,
    )


async def _account(db: AsyncSession) -> None:
    db.add(Account(id=ACCOUNT, iban="NL91ABNA0000021161", name="Payment 2116", balance=3000.0,
                   currency="EUR", is_active=True, is_manual=False, is_own_account=True))
    await db.flush()


async def _a_subscription_and_an_insurance(db: AsyncSession) -> None:
    """A streaming service on the 20th and an insurance on the 15th, June to September, each filed on
    its tab by the reader, so the tab is the reader's and not the detector's guess."""
    await _account(db)
    db.add_all([
        *(_txn(f"t2116_s{m}", date(2026, m, 20), -12.99, "Streamflix 2116", STREAMING) for m in range(6, 10)),
        *(_txn(f"t2116_i{m}", date(2026, m, 15), -45.0, "Insurer 2116", INSURANCE) for m in range(6, 10)),
    ])
    await db.merge(RecurringTabOverride(key_kind="iban", key_value=STREAMING, tab="subscriptions"))
    await db.merge(RecurringTabOverride(key_kind="iban", key_value=INSURANCE, tab="fixed"))
    await db.commit()


async def _ask(client: AsyncClient, question: str) -> dict:
    response = await client.post("/api/v1/assistant/ask", json={"question": question, "locale": "en"})
    assert response.status_code == 200, response.text
    return response.json()


async def _act(client: AsyncClient, kind: str, params: dict) -> dict:
    response = await client.post("/api/v1/assistant/act", json={"kind": kind, "params": params})
    assert response.status_code == 200, response.text
    return response.json()


# ── 1. how many recurring payments ──────────────────────────────────────────────────────────────


@time_machine.travel(NOW, tick=False)
@pytest.mark.parametrize("question", [
    "How many recurring payments do I have?",
    "Count my active recurring payments",
    "How many recurring bills do I have?",
])
async def test_a_count_of_recurring_payments_counts_the_fixed_costs_and_the_subscriptions(
    client: AsyncClient, db_session: AsyncSession, question: str
) -> None:
    """The insurance and the streaming service: 2, the rows of the "recurring payments" total. The
    first question was read as the transaction count (0, October's bookings so far), the other two
    as the Subscriptions count (1)."""
    await _a_subscription_and_an_insurance(db_session)
    answer = await _ask(client, question)
    total = await _ask(client, "My recurring payments")

    assert total["intent"] == "recurring_cost"
    assert sorted(row["label"] for row in total["rows"]) == ["Insurer 2116", "Streamflix 2116"]
    assert answer["value"] == len(total["rows"]) == 2
    assert answer["intent"] == "recurring_expense_count"


@time_machine.travel(NOW, tick=False)
@pytest.mark.parametrize("question", ["How many subscriptions do I have?", "Number of subscriptions I'm signed up to?"])
async def test_a_count_of_subscriptions_still_counts_the_subscriptions(
    client: AsyncClient, db_session: AsyncSession, question: str
) -> None:
    """Asked about subscriptions, the Subscriptions tab alone (#1453, #2010): the streaming service."""
    await _a_subscription_and_an_insurance(db_session)
    answer = await _ask(client, question)

    assert answer["value"] == 1
    assert answer["intent"] == "recurring_count"


@time_machine.travel(NOW, tick=False)
async def test_the_cloud_copilot_has_the_same_count(db_session: AsyncSession) -> None:
    """The cloud copilot's `query` tool runs the same intent, and its description says what it counts."""
    await _a_subscription_and_an_insurance(db_session)
    query = AssistantQuery(intent="recurring_expense_count", period_label="this_month",
                           date_from=date(2026, 10, 1), date_to=date(2026, 10, 2))
    answer = await assistant.execute_query(db_session, query, source="test")

    assert answer.understood is True
    assert answer.value == 2
    assert "fixed costs" in INTENT_GLOSS["recurring_expense_count"]
    assert "subscriptions" in INTENT_GLOSS["recurring_expense_count"]


# ── 2. two categories that differ only in letter case ───────────────────────────────────────────


async def _food_twice(db: AsyncSession) -> None:
    """'Food' and 'food': the name column is unique as written, so both can exist."""
    db.add_all([
        Category(id="cat_2116_upper", name="Food", color="#64748b", icon="tag"),
        Category(id="cat_2116_lower", name="food", color="#64748b", icon="tag"),
    ])
    await db.commit()


@time_machine.travel(NOW, tick=False)
@pytest.mark.parametrize(("asked", "taken"), [("FOOD", None), ("food", "food"), ("Food", "Food")])
async def test_a_rename_takes_one_of_two_spellings(
    client: AsyncClient, db_session: AsyncSession, asked: str, taken: str | None
) -> None:
    """The spelling asked when there is one, else one of the two; the exact lookup raised
    MultipleResultsFound on two matches and the action answered 500."""
    await _food_twice(db_session)
    body = await _act(client, "rename_category", {"from": asked, "to": "Meals 2116"})

    names = sorted((await db_session.execute(
        select(Category.name).where(Category.id.in_(("cat_2116_upper", "cat_2116_lower")))
    )).scalars())
    renamed = "Food" if names == ["Meals 2116", "food"] else "food"
    assert body["ok"] is True, body["message"]
    assert names in (["Meals 2116", "food"], ["Food", "Meals 2116"]), "one renamed, the other kept"
    assert body["message"] == f"Renamed '{renamed}' to 'Meals 2116'."
    assert taken is None or renamed == taken


@time_machine.travel(NOW, tick=False)
@pytest.mark.parametrize(("asked", "taken"), [("FOOD", None), ("food", "food"), ("Food", "Food")])
async def test_a_budget_lands_on_one_of_two_spellings(
    client: AsyncClient, db_session: AsyncSession, asked: str, taken: str | None
) -> None:
    await _food_twice(db_session)
    body = await _act(client, "set_category_budget", {"category": asked, "monthly_amount": 80})

    budgets = dict((await db_session.execute(
        select(Category.name, Category.monthly_budget)
        .where(Category.id.in_(("cat_2116_upper", "cat_2116_lower")))
    )).all())
    (budgeted,) = [name for name, amount in budgets.items() if amount]
    assert body["ok"] is True, body["message"]
    assert body["message"].startswith(f"Budget for {budgeted} set to ")
    assert budgets[budgeted] == pytest.approx(80.0)
    assert taken is None or budgeted == taken


# ── 3. a weekly bill among the upcoming bills ───────────────────────────────────────────────────

WEEKLY = "NL00WEEK2116000001"
#: Five monthly bills, June to September: due once more in October, on their day.
_MONTHLY = [(10, 10.0), (12, 12.0), (15, 14.0), (20, 16.0), (25, 18.0)]


async def _a_weekly_bill_and_monthly_ones(
    db: AsyncSession, *, weekly_currency: str = "EUR", monthly: list[tuple[int, float]] = _MONTHLY
) -> None:
    """A cleaner of 30 every Monday from 31 August, due on the four Mondays October has left (the
    5th, 12th, 19th and 26th), and the monthly bills (five of 10 to 18 unless named)."""
    await _account(db)
    if weekly_currency != "EUR":
        db.add(Account(id="acc_2116_chf", iban="CH9300762011623852957", name="Swiss 2116", balance=500.0,
                       currency=weekly_currency, is_active=True, is_manual=False, is_own_account=True))
        await db.flush()
    db.add_all([
        Transaction(
            id=f"t2116_w{day.isoformat()}", account_id=ACCOUNT if weekly_currency == "EUR" else "acc_2116_chf",
            booking_date=day, value_date=day, amount=-30.0, currency=weekly_currency,
            counterparty_name="Cleaner 2116", counterparty_iban=WEEKLY, is_internal_transfer=False,
        )
        for day in (date(2026, 8, 31), date(2026, 9, 7), date(2026, 9, 14), date(2026, 9, 21), date(2026, 9, 28))
    ])
    db.add_all([
        _txn(f"t2116_m{day}_{m}", date(2026, m, day), -amount, f"Bill {day} 2116", f"NL00MNTH2116{day:06d}")
        for day, amount in monthly
        for m in range(6, 10)
    ])
    await db.commit()


@time_machine.travel(NOW, tick=False)
async def test_a_weekly_bill_is_one_row_of_what_it_still_costs(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The cleaner once, 120 for its four Mondays, then the dearest monthly bills: the answer held
    the cleaner four times at 30 and kept one monthly bill of the five. The total is every payment
    still due either way, 120 + 70."""
    await _a_weekly_bill_and_monthly_ones(db_session)
    answer = await _ask(client, "Which bills are coming up?")

    labels = [row["label"] for row in answer["rows"]]
    assert answer["intent"] == "upcoming_bills"
    assert len(labels) == len(set(labels)), labels
    assert [(row["label"], row["amount"]) for row in answer["rows"]] == [
        ("Cleaner 2116", pytest.approx(120.0)),
        ("Bill 25 2116", pytest.approx(18.0)),
        ("Bill 20 2116", pytest.approx(16.0)),
        ("Bill 15 2116", pytest.approx(14.0)),
        ("Bill 12 2116", pytest.approx(12.0)),
    ]
    assert answer["value"] == pytest.approx(190.0)


@time_machine.travel(NOW, tick=False)
async def test_a_weekly_bill_nobody_could_convert_is_one_withheld_row(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The cleaner paid in francs, which have no rate, beside two monthly bills: one row with no
    amount, never a sum of zeros, and no total; the monthly bills keep theirs. The answer held the
    cleaner three times, the top list's last three places, where an unknown amount ranks."""
    await _a_weekly_bill_and_monthly_ones(db_session, weekly_currency="CHF", monthly=_MONTHLY[3:])
    answer = await _ask(client, "Which bills are coming up?")

    assert [(row["label"], row["amount"]) for row in answer["rows"]] == [
        ("Bill 25 2116", pytest.approx(18.0)),
        ("Bill 20 2116", pytest.approx(16.0)),
        ("Cleaner 2116", None),
    ]
    assert answer["value"] is None
    assert "CHF" in answer["unconvertible_currencies"]
