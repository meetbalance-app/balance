"""Audit 13 (RPT): a top-merchants bar opens the bookings it counted.

The top-merchants block groups each booking under its CLEANED name (`_dataset_top_merchants`:
`"merchant": _clean_merchant_label(row.merchant_raw)`, which drops a card terminal's `BEA | ... |
PAS001`, a `kenmerk:` tail, a Rabo channel), so two card payments at one petrol station are one
bar. The drilldown matches the clicked `merchant` against the RAW stored name
(`reports.drilldown_template_data`: `coalesce(nullif(trim(counterparty_name), ''), 'Unknown') ==
merchant`). The stored name is the bank's own text: the dashboard and Insights clean it only when
they print it.
"""

from __future__ import annotations

import sqlite3
from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from tests.test_report_templates import _seed_account, _txn

pytestmark = pytest.mark.asyncio


async def test_a_merchant_bar_opens_the_bookings_it_counted(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)

    account = await _seed_account(db_session)
    db_session.add_all([
        # Two card payments at one station, as the bank names them (merchant_lookup's own example).
        _txn(txn_id="txn_shell_1", account_id=account.id, booking_date=date(2026, 10, 3), amount=-61.20,
             category_id="cat_groceries", counterparty_name="BEA, Apple Pay | Shell Nederland | PAS001"),
        _txn(txn_id="txn_shell_2", account_id=account.id, booking_date=date(2026, 10, 17), amount=-58.80,
             category_id="cat_groceries", counterparty_name="BEA | Shell Nederland | PAS002"),
    ])
    await db_session.commit()

    config = {
        "layout": [{"widgetId": "w1", "x": 0, "y": 0, "w": 6, "h": 4}],
        "widgets": [{"id": "w1", "type": "bar", "datasource": {
            "key": "top_merchants", "dimensions": ["merchant"], "metrics": ["amount", "transaction_count"],
            "filters": {},
        }}],
    }
    preview = await client.post("/api/v1/reports/preview", json={
        "from_date": "2026-10-01", "to_date": "2026-10-31", "locale": "en",
        "runtime_filters": {}, "config_json": config,
    })
    assert preview.status_code == 200, preview.text
    widget = preview.json()["resolved_widgets"][0]
    assert widget["drilldown_supported"] is True
    bar = widget["dataset"][0]
    assert bar["merchant"] == "Shell Nederland" and bar["transaction_count"] == 2, widget["dataset"]

    resp = await client.post("/api/v1/reports/drilldown", json={
        "datasource_key": "top_merchants",
        "widget_id": "w1",
        "dimensions": ["merchant"],
        "from_date": "2026-10-01",
        "to_date": "2026-10-31",
        "runtime_filters": {},
        "datasource_filters": {},
        "selected_row": bar,
        "limit": 200,
    })
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["total_rows"] == 2, (
        "the reader clicks the bar 'Shell Nederland' (2 payments, 120.00) and the panel lists "
        f"{body['total_rows']} rows: the bar is the cleaned name, the drilldown compares it with "
        "the bank's raw text 'BEA | Shell Nederland | PAS002'"
    )



async def test_a_bar_past_the_bound_parameter_limit_still_opens(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A bar of more bookings than SQLite binds in one statement is answered, counted in full and
    cut at the panel's limit: the match is made in Python, not as an id list in SQL. The limit
    (32,766 by default) is lowered to 100 on this connection, so 150 bookings stand past it."""

    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)

    account = await _seed_account(db_session)
    count = 150
    db_session.add_all([
        _txn(txn_id=f"txn_big_{n:03d}", account_id=account.id, booking_date=date(2026, 10, 1 + n % 28),
             amount=-1.0, category_id="cat_groceries", counterparty_name=f"BEA | Big Shop | PAS{n:03d}")
        for n in range(count)
    ])
    await db_session.commit()

    raw = await (await db_session.connection()).get_raw_connection()
    sqlite = raw.driver_connection._conn  # aiosqlite's sqlite3 connection
    before = sqlite.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 100)
    try:
        resp = await client.post("/api/v1/reports/drilldown", json={
            "datasource_key": "top_merchants",
            "widget_id": "w1",
            "dimensions": ["merchant"],
            "from_date": "2026-10-01",
            "to_date": "2026-10-31",
            "runtime_filters": {},
            "datasource_filters": {},
            "selected_row": {"merchant": "Big Shop"},
            "limit": 40,
        })
    finally:
        sqlite.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, before)
    assert resp.status_code == 200, resp.text[:300]
    body = resp.json()
    assert body["total_rows"] == count
    assert len(body["rows"]) == 40
