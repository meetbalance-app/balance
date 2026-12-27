"""The copilot's account list holds the accounts that count today (#2168, item 7).

`GET /accounts` lists a closed and a left-out account too, and the panel mutes them and says why,
but the copilot's `account_list` made a plain row of each: a closed account's frozen balance stood
beside the others, while asking for that account's balance by name finds nothing and the total under
the list (the buffer) leaves it out. The list now holds what counts today, the rule of every total
(`Account.counts_in_totals`). The first case was red on the code before the change.
"""
from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.schemas.assistant import AssistantAnswer, AssistantQuery
from app.services import assistant

pytestmark = pytest.mark.asyncio


async def _three_accounts(db: AsyncSession) -> None:
    def account(account_id: str, name: str, **extra: object) -> Account:
        return Account(id=account_id, iban=f"NL91ABNA00{account_id[-8:]}", name=name, balance=500.0,
                       currency="EUR", is_active=True, is_manual=False, is_own_account=True, **extra)

    db.add_all([
        account("acc_2168_open", "Open 2168"),
        account("acc_2168_closed", "Closed 2168", closed_on=date(2026, 1, 31)),
        account("acc_2168_leftout", "Left out 2168", counts_in=False),
    ])
    await db.commit()


async def _ask(db: AsyncSession, intent: str, entity: str | None = None) -> AssistantAnswer:
    return await assistant.execute_query(
        db,
        AssistantQuery(intent=intent, entity=entity, period_label="this_month",
                       date_from=date(2026, 6, 1), date_to=date(2026, 6, 10)),
        source="test",
    )


async def test_the_list_holds_only_the_open_account(db_session: AsyncSession) -> None:
    await _three_accounts(db_session)

    answer = await _ask(db_session, "account_list")

    assert [row.label for row in answer.rows] == ["Open 2168"]


@pytest.mark.parametrize("name", ["Closed 2168", "Left out 2168"])
async def test_the_balance_by_name_agrees(db_session: AsyncSession, name: str) -> None:
    """The premise: the balance asked for by name already finds neither account."""
    await _three_accounts(db_session)

    answer = await _ask(db_session, "account_balance", entity=name)

    assert answer.understood is False
