"""Audit 13 (RPT): a report on a past period prints two different net worths on one page.

The wealth preset (`template-presets.ts`, "Net worth") puts a "Net worth now" KPI and a trajectory,
both `net_worth_history`, which end on the report's last day, beside an "Assets and liabilities"
table, `balance_statement`, which `_net_worth_breakdown_in_base` reads AS OF TODAY whatever the
period ("the date range is not used"). The block stamps no date of its own, so on a report for
December 2025 (a scheduled `previous_year` send, or a year-end report run later) the table's
"Net worth" line is today's figure under a period head that says December 2025. The formula
block's `assets` / `liabilities` / `net_worth` read the same today's breakdown.

The ledger: one current account, 4,000.00 in on 1 June 2025, 1,000.00 more on 1 March 2026, a
balance of 5,000.00 today (13 November 2026). On 31 December 2025 the household held 4,000.00.
"""

from __future__ import annotations

from datetime import date

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction

pytestmark = pytest.mark.asyncio


@time_machine.travel("2026-11-13 12:00:00", tick=False)
async def test_a_past_periods_statement_of_net_worth_is_the_periods(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)
    db_session.add(Account(id="acc_bs", iban="NL00BSTM0000000001", name="Current", balance=5000.0,
                           currency="EUR", is_active=True, is_manual=False))
    await db_session.flush()
    db_session.add_all([
        Transaction(id="t_bs_1", account_id="acc_bs", booking_date=date(2025, 6, 1), amount=4000.0,
                    currency="EUR", category_id="cat_salary", counterparty_name="Employer"),
        Transaction(id="t_bs_2", account_id="acc_bs", booking_date=date(2026, 3, 1), amount=1000.0,
                    currency="EUR", category_id="cat_salary", counterparty_name="Employer"),
    ])
    await db_session.commit()

    config = {
        "layout": [
            {"widgetId": "trajectory", "x": 0, "y": 0, "w": 12, "h": 5},
            {"widgetId": "statement", "x": 0, "y": 5, "w": 6, "h": 4},
        ],
        "widgets": [
            {"id": "trajectory", "type": "line", "datasource": {
                "key": "net_worth_history", "dimensions": ["month"], "metrics": ["net_worth"], "filters": {}}},
            {"id": "statement", "type": "table", "datasource": {
                "key": "balance_statement", "dimensions": ["line"], "metrics": ["amount"], "filters": {}}},
        ],
    }
    resp = await client.post("/api/v1/reports/preview", json={
        "from_date": "2025-12-01", "to_date": "2025-12-31", "locale": "en",
        "runtime_filters": {}, "config_json": config,
    })
    assert resp.status_code == 200, resp.text
    widgets = {w["widget_id"]: w for w in resp.json()["resolved_widgets"]}
    series = widgets["trajectory"]["dataset"]
    # What the preset's "Net worth now" KPI prints: the series' last row, December 2025.
    assert series[-1]["month"] == "2025-12" and float(series[-1]["net_worth"]) == pytest.approx(4000.0), series
    statement = {row["label"]: row for row in widgets["statement"]["dataset"]}
    shown = float(statement["Net worth"]["amount"])
    assert shown == pytest.approx(4000.0), (
        f"the report for December 2025 prints net worth 4000.00 on its trajectory and KPI, and "
        f"{shown:.2f} on its 'Assets and liabilities' table: the statement is today's "
        "(13 November 2026) balance, with nothing on the block saying so"
    )
