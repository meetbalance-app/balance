"""A linked loan or mortgage is not budget money and not "my balance" (#1333).

#1021 made `debt` a kind, and the sync seeds it for LOAN/MGLD/ODFT. Six of the nine places that
filter by kind learned it; three did not. Measured before the repair: a checking account of 2000
beside a synced mortgage of -150000 gave `budget_money_as_of` -148000 — Ready to assign fell by the
whole mortgage — and the copilot's "what is my balance" and the total under its account list came
out as a large negative figure while the buffer beside them said 2000.
"""
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money
from app.core.timezone import today_local
from app.models.account import Account
from app.schemas.assistant import AssistantQuery
from app.services import assistant, budget_rollover

pytestmark = pytest.mark.asyncio


async def _accounts(db: AsyncSession) -> None:
    db.add_all(
        [
            Account(
                id="chk", iban="NL01BANK0000013331", name="Betaalrekening", balance=2000.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True,
                manual_account_kind="checking",
            ),
            Account(
                id="mortgage", iban="NL00TEST0000013332", name="Hypotheek", balance=-150000.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True,
                manual_account_kind="debt", balance_source="provider",
            ),
        ]
    )
    await db.flush()


def _query(intent: str, **kw) -> AssistantQuery:
    return AssistantQuery(intent=intent, date_from=date(2026, 1, 1), date_to=today_local(), **kw)


async def test_a_mortgage_does_not_take_ready_to_assign_down(db_session: AsyncSession) -> None:
    await _accounts(db_session)
    money = await budget_rollover.budget_money_as_of(db_session, on=today_local())
    assert float(money.total.amount) == pytest.approx(2000.0)
    assert money.accounts == 1


async def test_a_mortgage_is_left_out_of_an_earlier_date_as_well(db_session: AsyncSession) -> None:
    await _accounts(db_session)
    money = await budget_rollover.budget_money_as_of(db_session, on=date(2026, 1, 31))
    assert float(money.total.amount) == pytest.approx(2000.0)


async def test_my_balance_is_money_held_not_the_mortgage(db_session: AsyncSession) -> None:
    await _accounts(db_session)
    answer = await assistant.execute_query(db_session, _query("account_balance"), source="test")
    assert answer.value == Money(Decimal(2000), "EUR")


async def test_naming_the_mortgage_still_answers_about_it(db_session: AsyncSession) -> None:
    await _accounts(db_session)
    answer = await assistant.execute_query(db_session, _query("account_balance", entity="Hypotheek"), source="test")
    assert answer.value == Money(Decimal(-150000), "EUR")


async def test_the_account_list_keeps_the_mortgage_but_not_in_the_total(db_session: AsyncSession) -> None:
    await _accounts(db_session)
    answer = await assistant.execute_query(db_session, _query("account_list"), source="test")
    assert {row.label for row in answer.rows} == {"Betaalrekening", "Hypotheek"}
    assert answer.value == Money(Decimal(2000), "EUR")
