"""A bill filed on a subcategory is planned on the envelope its Spent lands in (#1611).

WHAT WAS WRONG. An envelope's Spent is its whole branch since #1255, but what it still had coming
was keyed on the exact category of each charge. The budget dialog offers top-level categories only
and the shipped tree files bills on their children — insurance under fixed costs, rent under
housing — so on a default setup almost every bill counted in Spent the day it booked and was never
planned before it. The row's planned figure, the detail's expected end of the month, the pace alert
and Fill to target all read that one map, and all four were silent.

WHAT THESE PIN. The fold takes Spent's walk: a subcategory with an envelope of its own keeps its
charges, and a charge in no envelope's branch, or on a category left out of the totals, is on none.
And every charge carries Safe to spend's price and test: the last amount when a bill went up, and
a bill due today still to come until it books (#1608).
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money
from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction
from app.schemas.money import money_number
from app.services.alerts import detect_alerts
from app.services.budget_envelopes import plan_auto_assign
from app.services.budget_planned import planned_for_month
from app.services.recurring_expenses import invalidate_recurring_cache

pytestmark = pytest.mark.asyncio

_PARENT = "cat_fixed_1611"
_CHILD = "cat_insurance_1611"
_TODAY = date(2026, 6, 5)


async def _seed(
    db: AsyncSession,
    *,
    premiums: tuple[float, float, float, float] = (120.0, 120.0, 120.0, 120.0),
    parent_budget: float = 300.0,
) -> None:
    """A budgeted *Fixed costs* with an unbudgeted *Insurance* under it, and four monthly premiums
    filed on *Insurance* on the 10th, February to May 2026. The detector expects the next one on
    10 June, the premium's own day (#1639): after 5 June and inside the month."""
    db.add(
        Account(
            id="acc_1611", iban="NL91SPNRBRCH0001", name="Payment account",
            balance=0.0, currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    db.add(Category(id=_PARENT, name="Fixed costs 1611", monthly_budget=parent_budget))
    db.add(Category(id=_CHILD, name="Insurance 1611", monthly_budget=0.0, parent_id=_PARENT))
    await db.flush()
    for month, premium in zip((2, 3, 4, 5), premiums, strict=True):
        day = date(2026, month, 10)
        db.add(
            Transaction(
                id=f"txn_1611_{month}", account_id="acc_1611",
                booking_date=day, value_date=day, amount=-premium, currency="EUR",
                category_id=_CHILD, counterparty_name="Insurer East",
                is_internal_transfer=False,
            )
        )
    await db.commit()
    invalidate_recurring_cache()


async def test_a_bill_on_a_subcategory_is_planned_on_the_budgeted_category_above_it(
    db_session: AsyncSession,
) -> None:
    """The issue's own case: Fixed costs carries the budget, its child Insurance the premium."""
    await _seed(db_session)

    planned = await planned_for_month(
        db_session, month_key="2026-06", category_ids=[_PARENT], today=_TODAY
    )

    assert _PARENT in planned, "the premium on Insurance comes out of Fixed costs"
    assert float(planned[_PARENT].total_in_base.amount) == pytest.approx(120.0)
    assert planned[_PARENT].count == 1
    assert planned[_PARENT].next_date == date(2026, 6, 10)
    assert _CHILD not in planned, "a category without an envelope keys nothing"


async def test_a_subcategory_with_an_envelope_of_its_own_keeps_its_bill(
    db_session: AsyncSession,
) -> None:
    """NOTHING COUNTS TWICE, and the walk stops where Spent's does (`board_subtrees`): a descendant
    that is itself an envelope keeps its charges, and none of them reaches the ancestor."""
    await _seed(db_session)

    planned = await planned_for_month(
        db_session, month_key="2026-06", category_ids=[_PARENT, _CHILD], today=_TODAY
    )

    assert float(planned[_CHILD].total_in_base.amount) == pytest.approx(120.0)
    assert _PARENT not in planned


async def test_a_bill_in_no_envelopes_branch_is_on_no_envelope(db_session: AsyncSession) -> None:
    """As its spend is: a charge under a category no envelope stands for is on none of them."""
    await _seed(db_session)

    planned = await planned_for_month(
        db_session, month_key="2026-06", category_ids=["cat_groceries"], today=_TODAY
    )

    assert planned == {}


async def test_a_bill_on_a_category_left_out_of_the_totals_is_on_no_envelope(
    db_session: AsyncSession,
) -> None:
    """As its spend is: Spent leaves a category excluded from the totals out of every branch
    (`_cashflow_spend_filters`), so a charge filed there is planned on none either. Folded into the
    parent it would be planned there and never spent there."""
    await _seed(db_session)
    child = await db_session.get(Category, _CHILD)
    assert child is not None
    child.is_excluded_from_cashflow = True
    await db_session.commit()

    planned = await planned_for_month(
        db_session, month_key="2026-06", category_ids=[_PARENT], today=_TODAY
    )

    assert planned == {}


async def test_a_bill_that_went_up_is_planned_at_its_last_amount(db_session: AsyncSession) -> None:
    """SAFE TO SPEND'S PRICE (`projected_bill`): three premiums of 100 and then one of 130.
    The detector's typical amount stays 100; the card sets 130 aside, and so does the envelope."""
    await _seed(db_session, premiums=(100.0, 100.0, 100.0, 130.0))

    planned = await planned_for_month(
        db_session, month_key="2026-06", category_ids=[_PARENT], today=_TODAY
    )

    assert float(planned[_PARENT].total_in_base.amount) == pytest.approx(130.0)
    assert planned[_PARENT].charges_in_base[0][2] == Money(Decimal(130), "EUR")


async def test_a_bill_due_today_is_still_to_come_until_it_books(db_session: AsyncSession) -> None:
    """SAFE TO SPEND'S TEST (`bill_still_due`, #1608): a bill counts until the bank books it. On 10
    June the premium due that day has not booked, so the card still sets it aside and the parent's
    envelope still plans it. Once it books it is in Spent, and nothing is left planned."""
    await _seed(db_session)

    planned = await planned_for_month(
        db_session, month_key="2026-06", category_ids=[_PARENT], today=date(2026, 6, 10)
    )

    assert _PARENT in planned, "a premium due today that has not booked is still to come"
    assert float(planned[_PARENT].total_in_base.amount) == pytest.approx(120.0)
    assert planned[_PARENT].next_date == date(2026, 6, 10)

    booked = date(2026, 6, 10)
    db_session.add(
        Transaction(
            id="txn_1611_6", account_id="acc_1611",
            booking_date=booked, value_date=booked, amount=-120.0, currency="EUR",
            category_id=_CHILD, counterparty_name="Insurer East",
            is_internal_transfer=False,
        )
    )
    await db_session.commit()
    invalidate_recurring_cache()

    after = await planned_for_month(
        db_session, month_key="2026-06", category_ids=[_PARENT], today=date(2026, 6, 10)
    )

    assert after == {}, "a premium that booked is in Spent, not planned a second time"


@time_machine.travel("2026-06-05 12:00:00", tick=False)
async def test_the_board_row_of_the_parent_carries_it(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Over the wire, where the reader sees it: the parent's row plans the premium, and the
    detail's third figure subtracts it — 300 available, 120 coming, 180 at the end of June."""
    await _seed(db_session)

    response = await client.get("/api/v1/budgets/envelopes", params={"month_key": "2026-06"})
    assert response.status_code == 200, response.text
    row = next(item for item in response.json()["items"] if item["category_id"] == _PARENT)

    assert row["planned_amount"] == pytest.approx(120.0)
    assert row["planned_count"] == 1
    assert [charge["amount"] for charge in row["planned_charges"]] == [pytest.approx(120.0)]
    assert row["available_amount"] == pytest.approx(300.0)
    assert row["expected_end_of_month"] == pytest.approx(180.0)


@time_machine.travel("2026-06-05 12:00:00", tick=False)
async def test_the_pace_alert_reads_it_on_the_parent(db_session: AsyncSession) -> None:
    """The pace pass projects the envelope's own planned charges (#1044), so it takes the fold with
    it: 40 spent in the branch by 5 June and an 80 premium still to come on the child land at 120%
    of a budget of 100 — a warning on Fixed costs, where there was none."""
    await _seed(db_session, premiums=(80.0, 80.0, 80.0, 80.0), parent_budget=100.0)
    day = date(2026, 6, 2)
    db_session.add(
        Transaction(
            id="txn_1611_june", account_id="acc_1611", booking_date=day, value_date=day,
            amount=-40.0, currency="EUR", category_id=_CHILD,
            counterparty_name="Travel insurer", is_internal_transfer=False,
        )
    )
    await db_session.commit()
    invalidate_recurring_cache()

    alerts = await detect_alerts(db_session, low_balance_threshold=0.0, reference=_TODAY)
    pace = [alert for alert in alerts if alert.kind == "budget_pace"]

    assert [alert.category_id for alert in pace] == [_PARENT]
    assert money_number(pace[0].amount) == pytest.approx(120.0)


@time_machine.travel("2026-06-05 12:00:00", tick=False)
async def test_fill_to_target_funds_it_on_the_parent(db_session: AsyncSession) -> None:
    """`toTarget` covers what is still coming, read from the same map: Fixed costs holds 100 with
    120 due on its child, so filling the month asks 20 for it. It asked nothing, and called the
    month funded while the premium was not."""
    await _seed(db_session, parent_budget=100.0)

    plan = await plan_auto_assign(
        db_session,
        month_key="2026-06",
        strategy="toTarget",
        category_ids=[_PARENT],
    )

    assert plan.wanted == Money(Decimal(20), "EUR")
