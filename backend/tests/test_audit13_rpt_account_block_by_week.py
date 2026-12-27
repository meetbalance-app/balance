"""Audit 13 (RPT): a "Cash flow by account" block grouped by week, as the panel offers, draws nothing.

The builder offers `week` on `cashflow_by_account` (`widget-properties-panel.tsx`,
`DATASOURCE_OPTIONS`: `dimensions: ["month", "week", "account"]`; its own test says "lets a chart
group by week on the sources the planner knows it for" and lists this source). The planner's
`_dataset_cashflow_by_account` knows `month`, `account` and `account_id` only, so
`_coerce_dimension_names` raises; the render loop catches it per block (#731) on the premise that
"the panel offers only supported names", so the block draws the refusal and the report carries the
warning `Unsupported dimensions for datasource 'cashflow_by_account': ['week']` instead of figures,
on screen, in the export, the PDF and every scheduled send of the saved template. The two other
sources the panel offers `week` on compute it (`_week_of`).
"""

from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from tests.test_report_templates import _seed_account, _txn

pytestmark = pytest.mark.asyncio


async def test_a_cash_flow_by_account_block_grouped_by_week_renders(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)
    account = await _seed_account(db_session)
    db_session.add_all([
        _txn(txn_id="txn_acc_wk_1", account_id=account.id, booking_date=date(2026, 10, 5), amount=-10.0,
             category_id="cat_groceries", counterparty_name="Shop A"),
        _txn(txn_id="txn_acc_wk_2", account_id=account.id, booking_date=date(2026, 10, 14), amount=-30.0,
             category_id="cat_groceries", counterparty_name="Shop C"),
    ])
    await db_session.commit()

    config = {
        "layout": [
            {"widgetId": "trend", "x": 0, "y": 0, "w": 6, "h": 4},
            {"widgetId": "accounts", "x": 6, "y": 0, "w": 6, "h": 4},
        ],
        "widgets": [
            {"id": "trend", "type": "bar", "datasource": {
                "key": "income_vs_expense_trend", "dimensions": ["month"], "metrics": ["expense"], "filters": {}}},
            # The reader ticks "week" beside "account", as the panel offers.
            {"id": "accounts", "type": "bar", "datasource": {
                "key": "cashflow_by_account", "dimensions": ["week", "account"], "metrics": ["expense"],
                "filters": {}}},
        ],
    }
    resp = await client.post("/api/v1/reports/preview", json={
        "from_date": "2026-10-01", "to_date": "2026-10-31", "locale": "en",
        "runtime_filters": {}, "config_json": config,
    })
    assert resp.status_code == 200, resp.text
    body = resp.json()
    block = next(w for w in body["resolved_widgets"] if w["widget_id"] == "accounts")
    assert block["dataset"] and not body["warnings"], (
        "the reader ticks 'week' on a 'Cash flow by account' block, an option the panel offers, and "
        f"the block draws nothing: dataset {block['dataset']}, warnings {body['warnings']}"
    )
    weeks = {row["week"]: float(row["expense"]) for row in block["dataset"]}
    assert weeks == {"2026-10-05": pytest.approx(10.0), "2026-10-12": pytest.approx(30.0)}, block["dataset"]

    # The week bar opens its own seven days, as on the other sources the panel offers `week` on.
    drill = await client.post("/api/v1/reports/drilldown", json={
        "datasource_key": "cashflow_by_account", "widget_id": "accounts",
        "dimensions": ["week", "account"], "from_date": "2026-10-01", "to_date": "2026-10-31",
        "runtime_filters": {}, "datasource_filters": {},
        "selected_row": {"week": "2026-10-12", "account": block["dataset"][0]["account"],
                         "account_id": account.id},
        "limit": 50,
    })
    assert drill.status_code == 200, drill.text
    assert [row["id"] for row in drill.json()["rows"]] == ["txn_acc_wk_2"], drill.json()
