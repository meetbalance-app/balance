"""A transfer between two own accounts without an IBAN, in neither bank's words, is asked (#1873).

#1843 asked about a card repayment the matcher could not be sure of; the pair between two OTHER own
accounts waited for the designer's sentence. Her answer of 1 October 2026: "Is this a transfer from
{from} to {to}?", with the two accounts' names as the accounts panel shows them. The rule is the
card's: the matcher's rule without the words, one candidate on each side; one click links, "No" is
remembered, two candidates ask nothing. The question carries `on_card` false, and the screen reads
the two names from its legs.
"""
from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.transaction import Transaction
from app.schemas.questions import QuestionsOverview
from app.services import questions
from app.services.transfer_matcher import match_internal_transfers
from tests.test_a_card_repayment_without_the_words_is_asked import (
    _CHK,
    _SAV,
    _card_questions,
    _ledger,
    _row,
)

pytestmark = pytest.mark.asyncio


def _move() -> tuple[Transaction, Transaction]:
    """Checking to savings, a day apart, in neither bank's words."""
    return (_row("move-out", _CHK, 12, -500.0, "ONLINE BANKING 4421"), _row("move-in", _SAV, 11, 500.0, "DEPOSIT"))


async def test_the_pair_is_one_question_that_names_both_accounts(db_session: AsyncSession) -> None:
    await _ledger(db_session, *_move())
    await match_internal_transfers(db_session)
    await db_session.commit()

    (q,) = await _card_questions(db_session)
    assert (q["on_card"], q["party"], q["row_ids"]) == (False, "High-Yield Savings", ["move-out", "move-in"])
    assert [leg["account_name"] for leg in q["legs"]] == ["Everyday Checking", "High-Yield Savings"]
    wired = QuestionsOverview.model_validate(await questions.overview(db_session)).questions
    assert [w.on_card for w in wired if w.kind == "card_payment"] == [False]


async def test_one_click_links_it_and_no_keeps_it_apart(client: AsyncClient, db_session: AsyncSession) -> None:
    await _ledger(db_session, *_move())
    (q,) = await _card_questions(db_session)
    linked = await client.post("/api/v1/transactions/move-out/transfer-partner", json={"partner_id": "move-in"})
    assert linked.status_code == 200, linked.text
    assert await _card_questions(db_session) == []


async def test_no_is_remembered(client: AsyncClient, db_session: AsyncSession) -> None:
    await _ledger(db_session, *_move())
    (q,) = await _card_questions(db_session)
    closed = await client.post(f"/api/v1/questions/{q['id']}/close", json={"kind": "no_card_payment"})
    assert closed.status_code == 204, closed.text
    await match_internal_transfers(db_session)
    await db_session.commit()
    assert await _card_questions(db_session) == []


async def test_two_candidates_on_one_side_ask_nothing(db_session: AsyncSession) -> None:
    await _ledger(db_session, *_move(), _row("move-in-2", _SAV, 10, 500.0, "DEPOSIT"))
    assert await _card_questions(db_session) == []
