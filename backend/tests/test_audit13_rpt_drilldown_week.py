"""Audit 13 (RPT): a bar of a block grouped by week opens the rows of that week.

The builder offers `week` as the grouping of drillable datasources (widget-properties-panel.tsx);
on `cashflow_by_category` and `income_vs_expense_trend` the planner keys each bar on the Monday of
its ISO week (`_week_of`), and the preview stamps every block of those datasources
`drilldown_supported`. The preview pane sends the clicked row as it is
(`selected_row: selectedRow`), so a week bar arrives as `{"week": "2026-10-12", ...}`.
"""

from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from tests.test_report_templates import _seed_account, _txn

pytestmark = pytest.mark.asyncio

_WEEK_CONFIG = {
    "layout": [{"widgetId": "w1", "x": 0, "y": 0, "w": 6, "h": 4}],
    "widgets": [
        {
            "id": "w1",
            "type": "bar",
            "datasource": {
                "key": "income_vs_expense_trend",
                "dimensions": ["week"],
                "metrics": ["expense", "transaction_count"],
                "filters": {"exclude_internal": True},
            },
        }
    ],
}


async def test_a_week_bar_opens_the_rows_of_that_week_only(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)

    account = await _seed_account(db_session)
    db_session.add_all(
        [
            # The week of Monday 5 October: two bookings.
            _txn(txn_id="txn_wk_a", account_id=account.id, booking_date=date(2026, 10, 5),
                 amount=-10.0, category_id="cat_groceries", counterparty_name="Shop A"),
            _txn(txn_id="txn_wk_b", account_id=account.id, booking_date=date(2026, 10, 7),
                 amount=-20.0, category_id="cat_groceries", counterparty_name="Shop B"),
            # The week of Monday 12 October: one booking, the bar the reader clicks.
            _txn(txn_id="txn_wk_c", account_id=account.id, booking_date=date(2026, 10, 14),
                 amount=-30.0, category_id="cat_groceries", counterparty_name="Shop C"),
            # The week of Monday 19 October: one booking.
            _txn(txn_id="txn_wk_d", account_id=account.id, booking_date=date(2026, 10, 21),
                 amount=-40.0, category_id="cat_groceries", counterparty_name="Shop D"),
        ]
    )
    await db_session.commit()

    preview = await client.post(
        "/api/v1/reports/preview",
        json={
            "from_date": "2026-10-01",
            "to_date": "2026-10-31",
            "locale": "en",
            "runtime_filters": {},
            "config_json": _WEEK_CONFIG,
        },
    )
    assert preview.status_code == 200, preview.text
    widget = preview.json()["resolved_widgets"][0]
    assert widget["drilldown_supported"] is True
    bars = {row["week"]: row for row in widget["dataset"]}
    assert set(bars) == {"2026-10-05", "2026-10-12", "2026-10-19"}, bars
    clicked = bars["2026-10-12"]
    assert clicked["transaction_count"] == 1

    # The row the chart hands `handleDrilldown`, sent as the preview pane sends it.
    resp = await client.post(
        "/api/v1/reports/drilldown",
        json={
            "datasource_key": "income_vs_expense_trend",
            "widget_id": "w1",
            "dimensions": ["week"],
            "from_date": "2026-10-01",
            "to_date": "2026-10-31",
            "runtime_filters": {},
            "datasource_filters": {"exclude_internal": True},
            "selected_row": clicked,
            "limit": 200,
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    listed = sorted(row["id"] for row in body["rows"])
    assert body["total_rows"] == 1 and listed == ["txn_wk_c"], (
        "the reader clicks the bar of the week of 12 October (1 booking, 30.00) and the panel lists "
        f"{body['total_rows']} rows {listed}: every booking of the report's month, because the "
        "drilldown narrows on `month` and `date` but ignores the `week` key of the clicked row"
    )
