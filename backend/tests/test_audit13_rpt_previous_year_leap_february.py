"""Audit 13 (RPT): February compared with the February a year earlier loses that February's 29th.

Both year-on-year comparisons shift each END of the period back a year on its own:
`report_planner._shift_year` (the report's `previous_year`) and `_shift_year_back` in
`GET /dashboard/summary?compare=yoy`. The whole month of February 2025 (1-28) becomes 1-28 February
2024, and 29 February 2024 is in neither period. `previous_period` already knows the rule a whole
month needs (`whole` in `_comparison_window`: it ends on the earlier month's last day); the year
shift does not.

The ledger: the salary is paid on the last day of the month (29 February 2024, a Thursday, and 28
February 2025), with January 2024 booked so the comparison window lies inside the data.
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

NOW = "2025-03-10 12:00:00"


async def _ledger(db: AsyncSession) -> None:
    db.add(Account(id="acc_leap", iban="NL00LEAP0000000001", name="Current", balance=0.0,
                   currency="EUR", is_active=True, is_manual=False))
    await db.flush()
    db.add_all([
        Transaction(id="t_leap_jan", account_id="acc_leap", booking_date=date(2024, 1, 31),
                    amount=3000.0, currency="EUR", category_id="cat_salary", counterparty_name="Employer"),
        Transaction(id="t_leap_feb24", account_id="acc_leap", booking_date=date(2024, 2, 29),
                    amount=3000.0, currency="EUR", category_id="cat_salary", counterparty_name="Employer"),
        Transaction(id="t_leap_feb25", account_id="acc_leap", booking_date=date(2025, 2, 28),
                    amount=3000.0, currency="EUR", category_id="cat_salary", counterparty_name="Employer"),
    ])
    await db.commit()


@time_machine.travel(NOW, tick=False)
async def test_the_dashboards_year_on_year_february_holds_the_leap_day(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _ledger(db_session)
    summary = (await client.get(
        "/api/v1/dashboard/summary",
        params={"from_date": "2025-02-01", "to_date": "2025-02-28", "compare": "yoy"},
    )).json()
    assert float(summary["total_income_month"]) == pytest.approx(3000.0)
    assert summary["yoy_income"] is not None and float(summary["yoy_income"]) == pytest.approx(3000.0), (
        "the dashboard compares February 2025 (salary 3,000.00) with February 2024 and says last "
        f"February's income was {summary['yoy_income']}: the comparison ran 1-28 February 2024 and "
        "left out the salary booked on 29 February 2024"
    )


@time_machine.travel(NOW, tick=False)
async def test_the_reports_previous_year_february_holds_the_leap_day(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)
    await _ledger(db_session)
    config = {
        "layout": [{"widgetId": "w1", "x": 0, "y": 0, "w": 6, "h": 4}],
        "widgets": [{"id": "w1", "type": "table", "datasource": {
            "key": "profit_loss", "dimensions": [], "metrics": [],
            "filters": {"compare_to": "previous_year"},
        }}],
    }
    resp = await client.post("/api/v1/reports/preview", json={
        "from_date": "2025-02-01", "to_date": "2025-02-28", "locale": "en",
        "runtime_filters": {}, "config_json": config,
    })
    assert resp.status_code == 200, resp.text
    rows = resp.json()["resolved_widgets"][0]["dataset"]
    income = next(row for row in rows if row["label"] == "Total income")
    assert float(income["amount"]) == pytest.approx(3000.0), rows
    assert income["previous"] is not None and float(income["previous"]) == pytest.approx(3000.0), (
        "the report's income statement for February 2025 against the previous year prints "
        f"previous {income['previous']} and a change of {income['delta']}: the window was "
        "1-28 February 2024, so the salary of 29 February 2024 is in no period"
    )
