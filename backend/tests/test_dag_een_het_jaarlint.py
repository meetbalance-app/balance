"""A zero that means "nothing was spent" and a zero that means "this month did not exist".

THE CARD DRAWS THEM THE SAME WAY, and on a fresh install that is eleven empty cells beside one
full one — which reads as a household that spent nothing for most of the year rather than as an
app that has been installed for three days. The endpoint is the only place that can tell the two
apart, because only it knows when the ledger begins.

WHY THE LINE IS THE EARLIEST TRANSACTION OF ALL and not the category's own: a category with no
spending in March is a real zero and must stay one — that is a fact about the reader, and the
whole point of the ribbon. Only a March before any transaction existed is a fact about the
installation.
"""

from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction

pytestmark = pytest.mark.asyncio

YEAR = 2026


async def _account(db: AsyncSession) -> None:
    db.add(
        Account(
            id="acc_lint", iban="NL91SPNALINT00001", name="Betaalrekening", balance=0.0,
            currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    db.add(Category(id="cat_lint_food", name="Lint boodschappen"))
    await db.flush()


def _spend(tag: str, on: date, amount: float = -25.0) -> Transaction:
    return Transaction(
        id=f"txn_lint_{tag}", account_id="acc_lint", booking_date=on, value_date=on,
        amount=amount, currency="EUR", category_id="cat_lint_food",
        is_internal_transfer=False,
    )


async def _ribbon(client: AsyncClient) -> list[dict]:
    resp = await client.get(f"/api/v1/dashboard/multi-category-trend?year={YEAR}")
    assert resp.status_code == 200, resp.text
    return resp.json()


async def test_a_ledger_that_starts_in_august_says_so(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The case a new reader is in on their third day."""
    await _account(db_session)
    db_session.add(_spend("aug", date(YEAR, 8, 28)))
    await db_session.commit()

    rows = await _ribbon(client)

    assert rows, "the fixture has to produce a row for this case to say anything"
    assert rows[0]["observed_from_month"] == 8


async def test_a_month_with_no_spending_inside_the_observed_range_stays_a_real_zero(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """THE CASE THAT MUST NOT BE SWALLOWED. February holds nothing and January and March do, so
    February is a fact about the reader — the ribbon's whole subject — and marking it 'not
    observed' would delete the answer the card exists to give."""
    await _account(db_session)
    db_session.add(_spend("jan", date(YEAR, 1, 15)))
    db_session.add(_spend("mar", date(YEAR, 3, 15)))
    await db_session.commit()

    rows = await _ribbon(client)

    assert rows[0]["observed_from_month"] == 1
    assert rows[0]["months"][1] == 0.0, "February is empty, and it is empty for a real reason"


async def test_a_ledger_that_reaches_back_before_the_year_marks_nothing(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The ordinary case, and it needs no marking at all: every cell of the year is a measurement."""
    await _account(db_session)
    db_session.add(_spend("old", date(YEAR - 1, 11, 3)))
    db_session.add(_spend("jun", date(YEAR, 6, 10)))
    await db_session.commit()

    rows = await _ribbon(client)

    assert rows[0]["observed_from_month"] is None


async def test_every_row_agrees_about_when_the_history_began(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """It is a property of the LEDGER, so two categories may not disagree about it — and a
    per-category reading would, the moment one of them started later than the other."""
    await _account(db_session)
    db_session.add(Category(id="cat_lint_fun", name="Lint uitjes"))
    await db_session.flush()
    db_session.add(_spend("aug_food", date(YEAR, 8, 28)))
    late = _spend("sep_fun", date(YEAR, 9, 2), amount=-40.0)
    late.category_id = "cat_lint_fun"
    db_session.add(late)
    await db_session.commit()

    rows = await _ribbon(client)

    assert len(rows) == 2
    assert {r["observed_from_month"] for r in rows} == {8}
