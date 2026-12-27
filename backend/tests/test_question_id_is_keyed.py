"""A question's id does not give away the counterparty it stands for (#1379).

A question travels under its id in a URL, the reader's state and the round. The id was the first 64
bits of an unsalted SHA-1 over the counterparty key, and that key can be `iban:NL…`: an account
number has a small, structured space, so anyone holding an id could recompute it. The id is now an
HMAC under a key derived from the installation's SECRET_KEY, which the reader of a URL does not have.

A question closed with "I don't know" before this change is stored under its old id. It stays
closed: the old id is still recognised when the state is read, and the state is rewritten under
the new one.
"""
from __future__ import annotations

import hashlib
from datetime import date

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.transaction import Transaction
from app.services import questions
from app.services.category_memory import question_key

IBAN_KEY = "iban:NL00BANK0123456789"
# The id from before the change, as the app still reads it to recognise an old close.
_unsalted = questions.legacy_question_id


def test_the_id_is_not_a_hash_anyone_can_recompute() -> None:
    qid = questions.question_id(IBAN_KEY)
    plain = {_unsalted(IBAN_KEY), hashlib.sha256(IBAN_KEY.encode()).hexdigest()[: len(qid)]}
    assert qid not in plain
    assert IBAN_KEY.split(":", 1)[1].lower() not in qid.lower()


def test_without_the_secret_the_account_number_cannot_be_found_from_the_id() -> None:
    # The attack the old id allowed: hash every candidate account number and look the id up.
    qid = questions.question_id(IBAN_KEY)
    candidates = [f"iban:NL00BANK01234567{n:02d}" for n in range(100)]
    assert IBAN_KEY in candidates
    assert not [key for key in candidates if _unsalted(key) == qid]


def test_the_id_depends_on_the_installations_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    before = questions.question_id(IBAN_KEY)
    monkeypatch.setattr(get_settings(), "SECRET_KEY", "0123456789abcdef" * 4)
    assert questions.question_id(IBAN_KEY) != before


def test_the_id_is_stable_for_one_installation() -> None:
    assert questions.question_id(IBAN_KEY) == questions.question_id(IBAN_KEY)
    assert questions.question_id(IBAN_KEY) != questions.question_id("iban:NL00RABO0123456789")


async def _bakery(db: AsyncSession) -> str:
    db.add_all(
        Transaction(id=f"bak{i}", account_id=None, booking_date=date(2026, 5, 1),
                    amount=-5.0, currency="EUR", counterparty_name="Bakkerij Jansen")
        for i in range(3)
    )
    await db.commit()
    key = question_key(None, "Bakkerij Jansen", None)
    assert key
    return key


@pytest.mark.asyncio
async def test_a_question_closed_under_its_old_id_stays_closed(db_session: AsyncSession) -> None:
    key = await _bakery(db_session)
    assert any(q["party"] == "Bakkerij Jansen" for q in await questions.build_questions(db_session))
    old = _unsalted(key)
    await questions.save_state(db_session, {"closed": {old: {"at": "2026-09-30T10:00:00", "kind": "dont_know"}}})

    asked = await questions.build_questions(db_session)

    assert not any(q["party"] == "Bakkerij Jansen" for q in asked), "an old close came back"
    closed = (await questions.load_state(db_session, fresh=True))["closed"]
    assert old not in closed, "the old id was left in the state"
    assert closed[questions.question_id(key)] == {"at": "2026-09-30T10:00:00", "kind": "dont_know"}


@pytest.mark.asyncio
async def test_a_round_started_under_old_ids_keeps_its_questions(db_session: AsyncSession) -> None:
    key = await _bakery(db_session)
    old = _unsalted(key)
    await questions.save_state(
        db_session, {"round": {"ids": [old], "start_share": 0.0, "goal_share": 0.5, "started_at": "2026-09-30T10:00:00"}}
    )

    await questions.build_questions(db_session)

    round_state = (await questions.load_state(db_session, fresh=True))["round"]
    assert round_state["ids"] == [questions.question_id(key)]
    assert not round_state.get("finished_at"), "the round finished because its old ids were not recognised"


def test_the_automatic_step_reads_an_old_close_too() -> None:
    key = "name:bakkerij jansen"
    assert questions.is_closed(key, {_unsalted(key): {}})
    assert questions.is_closed(key, {questions.question_id(key): {}})
    assert not questions.is_closed(key, {})
