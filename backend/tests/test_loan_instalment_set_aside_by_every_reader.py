"""A loan's or a mortgage's instalment is set aside once by every reader of the bills, not by Safe
to spend alone (#2859, items 3 and 4; the owner's ruling of 14 November 2026, #2826 APP-6).

Safe to spend sets the instalment aside (`detect_recurring_expenses(..., loan_payments=True)`). The
forecast's month-end balance of the payment accounts and the copilot's "which bills are still coming"
read the detector without it, so the 1,200 the mortgage takes on the 28th was missing from both. The
instalment is no expense (a transfer to an own account, which the cashflow leaves out): the
forecast's expenses and net worth stay as they were, only the payment accounts' balance drops by it.

After a rate reset (item 4) the instalment that took the last one's place is the new price, not the
typical amount of the months before it: a mortgage that went from 1,000 to 1,100 is set aside at 1,100.
"""
from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money
from app.models.account import Account
from app.models.transaction import Transaction
from app.schemas.assistant import AssistantQuery
from app.services import assistant
from app.services.recurring_expenses import invalidate_recurring_cache

pytestmark = pytest.mark.asyncio

_NOW = datetime(2026, 6, 5, 12, 0, tzinfo=ZoneInfo("Europe/Amsterdam"))
_CURRENT_IBAN = "NL00LNEV0000000001"
_MORTGAGE_IBAN = "NL00LNEV0000000002"


def _months_back() -> list[date]:
    """The 28th of the twelve months before June 2026, oldest first."""
    days = []
    for k in range(12, 0, -1):
        month = 6 - k
        year, month = (2026, month) if month >= 1 else (2025, month + 12)
        days.append(date(year, month, 28))
    return days


async def _ledger(db: AsyncSession, instalments: list[float], *, groceries: bool = False) -> None:
    """A current account of 3,000 and a mortgage kept by hand, paid on the 28th of each month; with
    ``groceries``, 600 a month of one-off shopping from 1 June 2025 on, the forecast's baseline."""
    db.add_all([
        Account(id="acc_ev_cur", iban=_CURRENT_IBAN, name="Current", balance=3000.0, currency="EUR",
                is_active=True, is_manual=False, is_own_account=True),
        Account(id="acc_ev_mort", iban=_MORTGAGE_IBAN, name="Mortgage", balance=-200000.0,
                currency="EUR", is_active=True, is_manual=True, is_own_account=True,
                manual_account_kind="debt", balance_source="user"),
    ])
    await db.flush()
    for i, (day, amount) in enumerate(zip(_months_back(), instalments, strict=True)):
        db.add(Transaction(
            id=f"ev_mort_{i}", account_id="acc_ev_cur", booking_date=day, value_date=day, amount=-amount,
            currency="EUR", counterparty_name="Mortgage bank", counterparty_iban=_MORTGAGE_IBAN,
            sepa_mandate_ref="MND-EV-MORT", is_internal_transfer=False,
        ))
    if groceries:
        for i, day in enumerate(_months_back()):
            first = day.replace(day=1)
            for j, shop_day in enumerate((first, first.replace(day=14))):
                db.add(Transaction(
                    id=f"ev_shop_{i}_{j}", account_id="acc_ev_cur", booking_date=shop_day, value_date=shop_day,
                    amount=-300.0, currency="EUR", counterparty_name=f"Market {i} {j}", is_internal_transfer=False,
                ))
    await db.commit()


async def _cards(client: AsyncClient) -> tuple[dict, dict]:
    invalidate_recurring_cache()
    safe = (await client.get("/api/v1/dashboard/safe-to-spend")).json()
    forecast = (await client.get("/api/v1/dashboard/forecast")).json()
    assert safe["buffer"] == 3000.0, safe["buffer_trace"]
    assert forecast["current_balance"] == 3000.0
    return safe, forecast


async def _copilot_bills(db: AsyncSession) -> tuple[float, list[tuple[str, float]]]:
    june = AssistantQuery(intent="upcoming_bills", date_from=date(2026, 6, 1), date_to=date(2026, 6, 30),
                          period_label="custom")
    answer = await assistant.execute_query(db, june, source="test")
    value = answer.value.amount if isinstance(answer.value, Money) else answer.value
    rows = [(row.label, float(row.amount.amount if isinstance(row.amount, Money) else row.amount))
            for row in answer.rows]
    return float(value), rows


async def test_the_forecast_sets_the_instalment_against_the_month_end_balance(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Nothing but the mortgage: Safe to spend keeps 1,200 back, so the payment accounts end June at
    1,800, and the forecast says so. The instalment is no expense and moves no net worth."""
    with time_machine.travel(_NOW, tick=False):
        await _ledger(db_session, [1200.0] * 12)
        safe, forecast = await _cards(client)

    assert (safe["upcoming_bills"], safe["safe_to_spend"]) == (1200.0, 1800.0), safe["bills"]
    assert forecast["projected_balance"] == 1800.0, (
        f"projected balance {forecast['projected_balance']}, expected net remaining "
        f"{forecast['expected_net_remaining']}"
    )
    assert forecast["projected_expenses"] == 0.0
    assert forecast["projected_net_worth"] == forecast["current_net_worth"]


async def test_the_instalment_does_not_shrink_the_spending_baseline(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """600 a month of shopping beside the mortgage. The baseline never held the instalment (the
    cashflow leaves a payment to an own account out), so it is not taken out of it either: 25 of 30
    days of 600 still to spend (500) and the 1,200, from 3,000, is 1,300."""
    with time_machine.travel(_NOW, tick=False):
        await _ledger(db_session, [1200.0] * 12, groceries=True)
        _safe, forecast = await _cards(client)

    assert forecast["baseline_expenses"] == 600.0
    assert forecast["projected_expenses"] == 500.0
    assert forecast["projected_balance"] == 1300.0


async def test_the_copilot_lists_the_instalment_among_the_bills_still_to_come(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    with time_machine.travel(_NOW, tick=False):
        await _ledger(db_session, [1200.0] * 12)
        safe, _forecast = await _cards(client)
        value, rows = await _copilot_bills(db_session)

    assert (value, rows) == (safe["upcoming_bills"], [("Mortgage bank", 1200.0)])


@pytest.mark.parametrize(
    ("instalments", "set_aside"),
    [
        ([1000.0] * 11 + [1100.0], 1100.0),
        ([1000.0] * 10 + [1100.0] * 2, 1100.0),
        ([500.0] * 10 + [600.0] * 2, 600.0),
        ([1000.0] * 7 + [1080.0] * 5, 1080.0),
    ],
    ids=["reset-last-month", "reset-two-months-ago", "rise-of-a-fifth", "rise-under-a-tenth"],
)
async def test_after_a_rate_reset_the_new_instalment_is_set_aside(
    client: AsyncClient, db_session: AsyncSession, instalments: list[float], set_aside: float
) -> None:
    """The instalment that took the last one's place, on its day, is the price from now on: every
    reader sets the new amount aside, not the typical amount of the months before the reset."""
    with time_machine.travel(_NOW, tick=False):
        await _ledger(db_session, instalments)
        safe, forecast = await _cards(client)
        value, _rows = await _copilot_bills(db_session)

    assert [b["amount"] for b in safe["bills"]] == [set_aside], safe["bills"]
    assert safe["safe_to_spend"] == 3000.0 - set_aside
    assert forecast["projected_balance"] == 3000.0 - set_aside
    assert value == set_aside


@pytest.mark.parametrize(
    "instalments",
    [[500.0] * 11 + [1000.0], [500.0] * 11 + [10000.0]],
    ids=["twice-the-instalment", "a-lump-sum"],
)
async def test_a_payment_of_twice_the_instalment_or_more_is_no_new_instalment(
    client: AsyncClient, db_session: AsyncSession, instalments: list[float]
) -> None:
    """Paid in the instalment's place at twice its amount or more: a month collected twice or an extra
    repayment, no new price. The typical instalment stays the bill, so an extra never sets itself aside."""
    with time_machine.travel(_NOW, tick=False):
        await _ledger(db_session, instalments)
        safe, _forecast = await _cards(client)

    assert [b["amount"] for b in safe["bills"]] == [500.0], safe["bills"]
