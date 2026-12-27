"""A correction whose learning rolled back says so in the activity log (#1971).

A correction is saved, and what it teaches — the feedback row, the counterparty memory, the learned
name and the propagation to the counterparty's other rows — goes in a savepoint of its own, so a
failure there never takes the category change down with it. But it went down in silence: the
savepoint's rollback was a WARNING in the journal and nothing more, so the reader saw the row filed
and the counterparty's other rows not following, with nothing that said why. The rollback now
leaves a failed `category.not_remembered` row in the activity log, with how many rows taught
nothing; the category change stands.
"""

from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.activity_event import ActivityEvent
from app.models.transaction import Transaction
from app.services import categorization_governance


async def _rows(db: AsyncSession, count: int) -> list[str]:
    db.add(Account(id="acc_remember", name="Betaal", iban="NL91ABNA0417164300", balance=0.0, currency="EUR"))
    ids = [f"tx_remember_{n}" for n in range(count)]
    db.add_all(
        Transaction(
            id=txn_id,
            account_id="acc_remember",
            booking_date=date(2026, 9, 1),
            amount=-4.5,
            currency="EUR",
            counterparty_name="Bakkerij Zonneschijn",
            category_id="cat_dining",
        )
        for txn_id in ids
    )
    await db.commit()
    return ids


def _remembering_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    async def broken(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("the memory could not be written")

    monkeypatch.setattr(categorization_governance, "remember_override", broken)


async def _not_remembered(db: AsyncSession) -> list[tuple[bool, dict[str, object]]]:
    rows = await db.execute(
        select(ActivityEvent.failed, ActivityEvent.detail_json).where(
            ActivityEvent.kind == "category", ActivityEvent.event == "category.not_remembered"
        )
    )
    return [(failed, dict(detail)) for failed, detail in rows.all()]


async def test_a_correction_that_learned_nothing_is_in_the_activity_log(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    (txn_id,) = await _rows(db_session, 1)
    _remembering_fails(monkeypatch)

    answer = await client.patch(f"/api/v1/transactions/{txn_id}", json={"category_id": "cat_groceries"})

    assert answer.status_code == 200, answer.text
    assert answer.json()["category_id"] == "cat_groceries", "the category change stands"
    assert await _not_remembered(db_session) == [(True, {"rows": 1})]


async def test_an_answer_for_many_rows_counts_the_rows_that_learned_nothing(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    ids = await _rows(db_session, 3)
    _remembering_fails(monkeypatch)

    answer = await client.post(
        "/api/v1/transactions/bulk-categorize",
        json={"transaction_ids": ids, "category_id": "cat_groceries", "remember": True},
    )

    assert answer.status_code == 200, answer.text
    assert await _not_remembered(db_session) == [(True, {"rows": 3})]


async def test_a_correction_that_learned_says_nothing(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    (txn_id,) = await _rows(db_session, 1)

    answer = await client.patch(f"/api/v1/transactions/{txn_id}", json={"category_id": "cat_groceries"})

    assert answer.status_code == 200, answer.text
    assert await _not_remembered(db_session) == []
