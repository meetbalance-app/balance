"""#1338 — the rows under a KPI are the rows the KPI counts.

The drill-down under Income and Expenses sent two of the figure's conditions — no transfers, no
excluded categories — and not the rest: the figure counts only active synced accounts and drops a
counterparty that is an own account. So the list under Income held a manual account's rows, an
inactive account's rows and a transfer the matcher had not paired, and counted more than the
figure above it. `kpi_scope` asks the list for the figure's own scope.
"""

from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction

pytestmark = pytest.mark.asyncio

DAY = date(2026, 5, 12)
PERIOD = {"from_date": "2026-05-01", "to_date": "2026-05-31"}
# What the dashboard's drill-down sends beside the period and the direction.
DRILLDOWN = {"exclude_internal": True, "exclude_excluded_categories": True, "kpi_scope": True}
EXTERNAL = "NL00EXTERNAL000009"


async def _seed(db: AsyncSession) -> None:
    db.add(Account(id="acc_kpi_synced", iban="NL10BANK0000001338", name="Current", balance=1000.0,
                   currency="EUR", is_active=True, is_manual=False))
    db.add(Account(id="acc_kpi_manual", iban="NL20BANK0000001338", name="Savings", balance=500.0,
                   currency="EUR", is_active=True, is_manual=True))
    db.add(Account(id="acc_kpi_closed", iban="NL30BANK0000001338", name="Closed", balance=0.0,
                   currency="EUR", is_active=False, is_manual=False))
    await db.flush()
    rows = (
        ("t_kpi_salary", "acc_kpi_synced", 2000.0, EXTERNAL),  # counted
        ("t_kpi_shop", "acc_kpi_synced", -50.0, EXTERNAL),  # counted
        ("t_kpi_manual", "acc_kpi_manual", 500.0, EXTERNAL),  # a manual account: not in the figure
        ("t_kpi_closed", "acc_kpi_closed", 300.0, EXTERNAL),  # an inactive account: not in the figure
        ("t_kpi_from_own", "acc_kpi_synced", 100.0, "NL20BANK0000001338"),  # from an own account
        ("t_kpi_to_own", "acc_kpi_synced", -80.0, "NL20BANK0000001338"),  # to an own account
    )
    for tid, account_id, amount, counterparty in rows:
        db.add(Transaction(id=tid, account_id=account_id, booking_date=DAY, value_date=DAY, amount=amount,
                           currency="EUR", counterparty_name="Party", counterparty_iban=counterparty))
    await db.commit()


async def _figure(client: AsyncClient) -> dict:
    response = await client.get("/api/v1/dashboard/summary", params=PERIOD)
    assert response.status_code == 200, response.text
    return response.json()


async def _rows(client: AsyncClient, direction: str, **flags: bool) -> list[dict]:
    response = await client.get("/api/v1/transactions", params={**PERIOD, "direction": direction, **flags})
    assert response.status_code == 200, response.text
    return response.json()["items"]


@pytest.mark.parametrize(("direction", "field", "ids"), [
    ("credit", "total_income_month", {"t_kpi_salary"}),
    ("debit", "total_expenses_month", {"t_kpi_shop"}),
])
async def test_the_drilldown_lists_what_the_figure_counts(
    client: AsyncClient, db_session: AsyncSession, direction: str, field: str, ids: set[str]
) -> None:
    await _seed(db_session)
    figure = (await _figure(client))[field]
    rows = await _rows(client, direction, **DRILLDOWN)
    assert {row["id"] for row in rows} == ids
    assert sum(abs(row["amount"]) for row in rows) == pytest.approx(figure)


async def test_without_the_scope_the_list_holds_more_than_the_figure(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """What the drill-down showed before: the two conditions it did send leave four rows in."""
    await _seed(db_session)
    rows = await _rows(client, "credit", exclude_internal=True, exclude_excluded_categories=True)
    assert {row["id"] for row in rows} == {"t_kpi_salary", "t_kpi_manual", "t_kpi_closed", "t_kpi_from_own"}
