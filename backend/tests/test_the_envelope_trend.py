"""The envelope detail's trend: what one envelope spent per month (#1079, F60).

Her answer of 20 September 2026 put a trend in the envelope detail and reused the twelve-month
chart rather than drawing a new one. The drawing is the client's; these pin the series under it,
because a trend that disagrees with the board it sits beside is a second definition of Spent. Each
case is one a quicker build gets wrong: walking the category alone instead of the board's
branches, drawing a month before the ledger begins as zero, drawing a month that has not begun,
absorbing an unconvertible month into zero, and — the one that moves money — making envelope rows
for the months it reads, which the board's own GET does and a trend must not.
"""

from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from app.models.budget_envelope import BudgetEnvelope
from app.models.category import Category
from app.models.transaction import Transaction
from app.services.budget_envelopes import month_key_for_date, shift_month_key

pytestmark = pytest.mark.asyncio

_URL = "/api/v1/budgets/envelopes/trend"
_CID = "cat_trend_groceries"
_CHILD = "cat_trend_bakery"
_HOME = "cat_trend_home"
_GARDEN = "cat_trend_garden"


def _envelope(category_id: str, month_key: str, budgeted: float) -> BudgetEnvelope:
    return BudgetEnvelope(
        id=f"env_{category_id}_{month_key}", month_key=month_key, category_id=category_id,
        opening_balance=0.0, budgeted_amount=budgeted, spent_amount=0.0,
        rollover_in=0.0, rollover_out=0.0, closing_balance=0.0, status="open",
    )


async def _seed(db: AsyncSession, *, first_month: str = "2026-06") -> None:
    db.add(
        Account(
            id="acc_trend", iban="NL91SPNTREND0001", name="Payment account",
            balance=0.0, currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    # The seed's own budgets off, so the board this envelope sits on is this file's alone.
    for category in (await db.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
    db.add_all([
        Category(id=_CID, name="Groceries", monthly_budget=300.0),
        Category(id=_CHILD, name="Bakery", parent_id=_CID, monthly_budget=0.0),
    ])
    await db.flush()
    db.add(_envelope(_CID, first_month, 300.0))
    await db.commit()


def _txn(
    tid: str, day: date, amount: float, *, category: str = _CID, currency: str = "EUR"
) -> Transaction:
    return Transaction(
        id=tid, account_id="acc_trend", booking_date=day, value_date=day,
        amount=amount, currency=currency, category_id=category,
        counterparty_name="Shop", is_internal_transfer=False,
    )


async def _trend(client: AsyncClient, month_key: str, category_id: str = _CID) -> list[dict]:
    response = await client.get(_URL, params={"month_key": month_key, "category_id": category_id})
    assert response.status_code == 200, response.text
    return response.json()


async def _board_row(client: AsyncClient, month_key: str, category_id: str) -> dict:
    board = (await client.get("/api/v1/budgets/envelopes", params={"month_key": month_key})).json()
    return next(item for item in board["items"] if item["category_id"] == category_id)


async def _envelope_rows(db: AsyncSession) -> int:
    return (await db.execute(select(func.count()).select_from(BudgetEnvelope))).scalar_one()


async def test_twelve_months_up_to_the_month_on_screen_oldest_first(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed(db_session)
    db_session.add_all([
        _txn("t_first", date(2025, 1, 10), -99.0),  # the ledger begins here, before the window
        _txn("t_aug", date(2025, 8, 5), -40.0),
        _txn("t_jun", date(2026, 6, 3), -150.0),
    ])
    await db_session.commit()

    months = await _trend(client, "2026-06")

    assert [m["month_key"] for m in months] == [
        *(f"2025-{month:02d}" for month in range(7, 13)),
        *(f"2026-{month:02d}" for month in range(1, 7)),
    ]
    spent = {m["month_key"]: m["spent_amount"] for m in months}
    assert spent["2025-08"] == pytest.approx(40.0)
    assert spent["2026-06"] == pytest.approx(150.0)
    # Inside the ledger a month with no booking was measured, and it is zero.
    assert spent["2025-09"] == pytest.approx(0.0)


async def test_the_month_on_screen_is_the_spent_the_board_prints(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Net of a refund, with the child's booking in the parent's envelope: one Spent, not two."""
    await _seed(db_session)
    db_session.add_all([
        _txn("t_out", date(2026, 6, 3), -150.0),
        _txn("t_child", date(2026, 6, 9), -50.0, category=_CHILD),
        _txn("t_back", date(2026, 6, 14), 12.5),
    ])
    await db_session.commit()

    months = await _trend(client, "2026-06")
    row = await _board_row(client, "2026-06", _CID)

    assert months[-1]["month_key"] == "2026-06"
    assert months[-1]["spent_amount"] == pytest.approx(187.5)
    assert months[-1]["spent_amount"] == pytest.approx(row["spent_amount"])


async def test_a_child_with_an_envelope_of_its_own_stays_out_of_its_parents_trend(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Walked over the parent alone, the child's 30 would be in the parent's trend and on no row."""
    await _seed(db_session)
    db_session.add_all([
        Category(id=_HOME, name="Home", monthly_budget=0.0),
        Category(id=_GARDEN, name="Garden", parent_id=_HOME, monthly_budget=100.0),
    ])
    await db_session.flush()
    db_session.add_all([
        _envelope(_HOME, "2026-06", 50.0),
        _envelope(_GARDEN, "2026-06", 100.0),
        _txn("t_home", date(2026, 6, 4), -20.0, category=_HOME),
        _txn("t_garden", date(2026, 6, 5), -30.0, category=_GARDEN),
    ])
    await db_session.commit()

    months = await _trend(client, "2026-06", _HOME)
    row = await _board_row(client, "2026-06", _HOME)

    assert months[-1]["spent_amount"] == pytest.approx(20.0)
    assert row["spent_amount"] == pytest.approx(20.0)


async def test_a_month_before_the_ledger_begins_is_left_out_not_drawn_as_zero(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed(db_session)
    db_session.add(_txn("t_mar", date(2026, 3, 12), -25.0))
    await db_session.commit()

    months = await _trend(client, "2026-06")

    assert [m["month_key"] for m in months] == ["2026-03", "2026-04", "2026-05", "2026-06"]
    assert months[0]["spent_amount"] == pytest.approx(25.0)


async def test_a_month_that_has_not_begun_is_not_in_the_trend(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    this_month = month_key_for_date(today_local())
    await _seed(db_session, first_month=this_month)
    db_session.add(_txn("t_now", today_local(), -10.0))
    await db_session.commit()

    months = await _trend(client, shift_month_key(this_month, 2))

    assert [m["month_key"] for m in months] == [this_month]
    assert months[0]["spent_amount"] == pytest.approx(10.0)


async def test_a_month_that_could_not_be_converted_is_withheld_not_zero(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed(db_session)
    db_session.add_all([
        _txn("t_xts", date(2026, 5, 7), -40.0, currency="XTS"),  # a code no rate is ever kept for
        _txn("t_eur", date(2026, 6, 7), -10.0),
    ])
    await db_session.commit()

    months = await _trend(client, "2026-06")

    assert [m["month_key"] for m in months] == ["2026-05", "2026-06"]
    assert months[0]["spent_amount"] is None
    assert months[1]["spent_amount"] == pytest.approx(10.0)


async def test_reading_the_trend_makes_no_envelope_row(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The board's GET makes a month's rows, and a row made in an earlier month moves that
    category's anchor and every balance after it. Twelve months of trend make none."""
    await _seed(db_session)
    db_session.add(_txn("t_first", date(2025, 7, 2), -12.0))
    await db_session.commit()
    before = await _envelope_rows(db_session)

    await _trend(client, "2026-06")

    assert await _envelope_rows(db_session) == before


async def test_a_month_key_that_is_not_a_month_is_refused(client: AsyncClient) -> None:
    response = await client.get(_URL, params={"month_key": "2026-13", "category_id": _CID})
    assert response.status_code == 422
