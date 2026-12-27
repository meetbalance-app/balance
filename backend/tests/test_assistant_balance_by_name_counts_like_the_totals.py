"""The copilot's balance of a named account leaves out an account the reader hid (#1738).

It looked the name up among active accounts only, not among the accounts every total adds up
(`Account.counts_in_totals`), so "Sparen" also matched a hidden "Sparen oud" and summed the two.
"""
from __future__ import annotations

from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money
from app.core.timezone import today_local
from app.models.account import Account
from app.schemas.assistant import AssistantQuery
from app.services.assistant import execute_query


async def test_a_hidden_account_with_a_matching_name_is_not_counted(db_session: AsyncSession) -> None:
    db_session.add_all([
        Account(id="acc-1738-a", iban="NL00TEST0001738001", name="Sparen", balance=1200.0,
                currency="EUR", is_active=True, is_manual=True, manual_account_kind="savings"),
        Account(id="acc-1738-b", iban="NL00TEST0001738002", name="Sparen oud", balance=800.0,
                currency="EUR", is_active=True, is_manual=True, manual_account_kind="savings",
                hidden_by_user=True),
    ])
    await db_session.commit()
    day = today_local()
    answer = await execute_query(
        db_session,
        AssistantQuery(intent="account_balance", entity="Sparen", date_from=day, date_to=day),
        source="test",
    )
    assert answer.value == Money(Decimal(1200), "EUR")
