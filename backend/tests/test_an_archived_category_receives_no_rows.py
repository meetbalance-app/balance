"""An archived category receives no new rows (#1968).

Deleting a category archives it (`DELETE /categories/{id}`): it leaves every picker and the envelope
board, and the transactions it already holds keep it. The engine still filed NEW rows under it:
`load_category_ids` read every id, archived ones too, so a rule, the memory of a correction and a
shop name the reader taught all named it and won, and the salary pass kept filing an archived
Salary. Now an archived category is no answer for a row that does not already carry it: the stage
steps aside and the row waits as a question, while a row that carries it keeps it (the archive
dialog's own promise). The reader's model proposes no archived category, the external model is not
offered one, and an answer it gave before the archive is no certain answer.

A rule write names a category a row can be filed under, or is refused with a 422 that names the id:
not an unknown one, not an archived one, and not the two the picker leaves out (`cat_uncategorized`,
`cat_internal`). A system category that IS a destination (housing, other income) stays a rule's to
name. A rule to a category that was deleted later stays, marked on the Rules page, keeps its switch,
and files again when the category is brought back.
"""
from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.constants import CAT_INTERNAL, CAT_UNCATEGORIZED
from app.models.account import Account
from app.models.category import Category
from app.models.category_memory import CategoryMemory
from app.models.merchant import Merchant, MerchantAlias
from app.models.rule import Rule
from app.models.transaction import Transaction
from app.services import assistant_agent, categorization, model_answers, model_proposals, questions
from app.services.categorization import recategorize_all
from app.services.categorization_governance import latest_decisions
from app.services.categorization_ml import CategorySuggestion
from app.services.category_memory import normalize_name, question_key

pytestmark = pytest.mark.asyncio

_X = "cat_klusjes_1968"
_X_NAME = "Klusjes"
# A counterparty no stage but the one under test can place: no merchant, no word of the lexicon.
_NOBODY = "Qwyx Vlorp"


async def _setup(client: AsyncClient, db: AsyncSession) -> None:
    db.add(
        Account(
            id="acc1968", iban="NL00ARCH0000001968", name="Kas", balance=0.0, currency="EUR",
            is_active=True, is_manual=True, is_own_account=True,
        )
    )
    await db.commit()
    created = await client.post("/api/v1/categories", json={"id": _X, "name": _X_NAME})
    assert created.status_code == 201, created.text


async def _delete_x(client: AsyncClient) -> None:
    resp = await client.delete(f"/api/v1/categories/{_X}")
    assert resp.status_code == 204, resp.text


async def _new_row(client: AsyncClient, name: str = _NOBODY) -> dict[str, Any]:
    """A row typed without a category: the engine files it the moment it is saved (#1388)."""
    resp = await client.post(
        "/api/v1/transactions/manual",
        json={
            "account_id": "acc1968", "booking_date": "2026-05-10", "amount": 25.0,
            "kind": "expense", "counterparty_name": name,
        },
    )
    assert resp.status_code == 201, resp.text
    return dict(resp.json())


async def _by_rule(client: AsyncClient, _db: AsyncSession) -> None:
    resp = await client.post(
        "/api/v1/rules",
        json={"pattern": "Vlorp", "match_field": "counterparty_name", "category_id": _X, "priority": 100},
    )
    assert resp.status_code == 201, resp.text


async def _by_memory(_client: AsyncClient, db: AsyncSession) -> None:
    key = normalize_name(_NOBODY)
    assert key is not None
    db.add(CategoryMemory(key_kind="name", key_value=key, category_id=_X))
    await db.commit()


async def _by_shop_name(_client: AsyncClient, db: AsyncSession) -> None:
    merchant = Merchant(clean_name=_NOBODY, category_id=_X, source="user")
    db.add(merchant)
    await db.flush()
    db.add(
        MerchantAlias(
            merchant_id=merchant.id, category_id=_X, search_string=_NOBODY.lower(),
            alias_type="name", source="user",
        )
    )
    await db.commit()


@pytest.mark.parametrize("teach", [_by_rule, _by_memory, _by_shop_name], ids=["rule", "memory", "shop_name"])
async def test_a_deleted_category_gets_no_new_row_and_keeps_the_rows_it_has(
    client: AsyncClient, db_session: AsyncSession, teach: Any
) -> None:
    await _setup(client, db_session)
    await teach(client, db_session)
    before = await _new_row(client)
    assert before["category_id"] == _X, "the path files under the category while it lives"

    await _delete_x(client)
    after = await _new_row(client)

    assert after["category_id"] == CAT_UNCATEGORIZED, "a new row waits as a question"
    await recategorize_all(db_session)
    await db_session.commit()
    kept = await db_session.get(Transaction, before["id"])
    assert kept is not None
    await db_session.refresh(kept)
    assert kept.category_id == _X, "a row the category already holds keeps it, as the archive promises"


async def test_the_readers_model_proposes_no_deleted_category(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _setup(client, db_session)
    monkeypatch.setattr(
        categorization, "suggest_many_from_text", lambda rows: [[CategorySuggestion(_X, 0.99)] for _ in rows]
    )
    before = await _new_row(client)
    proposed = (await latest_decisions(db_session, [before["id"]]))[before["id"]]
    assert (before["category_id"], proposed.chosen_category_id) == (CAT_UNCATEGORIZED, _X), (
        "a model answer is a proposal: the row waits with it"
    )

    await _delete_x(client)
    after = await _new_row(client)

    decision = (await latest_decisions(db_session, [after["id"]]))[after["id"]]
    assert after["category_id"] == CAT_UNCATEGORIZED
    assert decision.chosen_category_id != _X


async def test_the_external_model_is_not_offered_a_deleted_category(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _setup(client, db_session)
    listed, known = await model_proposals._category_list(db_session)
    assert _X in known and _X_NAME in listed

    await _delete_x(client)

    listed, known = await model_proposals._category_list(db_session)
    assert _X not in known, "an answer naming it is kept as no answer"
    assert _X_NAME not in listed


async def test_an_answer_given_before_the_delete_is_no_certain_answer(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _setup(client, db_session)
    await _new_row(client)
    monkeypatch.setattr(get_settings(), "CATEGORY_PROPOSALS_ENABLED", True)
    monkeypatch.setattr(model_answers, "load_answers", lambda: {
        question_key(None, _NOBODY): {
            "category_id": _X, "certainty": "certain", "alternatives": ["cat_groceries"], "reason": "Klussen.",
        }
    })

    def asked(view: dict[str, Any]) -> dict[str, Any]:
        return next(q for q in view["questions"] if q["party"] == _NOBODY)

    while_it_lives = asked(await questions.overview(db_session))
    assert (while_it_lives["candidates"][0], while_it_lives["certain"]) == (_X, True)

    await _delete_x(client)
    after = asked(await questions.overview(db_session))

    # Enter files the first chip of a certain question: that chip is now the model's alternative.
    assert after["candidates"][0] == "cat_groceries"
    assert _X not in after["candidates"]
    assert after["certain"] is False


@pytest.mark.parametrize("deleted", [False, True])
async def test_the_salary_pass_files_no_new_row_under_a_deleted_salary(
    client: AsyncClient, db_session: AsyncSession, deleted: bool
) -> None:
    employer = "Werkgever Qwyx BV"
    rows = [
        Transaction(
            id=f"sal1968_{i}", account_id=None, booking_date=date(2026, i, 25), amount=2500.0,
            currency="EUR", counterparty_name=employer,
            description="Salaris" if i == 1 else "SEPA Overboeking",
            category_id="cat_salary" if i == 1 else "cat_income_other",
            categorization_source="description" if i == 1 else "fallback",
        )
        for i in range(1, 5)
    ]
    db_session.add_all(rows)
    await db_session.commit()
    if deleted:
        resp = await client.delete("/api/v1/categories/cat_salary")
        assert resp.status_code == 204, resp.text

    await recategorize_all(db_session)
    await db_session.commit()

    filed = (
        await db_session.execute(
            select(Transaction.id, Transaction.category_id).where(Transaction.id.like("sal1968_%"))
        )
    ).all()
    salary = {tx_id for tx_id, category_id in filed if category_id == "cat_salary"}
    # The keyword month keeps what it holds either way; the three months without the word follow
    # the employer only while Salary lives.
    assert salary == ({"sal1968_1"} if deleted else {f"sal1968_{i}" for i in range(1, 5)})


@pytest.mark.parametrize(
    ("category_id", "refused"),
    [
        ("cat_does_not_exist_1968", True),
        ("cat_education", True),  # archived below
        (CAT_UNCATEGORIZED, True),
        (CAT_INTERNAL, True),
        ("cat_housing", False),  # system, and a destination: the reader's rent rule
        ("cat_income_other", False),  # system, and a destination
        (None, False),
    ],
)
async def test_a_rule_names_only_a_category_a_row_can_be_filed_under(
    client: AsyncClient, db_session: AsyncSession, category_id: str | None, refused: bool
) -> None:
    archived = await db_session.get(Category, "cat_education")
    assert archived is not None
    archived.is_archived = True
    existing = Rule(pattern="vlorpqwyx", match_field="description", category_id="cat_groceries", priority=1)
    db_session.add(existing)
    await db_session.commit()

    created = await client.post(
        "/api/v1/rules",
        json={"pattern": "qwyxvlorp", "match_field": "description", "category_id": category_id},
    )
    patched = await client.patch(f"/api/v1/rules/{existing.id}", json={"category_id": category_id})

    await db_session.refresh(existing)
    written = (await db_session.execute(select(Rule).where(Rule.pattern == "qwyxvlorp"))).scalars().all()
    if refused:
        assert (created.status_code, patched.status_code) == (422, 422), (created.text, patched.text)
        assert str(category_id) in created.json()["detail"]
        assert str(category_id) in patched.json()["detail"]
        assert written == []
        assert existing.category_id == "cat_groceries"
    else:
        assert (created.status_code, patched.status_code) == (201, 200), (created.text, patched.text)
        assert [rule.category_id for rule in written] == [category_id]
        assert existing.category_id == category_id


async def test_a_rule_to_a_deleted_category_stays_switchable_and_files_when_it_comes_back(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _setup(client, db_session)
    await _by_rule(client, db_session)
    await _delete_x(client)
    rule_id = next(r["id"] for r in (await client.get("/api/v1/rules")).json() if r["category_id"] == _X)

    # The switch sends no category, so the rule that points at a deleted one can still be turned off and on.
    for active in (False, True):
        switched = await client.patch(f"/api/v1/rules/{rule_id}", json={"is_active": active})
        assert switched.status_code == 200, switched.text
    stays = [r for r in (await client.get("/api/v1/rules")).json() if r["id"] == rule_id]
    assert [(r["category_id"], r["is_active"]) for r in stays] == [(_X, True)]

    back = await client.patch(f"/api/v1/categories/{_X}", json={"is_archived": False})
    assert back.status_code == 200, back.text

    assert (await _new_row(client))["category_id"] == _X


@pytest.mark.parametrize("category", [_X_NAME, "Ongecategoriseerd", "Interne Overboeking"])
async def test_the_copilot_writes_no_rule_to_a_category_no_row_can_be_filed_under(
    client: AsyncClient, db_session: AsyncSession, category: str
) -> None:
    await _setup(client, db_session)
    await _delete_x(client)

    ok, _said = await assistant_agent.execute_action(
        db_session, "create_rule", {"merchant": _NOBODY, "category": category}
    )

    assert ok is False
    written = select(Rule).where(Rule.category_id.in_((_X, CAT_UNCATEGORIZED, CAT_INTERNAL)))
    assert (await db_session.execute(written)).scalars().all() == []
