"""A balance asked for an account no name matches is not understood, never 0 (#2147, item 4).

With an account named and none matching, the balance query found no row, summed nothing, and the
copilot answered a confident balance of 0 for an account that does not exist. It now answers as
for any other name it cannot place: not understood. The first case was red on the code before the
change.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money
from app.models.account import Account
from app.schemas.assistant import AssistantAnswer, AssistantQuery
from app.services import assistant

pytestmark = pytest.mark.asyncio


async def _balance(db: AsyncSession, entity: str) -> AssistantAnswer:
    db.add(Account(id="acc_2147_bal", iban="NL91ABNA0000021473", name="Household 2147", balance=250.0,
                   currency="EUR", is_active=True, is_manual=False, is_own_account=True))
    await db.commit()
    return await assistant.execute_query(
        db,
        AssistantQuery(intent="account_balance", entity=entity, period_label="this_month",
                       date_from=date(2026, 10, 1), date_to=date(2026, 10, 5)),
        source="test",
    )


async def test_an_account_no_name_matches_is_not_understood(db_session: AsyncSession) -> None:
    answer = await _balance(db_session, "nonexistent")

    assert answer.understood is False
    assert answer.value is None


async def test_an_account_a_name_matches_answers_its_balance(db_session: AsyncSession) -> None:
    answer = await _balance(db_session, "household 2147")

    assert answer.understood is True
    assert answer.value == Money(Decimal(250), "EUR")
