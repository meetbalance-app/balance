"""A party no layer knows is offered no category (#1890, the owner's decision A of 1 October 2026).

The question card filled its three chips from what the reader files most when nothing else spoke,
with no floor. A fresh installation where the reader put one large group in Groceries by hand (a
tester's 240 rows) then saw Groceries under the tax office and a financial adviser: the most used
category, offered because it is used, not because anything pointed at it. Now a question about a
party that neither the model nor the engine knows carries no candidates, and the screen opens the
category picker in their place; a party one of them knows keeps its three.
"""
from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.transaction import Transaction
from app.services import model_answers, questions
from app.services.categorization import apply_categorization
from app.services.category_memory import question_key

pytestmark = pytest.mark.asyncio


def _tx(id_: str, name: str, amount: float, *, code: str | None = None, **extra: object) -> Transaction:
    return Transaction(
        id=id_,
        account_id=None,
        booking_date=date(2026, 5, 1),
        amount=amount,
        currency="EUR",
        counterparty_name=name,
        raw_payload={"bank_transaction_code": {"description": code}} if code else None,
        **extra,
    )


async def _ledger(db: AsyncSession) -> None:
    """240 rows the reader filed in Groceries by hand, two parties nothing knows, and a bakery the
    engine guesses but holds back (a bank code outside the cut, as in `test_questions`)."""
    hand = [
        _tx(f"hand{i:03x}", f"Supermarkt {i % 12}", -(20.0 + i % 60), is_manual_override=True,
            category_id="cat_groceries")
        for i in range(240)
    ]
    unknown = [
        _tx("qwer01", "Qwertyuiop Advies", -85.0),
        _tx("qwer02", "Qwertyuiop Advies", -85.0),
        _tx("zzyx01", "Zzyzx Fiscaal Kantoor", -350.0),
    ]
    bakery = [_tx(f"bak0{i}", "Bakkerij Jansen", -5.0, code="SEPA IDEAL TRANSFERS") for i in range(4)]
    db.add_all([*hand, *unknown, *bakery])
    await db.flush()
    await apply_categorization(db, [*unknown, *bakery])
    await db.commit()


def _by_party(view: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {q["party"]: q for q in view["questions"]}


async def test_a_party_nothing_knows_is_not_offered_the_most_used_category(db_session: AsyncSession) -> None:
    await _ledger(db_session)

    asked = _by_party(await questions.overview(db_session))

    # The band of the hand-filed rows (an adviser at € 85) and outside it (the tax office at € 350):
    # neither is offered Groceries, or anything else, on usage alone.
    assert asked["Qwertyuiop Advies"]["candidates"] == []
    assert asked["Zzyzx Fiscaal Kantoor"]["candidates"] == []
    assert asked["Qwertyuiop Advies"]["certain"] is False


async def test_a_payer_nothing_knows_is_not_offered_the_most_used_income(db_session: AsyncSession) -> None:
    # Money IN that no stage places is held under Other income by the engine's last step: the sign
    # of the amount, not knowledge of the party. Counted as a guess, it let the fill run as before,
    # and a reader who filed 240 salary rows saw Salary under a payer nothing knows.
    salary = [
        _tx(f"sal{i:03x}", f"Werkgever {i % 6}", 85.0 + i % 40, is_manual_override=True, category_id="cat_salary")
        for i in range(240)
    ]
    payer = [_tx("qin01", "Qwertyuiop Advies", 85.0), _tx("qin02", "Qwertyuiop Advies", 85.0)]
    db_session.add_all([*salary, *payer])
    await db_session.flush()
    await apply_categorization(db_session, payer)
    await db_session.commit()

    asked = _by_party(await questions.overview(db_session))["Qwertyuiop Advies"]

    assert asked["candidates"] == []
    assert asked["certain"] is False


async def test_a_party_the_engine_knows_keeps_its_three(db_session: AsyncSession) -> None:
    await _ledger(db_session)

    bakery = _by_party(await questions.overview(db_session))["Bakkerij Jansen"]

    candidates = bakery["candidates"]
    assert candidates[0] == "cat_groceries"  # the held guess leads
    assert len(candidates) == 3 and len(set(candidates)) == 3  # and the fill still follows it


async def test_a_party_the_model_knows_keeps_its_three(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _ledger(db_session)
    key = question_key(None, "Zzyzx Fiscaal Kantoor")
    monkeypatch.setattr(get_settings(), "CATEGORY_PROPOSALS_ENABLED", True)
    monkeypatch.setattr(model_answers, "load_answers", lambda: {
        key: {"category_id": "cat_shopping", "certainty": "doubt", "alternatives": [], "reason": "Een kantoor."}
    })

    asked = _by_party(await questions.overview(db_session))

    assert asked["Zzyzx Fiscaal Kantoor"]["candidates"][0] == "cat_shopping"
    assert len(asked["Zzyzx Fiscaal Kantoor"]["candidates"]) == 3
    # The model's answer for one party is not knowledge about another.
    assert asked["Qwertyuiop Advies"]["candidates"] == []
