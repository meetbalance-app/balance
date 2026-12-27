"""What waits for the reader is one predicate, read by Settings and by the question screen (#1358).

Settings counted internal and locked rows the screen never asks about — the demo said "78 waiting"
over an empty question screen — and a row the reader typed by hand and left in Uncategorised was
created with the override and the lock set, so it was never asked at all.
"""
from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.services import questions
from app.services.categorization_governance import sorting_overview

pytestmark = pytest.mark.asyncio


def _row(tid: str, **kw: object) -> Transaction:
    base: dict = {"account_id": "acc_1358", "booking_date": date(2026, 5, 1), "amount": -12.0, "currency": "EUR",
                  "category_id": "cat_uncategorized", "counterparty_name": f"Shop {tid}"}
    base.update(kw)
    return Transaction(id=tid, **base)


async def test_settings_and_the_screen_count_the_same_rows(db_session: AsyncSession) -> None:
    db_session.add(Account(id="acc_1358", iban="NL00WAIT0000013581", name="Current", balance=0.0,
                           currency="EUR", is_active=True, is_manual=False, is_own_account=True))
    await db_session.flush()
    db_session.add_all([
        _row("t_synced"),
        _row("t_internal", is_internal_transfer=True),
        _row("t_locked", is_locked_by_user=True),
        _row("manual_t_typed", is_manual_override=True, is_locked_by_user=True),
        _row("t_filed", category_id="cat_groceries"),
    ])
    await db_session.flush()

    asked = sorted(row_id for q in await questions.build_questions(db_session) for row_id in q["row_ids"])
    assert asked == ["manual_t_typed", "t_synced"]
    overview = await sorting_overview(db_session)
    assert overview["waiting"] == len(asked)
