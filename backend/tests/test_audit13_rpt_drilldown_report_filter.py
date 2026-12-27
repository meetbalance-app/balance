"""Audit 13 (RPT): in a filtered report, a bar's drilldown lists bookings the filter left out.

The report filter (§23, `config_json.filters`: `exclude_account_ids`, `exclude_category_ids`) is
read off the CONFIG by the planner for every block, so each figure leaves the excluded account out.
The drilldown request carries no config and no filter (`ReportDrilldownRequest`; the preview pane
sends `runtime_filters: {}` and the block's own `datasource_filters`), and the endpoint builds its
scope with `scope_for_datasource(...)` and the default `report_filter=NO_FILTER`. So "the rows
behind this bar" include the excluded account's.

The ledger, October 2026: groceries of 100.00 from the private account and 70.00 from the business
account; the report leaves the business account out ("without Business").
"""

from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from tests.test_report_templates import _seed_account, _txn

pytestmark = pytest.mark.asyncio


async def test_a_filtered_reports_bar_opens_only_the_rows_it_counted(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)
    private = await _seed_account(db_session, account_id="acc_rf_private", account_name="Private",
                                  account_iban="NL91TEST0000000101")
    business = await _seed_account(db_session, account_id="acc_rf_business", account_name="Business",
                                   account_iban="NL91TEST0000000102")
    db_session.add_all([
        _txn(txn_id="txn_rf_private", account_id=private.id, booking_date=date(2026, 10, 6), amount=-100.0,
             category_id="cat_groceries", counterparty_name="Shop"),
        _txn(txn_id="txn_rf_business", account_id=business.id, booking_date=date(2026, 10, 7), amount=-70.0,
             category_id="cat_groceries", counterparty_name="Shop"),
    ])
    await db_session.commit()

    widget = {"id": "w1", "type": "bar", "datasource": {
        "key": "top_categories_by_spend", "dimensions": ["category"], "metrics": ["expense"], "filters": {}}}
    config = {
        "layout": [{"widgetId": "w1", "x": 0, "y": 0, "w": 6, "h": 4}],
        "filters": {"exclude_account_ids": [business.id]},
        "widgets": [widget],
    }
    preview = await client.post("/api/v1/reports/preview", json={
        "from_date": "2026-10-01", "to_date": "2026-10-31", "locale": "en",
        "runtime_filters": {}, "config_json": config,
    })
    assert preview.status_code == 200, preview.text
    resolved = preview.json()["resolved_widgets"][0]
    bar = resolved["dataset"][0]
    assert bar["category_id"] == "cat_groceries" and float(bar["expense"]) == pytest.approx(100.0), resolved

    # The request `handleDrilldown` sends for that bar (render-preview-pane.tsx).
    resp = await client.post("/api/v1/reports/drilldown", json={
        "datasource_key": "top_categories_by_spend",
        "widget_id": "w1",
        "dimensions": ["category"],
        "from_date": "2026-10-01",
        "to_date": "2026-10-31",
        "runtime_filters": {},
        "datasource_filters": {},
        "selected_row": bar,
        # The report's filter, as the preview pane sends it from the config it drew (#2825, RPT-8).
        "report_filter": config["filters"],
        "limit": 200,
    })
    assert resp.status_code == 200, resp.text
    listed = sorted(row["id"] for row in resp.json()["rows"])
    assert listed == ["txn_rf_private"], (
        "the report says 'without Business' and its Groceries bar is 100.00; clicking it lists "
        f"{listed}: the business account's 70.00 too, because the drilldown never hears of the "
        "report's filter"
    )
