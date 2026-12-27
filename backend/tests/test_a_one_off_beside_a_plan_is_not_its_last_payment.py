"""A one-off beside a plan is not the plan's last payment (#2750).

A phone plan of 15.00 a month on the 5th and, on the same IBAN, a 399.00 device bought on the
20th. The price already came from the cleaned cluster -- the 15.00 bookings -- but the last payment,
the next date, the label and the category were read from every member, so the 399.00 purchase
became the "last" figure, moved the next expected date to the 20th and lent the group its name and
its category. They are now read from the same cluster the price comes from.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.category import Category
from app.services.recurring_expenses import bills_due, detect_recurring_expenses
from tests.test_engine import _account, _txn

pytestmark = pytest.mark.asyncio

_IBAN = "NL11KPNX0000002750"
_REFERENCE = date(2026, 6, 3)


async def _plan_and_a_device(db: AsyncSession) -> None:
    """Six 15.00 bookings on the 5th, December to May, and one 399.00 on 20 May."""
    account = _account("acc_2750", "NL00TEST0000002750")
    db.add(account)
    db.add_all([
        Category(id="cat_2750_plan", name="Phone & Internet"),
        Category(id="cat_2750_device", name="Shopping"),
    ])
    await db.flush()
    for i, (year, month) in enumerate(
        [(2025, 12), (2026, 1), (2026, 2), (2026, 3), (2026, 4), (2026, 5)], start=1
    ):
        plan = _txn(
            f"plan_2750_{i}", account.id, amount=-15.0, booking_date=date(year, month, 5),
            counterparty_iban=_IBAN, counterparty_name="KPN B.V.",
        )
        plan.category_id = "cat_2750_plan"
        db.add(plan)
    device = _txn(
        "device_2750", account.id, amount=-399.0, booking_date=date(2026, 5, 20),
        counterparty_iban=_IBAN, counterparty_name="KPN Webshop",
    )
    device.category_id = "cat_2750_device"
    db.add(device)
    await db.flush()


async def test_the_last_payment_next_date_label_and_category_come_from_the_plan(
    db_session: AsyncSession,
) -> None:
    await _plan_and_a_device(db_session)

    groups = await detect_recurring_expenses(db_session, reference=_REFERENCE)

    plan = next(group for group in groups if group.key_value == _IBAN)
    assert plan.figures is not None
    assert plan.figures.average.amount == Decimal("15.00")
    assert plan.figures.last.amount == Decimal("15.00")
    assert plan.last_date == date(2026, 5, 5)
    assert plan.next_expected_date == date(2026, 6, 5)
    assert plan.label == "KPN B.V."
    assert plan.category_id == "cat_2750_plan"
    assert plan.category_name == "Phone & Internet"


async def test_a_price_rise_past_the_band_keeps_its_last_payment(db_session: AsyncSession) -> None:
    """Nine months at 7.99, then three at 13.49 on the same day: the old price is still the larger
    cluster, but three bookings after it are a level of their own, not a one-off. The plan stays
    active on its last payment, 5 May, as on main."""
    account = _account("acc_2750_rise", "NL00TEST0000027501")
    db_session.add(account)
    await db_session.flush()
    months = [(2025, m) for m in range(6, 13)] + [(2026, m) for m in range(1, 6)]
    for i, (year, month) in enumerate(months):
        db_session.add(
            _txn(
                f"rise_2750_{i}", account.id, amount=-7.99 if i < 9 else -13.49,
                booking_date=date(year, month, 5),
                counterparty_iban="NL11FLIX0000027501", counterparty_name="Netflix",
            )
        )
    await db_session.flush()

    active = await detect_recurring_expenses(db_session, reference=_REFERENCE, active_only=True)

    plan = next(group for group in active if group.key_value == "NL11FLIX0000027501")
    assert plan.is_active
    assert plan.last_date == date(2026, 5, 5)
    assert plan.figures is not None
    assert plan.figures.last.amount == Decimal("13.49")


async def test_the_first_booking_at_a_new_price_on_its_step_is_the_last_payment(
    db_session: AsyncSession,
) -> None:
    """Nine months at 7.99 to 5 February, then 13.49 on 5 March, a month on: one booking after the
    cluster, but on the cluster's step, so it is the plan's next payment and no one-off. On 3 April
    the last payment is 5 March and only 5 April is still to set aside, not 5 March again."""
    account = _account("acc_2750_step", "NL00TEST0000027502")
    db_session.add(account)
    await db_session.flush()
    months = [(2025, m) for m in range(6, 13)] + [(2026, m) for m in range(1, 4)]
    for i, (year, month) in enumerate(months):
        db_session.add(
            _txn(
                f"step_2750_{i}", account.id, amount=-7.99 if i < 9 else -13.49,
                booking_date=date(year, month, 5),
                counterparty_iban="NL11FLIX0000027502", counterparty_name="Netflix",
            )
        )
    await db_session.flush()
    today = date(2026, 4, 3)

    groups = await detect_recurring_expenses(db_session, reference=today)

    plan = next(group for group in groups if group.key_value == "NL11FLIX0000027502")
    assert plan.is_active
    assert plan.last_date == date(2026, 3, 5)
    assert [due for _, due in bills_due(plan, today=today, until=date(2026, 4, 30))] == [
        date(2026, 4, 5)
    ]


async def _series(db: AsyncSession, tag: str, iban: str, name: str, rows: list[tuple[date, float]]) -> None:
    account = _account(f"acc_2750_{tag}", f"NL00TEST00000{tag}")
    db.add(account)
    await db.flush()
    for i, (booked, amount) in enumerate(rows):
        db.add(
            _txn(
                f"{tag}_2750_{i}", account.id, amount=-amount, booking_date=booked,
                counterparty_iban=iban, counterparty_name=name,
            )
        )
    await db.flush()


async def test_a_missed_month_collected_twice_is_the_plans_next_payment(
    db_session: AsyncSession,
) -> None:
    """15.00 on the 5th, October to March, nothing in April, 30.00 on 5 May: one booking after the
    cluster, two steps on, so the plan's next payment and no one-off. On 10 May the plan is active,
    last paid on 5 May, with June and July still to set aside."""
    iban = "NL11KPNX0000027503"
    plan = [(date(2025, m, 5), 15.0) for m in (10, 11, 12)] + [(date(2026, m, 5), 15.0) for m in (1, 2, 3)]
    await _series(db_session, "27503", iban, "KPN B.V.", [*plan, (date(2026, 5, 5), 30.0)])
    today = date(2026, 5, 10)

    groups = await detect_recurring_expenses(db_session, reference=today, active_only=True)

    group = next(group for group in groups if group.key_value == iban)
    assert group.last_date == date(2026, 5, 5)
    assert [due for _, due in bills_due(group, today=today, until=date(2026, 7, 31))] == [
        date(2026, 6, 5), date(2026, 7, 5)
    ]


async def test_a_new_price_on_a_new_day_is_the_plans_next_payment(db_session: AsyncSession) -> None:
    """7.99 on the 5th, June to March, then 13.49 on 15 April: one booking after the cluster, more than
    a step on, so the plan's next payment and no one-off. On 10 May the plan is active, last paid on
    15 April, with May, June and July still to set aside."""
    iban = "NL11FLIX0000027504"
    plan = [(date(2025, m, 5), 7.99) for m in range(6, 13)] + [(date(2026, m, 5), 7.99) for m in (1, 2, 3)]
    await _series(db_session, "27504", iban, "Netflix", [*plan, (date(2026, 4, 15), 13.49)])
    today = date(2026, 5, 10)

    groups = await detect_recurring_expenses(db_session, reference=today, active_only=True)

    group = next(group for group in groups if group.key_value == iban)
    assert group.last_date == date(2026, 4, 15)
    assert [due for _, due in bills_due(group, today=today, until=date(2026, 7, 31))] == [
        date(2026, 5, 5), date(2026, 6, 5), date(2026, 7, 5)
    ]
