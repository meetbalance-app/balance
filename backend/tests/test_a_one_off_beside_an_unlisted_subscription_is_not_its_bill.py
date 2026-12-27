"""A one-off beside a subscription whose name is on no brand list is not its bill (#2270, case 7).

A phone bill of 30 on the 28th, March to September, from a provider whose name the brand list
does not know, filed under Telecom; then a device charge of 600 to the same account on 3 October.
The amount cluster that sets a one-off aside ran only for a name on the brand list, so here the 600
was the last payment: the bill still due this month read 600, Safe to spend set 600 aside for
28 October where 30 is due, and next month was planned at 600. A subscription category is the same
evidence as a brand name: the cluster runs for it too. Today is pinned on 15 October 2026.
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
    RecurringExpenseGroup,
    detect_recurring_expenses,
    invalidate_recurring_cache,
    projected_bill,
)
from tests.test_engine import _account

pytestmark = pytest.mark.asyncio

TODAY = date(2026, 10, 15)
_IBAN = "NL00MOBN0002270707"


def _row(n: int, day: date, amount: float, category: str | None) -> Transaction:
    return Transaction(
        id=f"t2270_c7_{n}", account_id="acc_2270_c7", booking_date=day, amount=amount,
        currency="EUR", counterparty_iban=_IBAN, counterparty_name="Mobiel Noord B.V.",
        description="Mobiel Noord factuur", category_id=category, is_internal_transfer=False,
    )


async def _the_group(
    db_session: AsyncSession, category: str, one_off_category: str | None
) -> RecurringExpenseGroup:
    db_session.add(_account("acc_2270_c7", "NL94MOBN0002270707"))
    if await db_session.get(Category, category) is None:
        db_session.add(Category(id=category, name="Telecom"))
    await db_session.flush()
    rows = [_row(m, date(2026, m, 28), -30.0, category) for m in range(3, 10)]
    rows.append(_row(10, date(2026, 10, 3), -600.0, one_off_category))
    db_session.add_all(rows)
    await db_session.commit()
    invalidate_recurring_cache()
    groups = [g for g in await detect_recurring_expenses(db_session, reference=TODAY) if g.counterparty_iban == _IBAN]
    assert len(groups) == 1
    return groups[0]


@pytest.mark.parametrize("one_off_category", ["cat_telecom", None], ids=["filed-with-the-bills", "uncategorised"])
@time_machine.travel("2026-10-15 12:00:00", tick=False)
async def test_the_device_charge_is_not_the_bill_of_an_unlisted_provider(
    db_session: AsyncSession, one_off_category: str | None
) -> None:
    # Most of the bookings decide the category, so a one-off filed elsewhere, or not at all, changes nothing.
    group = await _the_group(db_session, "cat_telecom", one_off_category)
    assert group.figures is not None
    assert group.figures.last.amount == Decimal("30.00")
    assert group.last_date == date(2026, 9, 28)
    assert group.next_expected_date == date(2026, 10, 28)
    bill = projected_bill(group, has_profile=False)
    assert bill is not None and bill.amount == Decimal("30.00")


# On the category alone only a true one-off is set aside: a new price, a bill that varies, two
# bookings of a mandate and a merchant of varying purchases read as before (review of #2270 case 7).
def _monthly(day: int, amounts: list[int], category: str) -> list[tuple[date, int, str]]:
    # The last booking in September 2026, one a month before it.
    months = [2026 * 12 + 8 - back for back in range(len(amounts) - 1, -1, -1)]
    return [(date(m // 12, m % 12 + 1, day), amount, category) for m, amount in zip(months, amounts, strict=True)]


_READ_WHOLE: dict[str, tuple[list[tuple[date, int, str]], bool, dict[str, object] | None]] = {
    "a-settled-price-rise": (
        _monthly(28, [30] * 6 + [45] * 3, "cat_telecom"), False,
        {"monthly": Decimal("45.00"), "last": Decimal("45.00"), "next": date(2026, 10, 28)},
    ),
    "a-bill-that-varies": (
        _monthly(28, [25, 31, 28, 45, 22, 38, 27], "cat_telecom"), False,
        {"monthly": Decimal("28.00"), "last": Decimal("27.00"), "next": date(2026, 10, 28)},
    ),
    "two-bookings-of-a-mandate": (
        _monthly(28, [60, 30], "cat_telecom"), True,
        {"monthly": Decimal("45.00"), "last": Decimal("30.00"), "next": date(2026, 10, 28)},
    ),
    "a-new-price-more-than-double-on-the-last-bookings": (_monthly(28, [25] * 9 + [60] * 2, "cat_telecom"), False, None),
    "a-merchant-of-varying-purchases": (_monthly(15, [12, 48, 13, 9, 35, 11, 60], "cat_entertainment"), False, None),
}


@pytest.mark.parametrize("name", list(_READ_WHOLE))
@time_machine.travel("2026-10-15 12:00:00", tick=False)
async def test_anything_but_a_true_one_off_is_read_as_before(db_session: AsyncSession, name: str) -> None:
    rows, mandate, expected = _READ_WHOLE[name]
    db_session.add(_account("acc_2270_c7", "NL94MOBN0002270707"))
    for category in {category for _, _, category in rows}:
        if await db_session.get(Category, category) is None:
            db_session.add(Category(id=category, name=category))
    await db_session.flush()
    db_session.add_all([
        Transaction(
            id=f"t2270_c7w_{n}", account_id="acc_2270_c7", booking_date=day, amount=-float(amount),
            currency="EUR", counterparty_iban=_IBAN, counterparty_name="Qorvex Diensten",
            description="Qorvex", category_id=category, is_internal_transfer=False,
            sepa_mandate_ref="MANDATE2270" if mandate else None,
        )
        for n, (day, amount, category) in enumerate(rows)
    ])
    await db_session.commit()
    invalidate_recurring_cache()
    groups = [g for g in await detect_recurring_expenses(db_session, reference=TODAY) if g.counterparty_iban == _IBAN]
    if expected is None:
        assert groups == []
        return
    assert len(groups) == 1
    figures = groups[0].figures
    assert figures is not None
    assert figures.monthly_equivalent.amount == expected["monthly"]
    assert figures.last.amount == expected["last"]
    assert groups[0].next_expected_date == expected["next"]
