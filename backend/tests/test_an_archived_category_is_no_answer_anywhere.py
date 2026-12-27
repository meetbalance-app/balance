"""An archived category is no answer anywhere, and does not stand in the way of a live one (#2115).

#1968 made the engine step aside from an archived category, but four places still read one: a
certain answer of the external model naming it held a row back for good; the transaction writers
filed a row under it when the id came straight to the API; a rule to it hid every lower rule that
also matched; and the category suggestion proposed it ahead of a live answer.
"""
from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.category import Category
from app.models.category_memory import CategoryMemory
from app.models.rule import Rule
from app.models.transaction import Transaction
from app.services.categorization import _propagate_employer_salary, apply_categorization
from app.services.categorization_ml import CategorySuggestion
from app.services.category_memory import normalize_name, question_key

pytestmark = pytest.mark.asyncio


async def _archive(db: AsyncSession, category_id: str) -> None:
    category = await db.get(Category, category_id)
    assert category is not None
    category.is_archived = True
    await db.flush()


def _txn(id_: str, name: str, *, amount: float = -5.0, month: int = 5, description: str | None = None) -> Transaction:
    return Transaction(
        id=id_, account_id=None, booking_date=date(2026, month, 25), amount=amount, currency="EUR",
        counterparty_name=name, description=description,
    )


async def test_a_certain_model_answer_naming_an_archived_category_holds_no_row_back(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _archive(db_session, "cat_dining")
    key = question_key(None, "Bakkerij Jansen")
    assert key is not None
    answers = {key: {"category_id": "cat_dining", "certainty": "certain"}}
    monkeypatch.setattr("app.services.categorization.answers_for_veto", lambda enabled: answers)
    tx = _txn("tx_2115_veto", "Bakkerij Jansen")
    db_session.add(tx)
    await db_session.flush()

    await apply_categorization(db_session, [tx])

    assert tx.category_id == "cat_groceries", "the model's archived answer is no answer: the row is filed"


async def test_the_salary_pass_is_not_held_by_a_model_answer_naming_an_archived_category(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _archive(db_session, "cat_dining")
    employer = "IT BUILDING BV"
    keyword = _txn("sal_2115_kw", employer, amount=3000.0, month=1, description="Salaris Januari 2026")
    keyword.category_id = "cat_salary"
    plain = [
        _txn(f"sal_2115_{m}", employer, amount=3000.0, month=m, description="SEPA Overboeking") for m in (2, 3)
    ]
    db_session.add_all([keyword, *plain])
    await db_session.flush()
    key = question_key(None, employer, "SEPA Overboeking")
    assert key is not None
    answers = {key: {"category_id": "cat_dining", "certainty": "certain"}}
    monkeypatch.setattr("app.services.categorization.answers_for_veto", lambda enabled: answers)

    await _propagate_employer_salary(db_session)

    assert [t.category_id for t in plain] == ["cat_salary", "cat_salary"]


async def test_the_transaction_writers_file_no_row_under_an_archived_category(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _archive(db_session, "cat_dining")
    moved = _txn("tx_2115_write", "Bakkerij Jansen")
    moved.category_id = "cat_groceries"
    kept = _txn("tx_2115_kept", "Brasserie Oud")
    kept.category_id = "cat_dining"
    db_session.add_all([moved, kept])
    await db_session.commit()

    bulk = await client.post(
        "/api/v1/transactions/bulk-categorize",
        json={"transaction_ids": [moved.id], "category_id": "cat_dining", "remember": True},
    )
    single = await client.patch(f"/api/v1/transactions/{moved.id}", json={"category_id": "cat_dining"})
    # The row that carries it already keeps it when its own category comes back unchanged.
    same = await client.patch(f"/api/v1/transactions/{kept.id}", json={"category_id": "cat_dining"})

    assert (bulk.status_code, single.status_code) == (422, 422), (bulk.text, single.text)
    assert "cat_dining" in bulk.json()["detail"] and "cat_dining" in single.json()["detail"]
    assert same.status_code == 200, same.text
    await db_session.refresh(moved)
    await db_session.refresh(kept)
    assert (moved.category_id, moved.is_manual_override) == ("cat_groceries", False), "nothing moved"
    assert kept.category_id == "cat_dining"


async def test_a_rule_to_an_archived_category_lets_the_lower_rule_answer(db_session: AsyncSession) -> None:
    await _archive(db_session, "cat_dining")
    db_session.add_all([
        Rule(pattern="vlorp", match_field="counterparty_name", category_id="cat_dining", priority=100),
        Rule(pattern="qwyx", match_field="counterparty_name", category_id="cat_groceries", priority=10),
    ])
    fresh = _txn("tx_2115_rule", "Qwyx Vlorp")
    carried = _txn("tx_2115_carried", "Qwyx Vlorp")
    carried.category_id = "cat_dining"
    db_session.add_all([fresh, carried])
    await db_session.flush()

    await apply_categorization(db_session, [fresh, carried])

    assert fresh.category_id == "cat_groceries", "the lower rule that also matched files the row"
    assert carried.category_id == "cat_dining", "a row the archived category holds keeps it"


async def test_the_suggestion_passes_over_an_archived_category_to_the_next_source(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _archive(db_session, "cat_dining")
    db_session.add_all([
        Rule(pattern="vlorp", match_field="counterparty_name", category_id="cat_dining", priority=100),
        CategoryMemory(key_kind="name", key_value=normalize_name("Qwyx Vlorp") or "", category_id="cat_groceries"),
        CategoryMemory(key_kind="name", key_value=normalize_name("Zork Vlorp") or "", category_id="cat_dining"),
    ])
    await db_session.commit()
    monkeypatch.setattr(
        "app.services.categorization_ml.suggest_from_text",
        lambda *_a, **_k: [CategorySuggestion("cat_dining", 0.9), CategorySuggestion("cat_transport", 0.4)],
    )

    async def suggested(name: str) -> object:
        resp = await client.get("/api/v1/categories/suggest", params={"counterparty_name": name})
        assert resp.status_code == 200, resp.text
        return resp.json()

    # The rule to the archived category hides neither the live memory nor the model.
    assert (await suggested("Qwyx Vlorp"))["category_id"] == "cat_groceries"
    by_the_model = await suggested("Zork Vlorp")
    assert by_the_model["category_id"] == "cat_transport"
    assert [s["category_id"] for s in by_the_model["suggestions"]] == ["cat_transport"]
