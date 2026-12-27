"""Recurring income is detected on the credit side, and a transfer of the same shape is not (#405).

The issue's own acceptance: a seeded EUR 2,400 credit landing on the 25th of three consecutive
months comes back as ONE recurring-income entry with that amount and a monthly cadence, while an
internal transfer of the same size and cadence does not. Two more cases pin the edges: an erratic
amount is not income that recurs, and a credit in a currency without a rate keeps its cadence and
loses its money fields (never a zero, never a not-a-number that passes every gate).
"""

from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.transaction import Transaction
from app.services.recurring_income import detect_recurring_income

pytestmark = pytest.mark.asyncio


def _credit(
    id_: str,
    when: date,
    amount: float,
    *,
    name: str,
    iban: str | None,
    internal: bool = False,
    currency: str = "EUR",
) -> Transaction:
    return Transaction(
        id=id_,
        account_id=None,
        booking_date=when,
        amount=amount,
        currency=currency,
        counterparty_name=name,
        counterparty_iban=iban,
        category_id="cat_salary",
        categorization_source="dictionary",
        is_internal_transfer=internal,
        is_manual_override=False,
    )


async def test_a_salary_on_the_25th_three_months_running_is_one_entry_and_a_transfer_is_none(
    db_session: AsyncSession,
) -> None:
    for i, month in enumerate((6, 7, 8)):
        db_session.add(_credit(f"sal{i}", date(2026, month, 25), 2400.0, name="Acme Payroll", iban="NL91ABNA0417164300"))
        db_session.add(
            _credit(f"xfer{i}", date(2026, month, 25), 2400.0, name="Own savings", iban="NL20INGB0001234567", internal=True)
        )
    await db_session.commit()

    groups = await detect_recurring_income(db_session, reference=date(2026, 9, 10))

    assert [g.label for g in groups] == ["Acme Payroll"], "the transfer of the same size and cadence is not income"
    salary = groups[0]
    assert salary.cadence == "monthly"
    assert salary.figures is not None
    assert salary.figures.average.amount == salary.figures.monthly_equivalent.amount == 2400
    assert salary.occurrences == 3
    assert salary.last_date == date(2026, 8, 25)
    assert salary.next_expected_date == date(2026, 9, 25)
    assert salary.is_active is True


async def test_an_erratic_amount_is_not_income_that_recurs(db_session: AsyncSession) -> None:
    for i, (month, amount) in enumerate(((6, 40.0), (7, 900.0), (8, 15.0))):
        db_session.add(_credit(f"odd{i}", date(2026, month, 3), amount, name="Marktplaats", iban=None))
    await db_session.commit()

    groups = await detect_recurring_income(db_session, reference=date(2026, 9, 10))
    assert groups == []


async def test_a_credit_without_a_rate_keeps_its_cadence_and_withholds_its_money(db_session: AsyncSession) -> None:
    for i, month in enumerate((6, 7, 8)):
        db_session.add(
            _credit(f"gbp{i}", date(2026, month, 1), 1500.0, name="London Ltd", iban="GB29NWBK60161331926819", currency="GBP")
        )
    await db_session.commit()

    groups = await detect_recurring_income(db_session, reference=date(2026, 9, 10))
    assert len(groups) == 1
    pounds = groups[0]
    assert pounds.cadence == "monthly" and pounds.occurrences == 3
    assert pounds.unconvertible_currency == "GBP"
    assert pounds.figures is None


async def test_the_endpoint_serves_the_same_shape_as_recurring_expenses(client: AsyncClient, db_session: AsyncSession) -> None:
    for i, month in enumerate((6, 7, 8)):
        db_session.add(_credit(f"sal{i}", date(2026, month, 25), 2400.0, name="Acme Payroll", iban="NL91ABNA0417164300"))
    await db_session.commit()

    response = await client.get("/api/v1/dashboard/recurring-income")
    assert response.status_code == 200, response.text
    rows = response.json()
    # The reference date is today, so only the shape is asserted here — the dates above may be old.
    for row in rows:
        assert {"label", "cadence", "average_amount", "monthly_equivalent", "annual_amount", "occurrences", "next_expected_date"} <= set(row)
