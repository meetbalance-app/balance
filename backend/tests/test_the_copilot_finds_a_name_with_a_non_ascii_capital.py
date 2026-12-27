"""The copilot finds a category, an account and a merchant whose name starts with a non-ASCII
capital (#2108, item 2).

SQLite's own `lower()` and `LIKE` fold ASCII only, so 'Ölwechsel' asked as 'ölwechsel' was not
found: the answer was refused, a merchant chart drew zeros, an account balance said 0 and the
transactions tool listed every row instead of the category's. Each lookup now folds with
`unicode_lower` (Python's `str.lower`, #1969) on both sides. The clock stands at noon on
5 October 2026; each test was red on the code before the change.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money
from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction
from app.schemas.assistant import AssistantQuery
from app.services import assistant, assistant_agent, exact_figures

pytestmark = pytest.mark.asyncio

NOW = "2026-10-05 12:00:00"
ACCOUNT = "acc_2108"
OIL = "cat_2108_oil"
DECOY = "cat_2108_decoy"


def _txn(txn_id: str, day: date, amount: float, category_id: str, counterparty: str) -> Transaction:
    return Transaction(
        id=txn_id, account_id=ACCOUNT, booking_date=day, value_date=day, amount=amount,
        currency="EUR", category_id=category_id, counterparty_name=counterparty,
        is_internal_transfer=False,
    )


@pytest.fixture
async def ledger(db_session: AsyncSession) -> AsyncSession:
    """One account named 'Österreich-Konto'; the category 'Ölwechsel' (40 in September, 30 in June
    2025) with a decoy 'Ölwechsel Werkstatt' made before it; a shop 'Ärztehaus Süd' (25 in
    September); and the ledger's oldest row, 10 at an ASCII shop in March 2025."""
    db_session.add(Account(id=ACCOUNT, iban="NL91ABNA0000021081", name="Österreich-Konto",
                           balance=1234.5, currency="EUR", is_active=True, is_manual=False,
                           is_own_account=True))
    db_session.add(Category(id=DECOY, name="Ölwechsel Werkstatt", color="#64748b", icon="tag"))
    await db_session.flush()
    db_session.add(Category(id=OIL, name="Ölwechsel", color="#64748b", icon="tag", monthly_budget=50.0))
    await db_session.flush()
    db_session.add_all([
        _txn("t2108_old", date(2025, 3, 1), -10.0, "cat_groceries", "Shop 2108"),
        _txn("t2108_oil_jun", date(2025, 6, 1), -30.0, OIL, "Garage Nord"),
        _txn("t2108_oil_sep", date(2026, 9, 15), -40.0, OIL, "Garage Nord"),
        _txn("t2108_doc_sep", date(2026, 9, 20), -25.0, "cat_groceries", "Ärztehaus Süd"),
    ])
    await db_session.commit()
    return db_session


def _query(intent: str, entity: str) -> AssistantQuery:
    return AssistantQuery(intent=intent, entity=entity, period_label="custom",
                          date_from=date(2026, 9, 1), date_to=date(2026, 9, 30))


async def _series(db: AsyncSession, intent: str, entity: str) -> dict[str, Money | None]:
    return dict(await assistant.build_monthly_series(
        db, intent=intent, entity=entity, date_from=date(2026, 9, 1), date_to=date(2026, 9, 30),
        filters=await assistant._cashflow_filters(db), conversion=await exact_figures.conversion(db),
    ))


def _eur(amount: str) -> Money:
    return Money(Decimal(amount), "EUR")


# ── the deterministic copilot ───────────────────────────────────────────────────────────────────


@time_machine.travel(NOW, tick=False)
@pytest.mark.parametrize(("asked", "found"), [("ölwechsel", OIL), ("ÖLWECHSEL", OIL), ("ölwech", DECOY)])
async def test_a_category_is_found_by_its_name_in_any_case(
    ledger: AsyncSession, asked: str, found: str
) -> None:
    """The exact name first, in any case, past the decoy made before it; else the first partial."""
    assert await assistant._category_id(ledger, asked) == found


@time_machine.travel(NOW, tick=False)
async def test_a_categorys_spending_is_answered(ledger: AsyncSession) -> None:
    answer = await assistant.execute_query(ledger, _query("spend_by_category", "ölwechsel"), source="test")

    assert answer.understood is True
    assert answer.value == _eur("40")


@time_machine.travel(NOW, tick=False)
async def test_a_merchant_chart_draws_the_merchants_spending(ledger: AsyncSession) -> None:
    assert await _series(ledger, "spend_at_merchant", "ärztehaus") == {"2026-09": _eur("25")}


@time_machine.travel(NOW, tick=False)
async def test_a_cashflow_chart_of_a_category_draws_the_category(ledger: AsyncSession) -> None:
    assert await _series(ledger, "cashflow", "ölwechsel") == {"2026-09": _eur("-40")}


@time_machine.travel(NOW, tick=False)
async def test_a_spending_chart_falls_back_to_the_merchant(ledger: AsyncSession) -> None:
    assert await _series(ledger, "expenses", "ärztehaus") == {"2026-09": _eur("25")}


@time_machine.travel(NOW, tick=False)
async def test_a_categorys_breakdown_has_its_shops(ledger: AsyncSession) -> None:
    slices = await assistant.spend_breakdown(
        ledger, category="ölwechsel", date_from=date(2026, 9, 1), date_to=date(2026, 9, 30)
    )

    assert [s["label"] for s in slices] == ["Garage Nord"]


@time_machine.travel(NOW, tick=False)
async def test_an_accounts_balance_is_its_own(ledger: AsyncSession) -> None:
    answer = await assistant.execute_query(ledger, _query("account_balance", "österreich"), source="test")

    assert answer.value == _eur("1234.50")


@time_machine.travel(NOW, tick=False)
@pytest.mark.parametrize("intent", ["remaining_budget", "category_share"])
async def test_a_budget_and_a_share_name_the_category(ledger: AsyncSession, intent: str) -> None:
    answer = await assistant.execute_query(ledger, _query(intent, "ölwechsel"), source="test")

    assert answer.understood is True
    assert answer.entity == "Ölwechsel"


# ── the cloud copilot's tools and actions ───────────────────────────────────────────────────────


@time_machine.travel(NOW, tick=False)
async def test_the_transactions_tool_finds_the_merchant_and_the_category(ledger: AsyncSession) -> None:
    by_merchant = await assistant_agent._recent_transactions(ledger, merchant="ärztehaus")
    by_category = await assistant_agent._recent_transactions(ledger, category="ölwechsel")

    assert [row["name"] for row in by_merchant] == ["Ärztehaus Süd"]
    assert [row["date"] for row in by_category] == ["2026-09-15", "2025-06-01"]


@time_machine.travel(NOW, tick=False)
async def test_all_time_starts_at_the_categorys_first_row(ledger: AsyncSession) -> None:
    args = await assistant_agent._resolve_all_period(
        ledger, {"period": "all", "entity": "ölwechsel"}, date(2026, 10, 5)
    )

    assert args["date_from"] == "2025-06-01"


@time_machine.travel(NOW, tick=False)
@pytest.mark.parametrize(("kind", "params", "said"), [
    ("set_category_budget", {"category": "ölwechsel", "monthly_amount": 60}, "Budget for Ölwechsel"),
    ("rename_category", {"from": "ölwechsel", "to": "Oil change"}, "Renamed 'Ölwechsel'"),
    ("create_rule", {"category": "ölwechsel", "merchant": "Garage Nord"}, "Ölwechsel"),
    ("set_savings_goal", {"account": "österreich", "target_amount": 5000}, "Österreich-Konto"),
    ("set_savings_target_date", {"account": "österreich", "target_date": "2027-06-30"},
     "Österreich-Konto"),
])
async def test_an_action_finds_the_name_it_was_given(
    client: AsyncClient, ledger: AsyncSession, kind: str, params: dict, said: str
) -> None:
    response = await client.post("/api/v1/assistant/act", json={"kind": kind, "params": params})

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["ok"] is True, body["message"]
    assert said in body["message"]


@time_machine.travel(NOW, tick=False)
@pytest.mark.parametrize(("kind", "params", "said"), [
    ("set_category_budget", {"category": "ölwechsel", "monthly_amount": 60}, "Budget for ölwechsel"),
    ("rename_category", {"from": "ölwechsel", "to": "Oil change"}, "Renamed 'ölwechsel'"),
    ("create_rule", {"category": "ölwechsel", "merchant": "Garage Nord"}, "ölwechsel"),
])
async def test_an_action_takes_the_spelling_it_was_given(
    client: AsyncClient, ledger: AsyncSession, kind: str, params: dict, said: str
) -> None:
    """'Ölwechsel' and 'ölwechsel' both fold to the name asked: the one spelt as asked is taken, where
    an exact lookup that folds would find two and raise."""
    ledger.add(Category(id="cat_2108_lower", name="ölwechsel", color="#64748b", icon="tag"))
    await ledger.commit()

    response = await client.post("/api/v1/assistant/act", json={"kind": kind, "params": params})

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["ok"] is True, body["message"]
    assert said in body["message"]
    assert "Ölwechsel" not in body["message"]


@time_machine.travel(NOW, tick=False)
async def test_a_lookup_takes_the_spelling_it_was_given(ledger: AsyncSession) -> None:
    """The same for the answers: of 'Ölwechsel' and 'ölwechsel', 'ölwechsel' is the one asked."""
    ledger.add(Category(id="cat_2108_lower", name="ölwechsel", color="#64748b", icon="tag", monthly_budget=20.0))
    await ledger.commit()

    assert await assistant._category_id(ledger, "ölwechsel") == "cat_2108_lower"
    assert await assistant._category_id(ledger, "Ölwechsel") == OIL
    for intent in ("remaining_budget", "category_share"):
        answer = await assistant.execute_query(ledger, _query(intent, "ölwechsel"), source="test")
        assert answer.entity == "ölwechsel", intent
