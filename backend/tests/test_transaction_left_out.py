"""One booking left out of the totals on its own, and the step after a debt that offers it (#604, F13).

The only way to keep one booking out of income, spending and cashflow was a category marked
*Exclude from totals* — a category made to mark one row. The flag is on the booking now, and every
reader that honours the category exclusion honours it too; the balance is not one of them.

Each "is left out" assertion stands beside an ordinary row that must survive, so an endpoint that
returned nothing would fail here rather than pass.
"""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import MONEY_EPSILON
from app.models.account import Account
from app.models.category import Category
from app.models.manual_asset import ManualAsset, ManualAssetValuation
from app.models.transaction import Transaction
from app.services import report_scope


async def _spent(db: AsyncSession, month: str, category_ids: list[str]) -> dict[str, float]:
    """The board's spend per envelope at the conversion the database holds, as numbers to compare
    (`_sum_spending_for_month_in_base`, #1849); NaN where it is withheld."""
    from app.services import budget_envelopes, exact_figures

    exact = await budget_envelopes._sum_spending_for_month_in_base(
        db, month, category_ids, *await exact_figures.conversion(db)
    )
    return {cid: math.nan if spent is None else float(spent.amount) for cid, spent in exact.items()}

DAY = date(2026, 5, 12)
ORDINARY = 40.0
LEFT_OUT = 300.0


async def _seed(db: AsyncSession) -> None:
    db.add(Account(id="acc_f13", iban="NL90ABNA0123456740", name="Current", balance=1000.0,
                   currency="EUR", is_active=True, is_manual=False))
    db.add(Category(id="cat_f13", name="Groceries", monthly_budget=500.0, is_excluded_from_cashflow=False))
    await db.flush()
    for tid, amount, left_out in (("t_f13_ordinary", ORDINARY, False), ("t_f13_left_out", LEFT_OUT, True)):
        db.add(Transaction(id=tid, account_id="acc_f13", booking_date=DAY, value_date=DAY,
                           amount=-amount, currency="EUR", counterparty_name="Shop", category_id="cat_f13",
                           counterparty_iban="NL00EXTERNAL000009", excluded_from_reports=left_out))
    await db.commit()


@pytest.mark.asyncio
async def test_a_booking_left_out_is_not_in_the_day_total(client: AsyncClient, db_session: AsyncSession) -> None:
    await _seed(db_session)
    response = await client.get(
        "/api/v1/dashboard/daily-spend", params={"from_date": DAY.isoformat(), "to_date": DAY.isoformat()}
    )
    assert response.status_code == 200, response.text
    days = {row["day"]: row["total"] for row in response.json()["days"]}
    assert days.get(DAY.isoformat(), 0.0) == pytest.approx(ORDINARY), f"{LEFT_OUT} would mean the flag was ignored"


@pytest.mark.asyncio
async def test_a_booking_left_out_is_not_in_the_category_trends(client: AsyncClient, db_session: AsyncSession) -> None:
    await _seed(db_session)
    one = await client.get("/api/v1/dashboard/category-trend", params={"category_id": "cat_f13", "year": DAY.year})
    assert one.status_code == 200, one.text
    assert {row["month"]: row["total"] for row in one.json()}[DAY.month] == pytest.approx(ORDINARY)
    many = await client.get("/api/v1/dashboard/multi-category-trend", params={"year": DAY.year})
    assert many.status_code == 200, many.text
    groceries = next(item for item in many.json() if item["category_id"] == "cat_f13")
    assert groceries["months"][DAY.month - 1] == pytest.approx(ORDINARY)


@pytest.mark.asyncio
async def test_a_booking_left_out_spends_no_envelope(db_session: AsyncSession) -> None:
    await _seed(db_session)
    spent = await _spent(db_session, "2026-05", ["cat_f13"])
    assert spent.get("cat_f13", 0.0) == pytest.approx(ORDINARY, abs=MONEY_EPSILON)


@pytest.mark.asyncio
async def test_the_row_menu_sets_and_clears_it_and_touches_nothing_else(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed(db_session)
    on = await client.patch("/api/v1/transactions/t_f13_ordinary", json={"excluded_from_reports": True})
    assert on.status_code == 200, on.text
    assert on.json()["excluded_from_reports"] is True
    assert on.json()["category_id"] == "cat_f13"
    assert on.json()["is_manual_override"] is False, "a fact about the booking teaches the engine nothing"
    off = await client.patch("/api/v1/transactions/t_f13_ordinary", json={"excluded_from_reports": False})
    assert off.json()["excluded_from_reports"] is False
    account = (await client.get("/api/v1/accounts/acc_f13")).json()
    assert account["balance"] == pytest.approx(1000.0), "the balance is not a total the flag leaves"


@pytest.mark.asyncio
async def test_the_report_scope_keeps_it_out_even_where_it_lifts_the_transfer_net(db_session: AsyncSession) -> None:
    """Its own clause, so `for_own_transfers` — which lifts the category net by its text — keeps it."""
    scoped = await report_scope.build_scope(db_session, report_scope.SCOPE_CASHFLOW)
    clause = str(Transaction.excluded_from_reports.is_(False))
    assert clause in [str(c) for c in scoped.conditions]
    assert clause in [str(c) for c in report_scope.for_own_transfers(scoped).conditions]


async def _debt(db: AsyncSession, *, kind: str = "loan", value: float = 25_000.0, stated: date = DAY) -> str:
    db.add(ManualAsset(id=f"a_{kind}", name="Loan", kind=kind, current_value=value, currency="EUR", is_active=True))
    await db.flush()
    db.add(ManualAssetValuation(id=f"v_{kind}", asset_id=f"a_{kind}", as_of=stated, value=value, source="manual",
                                created_at=datetime(2026, 5, 12, 12, 0)))
    await db.commit()
    return f"a_{kind}"


def _income(db: AsyncSession, tid: str, amount: float, day: date) -> None:
    db.add(Transaction(id=tid, account_id="acc_f13", booking_date=day, value_date=day, amount=amount,
                       currency="EUR", counterparty_name="ING BANK N.V."))


@pytest.mark.asyncio
async def test_the_step_offers_what_came_in_within_a_week_and_a_percent(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed(db_session)
    _income(db_session, "t_payout", 25_000.0, DAY - timedelta(days=3))
    _income(db_session, "t_close", 24_900.0, DAY + timedelta(days=2))   # within 1%
    _income(db_session, "t_too_far", 25_000.0, DAY + timedelta(days=9))  # outside the week
    _income(db_session, "t_too_big", 25_300.0, DAY)                      # outside 1%
    await db_session.commit()
    asset = await _debt(db_session)

    response = await client.get(f"/api/v1/assets/{asset}/incoming-candidates")
    assert response.status_code == 200, response.text
    found = [row["transaction_id"] for row in response.json()]
    # Nearest day first; both offered, none chosen.
    assert found == ["t_close", "t_payout"]
    assert response.json()[0]["counterparty_name"] == "ING BANK N.V."
    assert response.json()[0]["account_name"] == "Current"


@pytest.mark.asyncio
async def test_an_asset_has_no_step_and_a_debt_without_a_match_has_none(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed(db_session)
    house = await _debt(db_session, kind="property", value=300_000.0)
    assert (await client.get(f"/api/v1/assets/{house}/incoming-candidates")).json() == []
    loan = await _debt(db_session, kind="loan", value=12_345.0)
    assert (await client.get(f"/api/v1/assets/{loan}/incoming-candidates")).json() == []


@pytest.mark.asyncio
async def test_the_summary_counts_the_bookings_left_out_on_their_own(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The eye on the income figure names them (her answer of 24 September) — one left out in an
    ordinary category counts; one whose whole category is excluded does not, the category says it;
    and only an incoming one, since the eye explains Income (her answer B7, #1338)."""
    await _seed(db_session)
    db_session.add(Category(id="cat_f13_out", name="Bouwdepot F13", is_excluded_from_cashflow=True))
    await db_session.flush()
    db_session.add(Transaction(id="t_f13_both", account_id="acc_f13", booking_date=DAY, value_date=DAY,
                               amount=-75.0, currency="EUR", counterparty_name="Aannemer", category_id="cat_f13_out",
                               counterparty_iban="NL00EXTERNAL000009", excluded_from_reports=True))
    # And the incoming one the Income eye is about (#1338, her answer B7): only this one counts,
    # because the eye stands beside Income and an outgoing booking is not in that figure.
    db_session.add(Transaction(id="t_f13_in", account_id="acc_f13", booking_date=DAY, value_date=DAY,
                               amount=40.0, currency="EUR", counterparty_name="Refund Shop", category_id="cat_f13",
                               counterparty_iban="NL00EXTERNAL000009", excluded_from_reports=True))
    await db_session.commit()
    response = await client.get(
        "/api/v1/dashboard/summary", params={"from_date": DAY.isoformat(), "to_date": DAY.isoformat()}
    )
    assert response.status_code == 200, response.text
    assert response.json()["left_out_bookings"] == 1


@pytest.mark.asyncio
async def test_the_stamp_names_what_was_left_out_only_in_its_own_window(db_session: AsyncSession) -> None:
    """Her answer of 24 September: "single bookings excluded" only when one falls in the block's
    period and scope; "categories excluded" likewise; both when both; nothing for `activity`."""
    await _seed(db_session)  # one booking left out on its own, on DAY
    scoped = await report_scope.build_scope(db_session, report_scope.SCOPE_CASHFLOW)

    same_day = await report_scope.left_out_in_window(db_session, scoped, date_from=DAY, date_to=DAY)
    assert same_day == {"categories": False, "single_bookings": True}
    other_month = await report_scope.left_out_in_window(
        db_session, scoped, date_from=date(2026, 7, 1), date_to=date(2026, 7, 31)
    )
    assert other_month == {"categories": False, "single_bookings": False}

    db_session.add(Category(id="cat_f13_out", name="Bouwdepot F13", is_excluded_from_cashflow=True))
    await db_session.flush()
    db_session.add(Transaction(id="t_f13_cat", account_id="acc_f13", booking_date=DAY, value_date=DAY,
                               amount=-75.0, currency="EUR", counterparty_name="Aannemer", category_id="cat_f13_out",
                               counterparty_iban="NL00EXTERNAL000009"))
    await db_session.commit()
    both = await report_scope.left_out_in_window(db_session, scoped, date_from=DAY, date_to=DAY)
    assert both == {"categories": True, "single_bookings": True}

    activity = await report_scope.build_scope(db_session, report_scope.SCOPE_ACTIVITY)
    assert await report_scope.left_out_in_window(db_session, activity, date_from=DAY, date_to=DAY) is None
