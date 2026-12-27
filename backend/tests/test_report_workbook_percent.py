"""A percentage in the builder's workbook reads as the page prints it (#2009).

The planner sends `delta_pct` and `utilization_pct` in points: 50 is 50 %. The workbook gave them
Excel's `0.0%`, which multiplies by a hundred again, so a change from 100 to 150 printed as
5000.0 %. The old test fed the column a fraction (1.0417) the planner never sends, and passed. These
tests build the sheet from a real report payload, through the export route, and read each cell's
value together with its number format: what a reader sees is the pair, never one of the two.
"""

from __future__ import annotations

import io
from datetime import date
from typing import Any

import pytest
import time_machine
from httpx import AsyncClient
from openpyxl import load_workbook
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction


def _as_excel_prints(cell: Any) -> str:
    """The text Excel prints for a percentage cell. `0.0%` multiplies the value by a hundred;
    `0.0"%"` writes the value as it is with a literal percent sign. Any other format is no
    percentage, and says so."""
    if cell.number_format == "0.0%":
        return f"{cell.value * 100:.1f}%"
    if cell.number_format == '0.0"%"':
        return f"{cell.value:.1f}%"
    raise AssertionError(f"{cell.coordinate} is not formatted as a percentage: {cell.number_format!r}")


async def _seed(db_session: AsyncSession, bookings: list[tuple[str, date, float]]) -> None:
    db_session.add(
        Account(id="acc_pct", iban="NL91TEST0000002009", name="Percent account", balance=0.0,
                currency="EUR", is_active=True)
    )
    db_session.add_all(
        Transaction(id=txn_id, account_id="acc_pct", booking_date=booked, amount=amount,
                    currency="EUR", category_id="cat_groceries", counterparty_name="Albert Heijn")
        for txn_id, booked, amount in bookings
    )
    await db_session.commit()


async def _sheet(client: AsyncClient, datasource: dict[str, Any]) -> Any:
    resp = await client.post(
        "/api/v1/reports/export.xlsx",
        json={
            "from_date": date(2026, 1, 1).isoformat(),
            "to_date": date(2026, 1, 31).isoformat(),
            "locale": "en",
            "runtime_filters": {"exclude_internal": True},
            "file_name": "percent",
            "report_title": "Percent",
            "config_json": {
                "layout": [{"widgetId": "w1", "x": 0, "y": 0, "w": 6, "h": 6}],
                "widgets": [
                    {"id": "w1", "type": "table", "datasource": datasource, "style": {"title": "Block"}}
                ],
            },
        },
    )
    assert resp.status_code == 200, resp.text
    return load_workbook(io.BytesIO(resp.content))["Block"]


def _cell(sheet: Any, row_label: str, column_head: str) -> Any:
    """The cell under `column_head` (row 3 holds the heads) on the row whose first cell is `row_label`."""
    heads = {sheet.cell(row=3, column=c).value: c for c in range(1, sheet.max_column + 1)}
    rows = {sheet.cell(row=r, column=1).value: r for r in range(4, sheet.max_row + 1)}
    return sheet.cell(row=rows[row_label], column=heads[column_head])


@pytest.mark.asyncio
async def test_a_change_from_100_to_150_prints_as_fifty_percent(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The acceptance of #2009: groceries cost 100 in December and 150 in January."""
    # The December booking sits on the previous window's first day: a window that begins before
    # the data is not compared at all.
    await _seed(db_session, [("pct_prev", date(2025, 12, 1), -100.0), ("pct_now", date(2026, 1, 11), -150.0)])
    sheet = await _sheet(
        client,
        {
            "key": "profit_loss",
            "dimensions": ["line"],
            "metrics": ["amount", "previous", "delta_pct"],
            "filters": {"exclude_internal": True, "compare_to": "previous_period"},
        },
    )
    groceries = _cell(sheet, "Boodschappen", "Delta Pct")
    assert _as_excel_prints(groceries) == "50.0%", (groceries.value, groceries.number_format)
    net = _cell(sheet, "Net result", "Delta Pct")
    assert _as_excel_prints(net) == "-50.0%", (net.value, net.number_format)


# January is the month we are in, so its budget of 400 stands without a row: a recorded past month
# without its envelope row assigns 0 (#2260).
@time_machine.travel("2026-01-31 12:00:00", tick=False)
@pytest.mark.asyncio
async def test_a_budget_spent_halfway_prints_as_fifty_percent(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The planner's other percentage: groceries hold a monthly budget of 400 (the suite's
    categories) and 200 went out in January."""
    await _seed(db_session, [("pct_half", date(2026, 1, 11), -200.0)])
    sheet = await _sheet(
        client,
        {
            "key": "budget_vs_actual_envelope",
            "dimensions": ["category"],
            "metrics": ["budget", "actual", "utilization_pct"],
            "filters": {},
        },
    )
    used = _cell(sheet, "Boodschappen", "Utilization Pct")
    assert _as_excel_prints(used) == "50.0%", (used.value, used.number_format)
