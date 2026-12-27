"""How far back the month picker may page, and why it is not a calendar question.

THE RULE IS THE DESIGNER'S, section 9 of 9 September 2026: *"De kiezer bladert terug tot de eerste
maand met een transactie of een begroting, en niet verder. Daar is < uit. Een lege maand voor het
begin van de gegevens is een leeg scherm met een vraag erin, en die vraag heeft geen antwoord."*

WHAT IS ACTUALLY EASY TO GET WRONG here is not the minimum but what counts as data. Envelope rows
are written by a month's recording as much as by assigning to one -- and were by LOOKING at a
month until #1643 -- so their existence proves nothing; only an amount does. A floor read off the
rows alone would open every month a reader has ever paged through, which is the opposite of the
rule.

The second trap is the pair. A household that imported a statement before it budgeted anything has
transactions and no budgets; one that planned a month ahead of its first import has the reverse.
Either source alone is a floor that is too late for half of the installations that exist.
"""

from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.budget_envelope import BudgetEnvelope
from app.models.category import Category
from app.models.transaction import Transaction
from app.services.budget_envelopes import first_month_with_data

pytestmark = pytest.mark.asyncio


async def _account(db: AsyncSession) -> Account:
    account = Account(
        id="acc_first_month",
        iban="NL91ABNA0417164301",
        name="First month test account",
        balance=0.0,
        currency="EUR",
        is_active=True,
        is_manual=False,
        is_own_account=True,
    )
    db.add(account)
    await db.flush()
    return account


async def _booking(db: AsyncSession, account: Account, when: date) -> None:
    db.add(
        Transaction(
            id=f"txn_first_{when:%Y%m%d}",
            account_id=account.id,
            booking_date=when,
            value_date=when,
            amount=-12.0,
            currency="EUR",
            category_id="cat_groceries",
        )
    )


async def _envelope(db: AsyncSession, month_key: str, *, budgeted: float) -> None:
    category = (await db.execute(select(Category).limit(1))).scalars().one()
    db.add(
        BudgetEnvelope(
            id=f"env_first_{month_key}",
            month_key=month_key,
            category_id=category.id,
            budgeted_amount=budgeted,
            status="open",
        )
    )


async def test_an_installation_with_nothing_in_it_has_no_floor(db_session: AsyncSession) -> None:
    """Null is "not known", and the screen reads it as "page as far as you like".

    A floor invented here would lock a reader out of their own history on the one install where
    there is nothing to protect them from.
    """
    assert await first_month_with_data(db_session) is None


async def test_the_floor_is_the_earlier_of_the_two_sources(db_session: AsyncSession) -> None:
    """A transaction and a budget are both data, and neither is allowed to win by being first."""
    account = await _account(db_session)
    await _booking(db_session, account, date(2026, 6, 10))
    await _envelope(db_session, "2026-03", budgeted=400.0)
    await db_session.commit()

    assert await first_month_with_data(db_session) == "2026-03"


async def test_a_transaction_before_the_first_budget_moves_the_floor_back(
    db_session: AsyncSession,
) -> None:
    """The mirror case, and it is here because one source alone passes the case above by luck."""
    account = await _account(db_session)
    await _booking(db_session, account, date(2025, 11, 2))
    await _envelope(db_session, "2026-03", budgeted=400.0)
    await db_session.commit()

    assert await first_month_with_data(db_session) == "2025-11"


async def test_an_envelope_row_with_no_amount_in_it_opens_nothing(
    db_session: AsyncSession,
) -> None:
    """A ROW IS NOT A BUDGET, and this is the case the rule turns on.

    Rows were created by reading a month until #1643, so a reader who paged back to January out of
    curiosity before then has a January row holding nothing. Counting it would put the floor
    wherever they last browsed. The half-cent threshold is the screen's own (ADR-0003): an exact
    ``!= 0`` would let a rounding crumb do the same thing.
    """
    account = await _account(db_session)
    await _booking(db_session, account, date(2026, 6, 10))
    await _envelope(db_session, "2026-01", budgeted=0.0)
    await _envelope(db_session, "2026-02", budgeted=0.004)
    await db_session.commit()

    assert await first_month_with_data(db_session) == "2026-06"


async def test_the_board_publishes_it_whatever_month_it_is_asked_for(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """It is a property of the INSTALLATION, not of the month shown.

    The picker needs the floor wherever the reader is standing, so a board that only carried it on
    the month it happens to describe would answer the question on one screen out of every twelve.
    """
    account = await _account(db_session)
    await _booking(db_session, account, date(2026, 3, 4))
    await db_session.commit()

    for month_key in ("2026-03", "2026-09"):
        response = await client.get(
            "/api/v1/budgets/envelopes", params={"month_key": month_key}
        )
        assert response.status_code == 200, response.text
        assert response.json()["first_month"] == "2026-03", month_key
