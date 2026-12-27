"""The salary day's tie-break reads the amount's twin, not the float column (#1852 PR3b).

Two deposits the same number of days from the expected day: the larger amount starts the month.
The amounts are compared as they read, a yen and a dinar each in its own unit, exactly as the float
column compared them; each case also checks that pick against the float rule it replaces.
"""
from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.services import salary_cycle

EARLY, LATE = date(2026, 5, 23), date(2026, 5, 27)


async def _deposit(db: AsyncSession, txn_id: str, day: date, amount: float, currency: str) -> None:
    db.add(Transaction(id=txn_id, account_id="acc_twin", booking_date=day, value_date=day,
                       amount=amount, currency=currency, category_id="cat_salary"))
    await db.flush()


@pytest.mark.parametrize(
    ("early", "late"),
    [
        # A yen amount is larger in yen than its minor units say against a euro's cents.
        ((2601.0, "JPY"), (2600.0, "EUR")),
        ((2599.0, "jpy"), (2600.0, "EUR")),
        # A dinar has three decimals: its minor units are not cents.
        ((2600.123, "KWD"), (2600.13, "EUR")),
        ((2600.5, "KWD"), (2600.49, "USD")),
        ((1999.99, "USD"), (2000.0, "EUR")),
    ],
)
async def test_the_larger_amount_wins_as_the_float_did(
    db_session: AsyncSession, early: tuple[float, str], late: tuple[float, str]
) -> None:
    db_session.add(Account(id="acc_twin", iban="NL90ABNA0123456780", name="Pay", balance=0.0,
                           currency="EUR", is_active=True, is_manual=False))
    await _deposit(db_session, "early", EARLY, *early)
    await _deposit(db_session, "late", LATE, *late)
    float_pick = EARLY if early[0] > late[0] else LATE
    anchor = await salary_cycle.effective_anchor(db_session, 2026, 5, salary_day=25, window=5)
    assert anchor == float_pick


async def test_money_out_on_the_day_starts_no_month(db_session: AsyncSession) -> None:
    db_session.add(Account(id="acc_twin", iban="NL90ABNA0123456780", name="Pay", balance=0.0,
                           currency="EUR", is_active=True, is_manual=False))
    await _deposit(db_session, "refund", date(2026, 5, 25), -100.0, "EUR")
    await _deposit(db_session, "pay", LATE, 2500.0, "JPY")
    anchor = await salary_cycle.effective_anchor(db_session, 2026, 5, salary_day=25, window=5)
    assert anchor == LATE


async def test_money_out_in_the_salary_category_is_no_payday(db_session: AsyncSession) -> None:
    """The salary day is learned from deposits alone, by the twin's sign: salary paid back in three
    other months is not three more paydays, so two months of salary are still too few."""
    db_session.add(Account(id="acc_twin", iban="NL90ABNA0123456780", name="Pay", balance=0.0,
                           currency="EUR", is_active=True, is_manual=False))
    for month in (4, 5):
        await _deposit(db_session, f"pay_{month}", date(2026, month, 25), 2500.0, "EUR")
    for month in (1, 2, 3):
        await _deposit(db_session, f"back_{month}", date(2026, month, 10), -2500.0, "EUR")
    profile = await salary_cycle.detect_salary_profile(db_session, today=date(2026, 6, 1))
    assert (profile.detected, profile.day, profile.months_observed) == (False, None, 2)
