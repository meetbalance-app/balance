"""`POST /transactions/bulk-tags`: tags on and off a selection in one call, and nothing else moves (#1071, F49).

Tags are annotations (F8): the route mirrors what ``PATCH /transactions/{id}`` does with ``tags``
and never touches the category, the override flag or the engine. ``updated`` counts the rows whose
tags actually changed, so a tag already present adds nothing to the count.
"""

from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.transaction import Transaction

pytestmark = pytest.mark.asyncio


async def _seed(db: AsyncSession, id_: str, tags: list[str] | None) -> None:
    db.add(
        Transaction(
            id=id_,
            account_id=None,
            booking_date=date(2026, 9, 1),
            amount=-12.0,
            currency="EUR",
            counterparty_name=f"Shop {id_}",
            category_id="cat_uncategorized",
            categorization_source="dictionary",
            is_internal_transfer=False,
            is_manual_override=False,
            tags=tags,
        )
    )


async def test_add_and_remove_in_one_call_counting_only_the_rows_that_changed(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed(db_session, "g1", ["work"])
    await _seed(db_session, "g2", None)
    await _seed(db_session, "g3", ["work", "reimbursable"])
    await db_session.commit()

    r = await client.post(
        "/api/v1/transactions/bulk-tags",
        json={"transaction_ids": ["g1", "g2", "g3"], "add": ["work"], "remove": ["reimbursable"]},
    )
    assert r.status_code == 200, r.text
    # g1 already carried "work" and had nothing to remove: unchanged, not counted.
    assert r.json() == {"updated": 2}

    db_session.expire_all()
    g1 = await db_session.get(Transaction, "g1")
    g2 = await db_session.get(Transaction, "g2")
    g3 = await db_session.get(Transaction, "g3")
    assert g1 is not None and g1.tags == ["work"]
    assert g2 is not None and g2.tags == ["work"]
    assert g3 is not None and g3.tags == ["work"], "removing keeps the order of what stays"
    # Annotations only: the category side did not move.
    assert g2.is_manual_override is False and g2.category_id == "cat_uncategorized"


async def test_removing_the_last_tag_leaves_none_rather_than_an_empty_list(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed(db_session, "g4", ["work"])
    await db_session.commit()

    r = await client.post(
        "/api/v1/transactions/bulk-tags",
        json={"transaction_ids": ["g4"], "remove": ["work"]},
    )
    assert r.status_code == 200, r.text
    assert r.json() == {"updated": 1}
    db_session.expire_all()
    g4 = await db_session.get(Transaction, "g4")
    assert g4 is not None and g4.tags is None


async def test_an_unknown_row_rejects_the_whole_call(client: AsyncClient, db_session: AsyncSession) -> None:
    await _seed(db_session, "g5", None)
    await db_session.commit()

    r = await client.post(
        "/api/v1/transactions/bulk-tags",
        json={"transaction_ids": ["g5", "nope"], "add": ["work"]},
    )
    assert r.status_code == 404
    db_session.expire_all()
    g5 = await db_session.get(Transaction, "g5")
    assert g5 is not None and g5.tags is None, "nothing was written before the refusal"


async def test_naming_no_tag_at_all_is_refused(client: AsyncClient, db_session: AsyncSession) -> None:
    await _seed(db_session, "g6", None)
    await db_session.commit()

    r = await client.post(
        "/api/v1/transactions/bulk-tags",
        json={"transaction_ids": ["g6"], "add": ["  "], "remove": []},
    )
    assert r.status_code == 422
