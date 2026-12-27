"""A one-off charge beside a subscription is not its bill (#2270, audit E item 7).

A telecom bill of 30 on the 28th, March to September, then a device charge of 600 to the same
account on 3 October. The amount cluster sets the 600 aside; its last price, its next date and the
bill still due this month must come from the cluster, never from the one-off: else the 30 due on
28 October drops out of this month's upcoming bills and next month is planned at 600. Today is
pinned on 15 October 2026.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
import time_machine
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.category import Category
from app.models.transaction import Transaction
from app.services.recurring_expenses import (
    detect_recurring_expenses,
    invalidate_recurring_cache,
    projected_bill,
)
from tests.test_engine import _account

pytestmark = pytest.mark.asyncio

TODAY = date(2026, 10, 15)
_IBAN = "NL00TELE0002270007"


def _row(n: int, day: date, amount: float) -> Transaction:
    return Transaction(
        id=f"t2270_tel_{n}", account_id="acc_2270_tel", booking_date=day, amount=amount,
        currency="EUR", counterparty_iban=_IBAN, counterparty_name="KPN B.V.",
        description="KPN B.V. factuur", category_id="cat_telecom", is_internal_transfer=False,
    )


@time_machine.travel("2026-10-15 12:00:00", tick=False)
async def test_the_device_charge_is_not_the_bill(db_session: AsyncSession) -> None:
    db_session.add(_account("acc_2270_tel", "NL94TELE0002270007"))
    db_session.add(Category(id="cat_telecom", name="Telecom"))
    await db_session.flush()
    rows = [_row(m, date(2026, m, 28), -30.0) for m in range(3, 10)]
    rows.append(_row(10, date(2026, 10, 3), -600.0))
    db_session.add_all(rows)
    await db_session.commit()
    invalidate_recurring_cache()
    groups = [g for g in await detect_recurring_expenses(db_session, reference=TODAY)
              if g.counterparty_iban == _IBAN or g.key_value == _IBAN]
    assert len(groups) == 1
    group = groups[0]
    # The one-off is in the group: the cluster, not the grouping, is what sets it aside.
    assert date(2026, 10, 3) in {day for day, _ in group.payments} or group.occurrences == 8
    assert group.figures is not None
    assert group.figures.last.amount == Decimal("30.00")
    assert group.next_expected_date == date(2026, 10, 28)
    bill = projected_bill(group, has_profile=False)
    assert bill is not None and bill.amount == Decimal("30.00")
