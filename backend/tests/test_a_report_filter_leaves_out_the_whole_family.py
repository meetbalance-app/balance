"""A category the report filter leaves out takes its subcategories with it.

The filter panel offers the TOP-LEVEL categories only (`report-filter-flyout.tsx`, `categoryItems`:
no archived category and no `parent_id`) and stores the id the reader unticked; the panel's foot then
says every figure in the report leaves them out and the page head prints "without Holiday". The scope
excluded by the booking's OWN category id, and the standard tree files bookings on its leaves, so the
exclusion reached only a booking filed on the parent itself: 500.00 on Hotels, a subcategory of
Holiday, stayed in every figure of a report "without Holiday". Found by the functional audit of
13 November 2026.

The ledger, October 2026: 500.00 on Hotels (Holiday > Hotels), 100.00 on Food, and a 120.00 shop row
filed under Food and split 100.00 Food + 20.00 Hotels.
"""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction
from app.services.report_scope import ReportFilter, build_scope, report_filter_label

pytestmark = pytest.mark.asyncio

HOLIDAY, HOTELS, BEACH, FOOD = "cat_fam_holiday", "cat_fam_hotels", "cat_fam_beach", "cat_fam_food"


async def _ledger(db: AsyncSession, *, split: bool = False) -> None:
    db.add_all([
        Account(id="acc_fam", iban="NL00FAML0000000001", name="Current", balance=0.0, currency="EUR",
                is_active=True, is_manual=False),
        Category(id=HOLIDAY, name="Holiday Fam"),
        Category(id=FOOD, name="Food Fam"),
    ])
    await db.flush()
    db.add(Category(id=HOTELS, name="Hotels Fam", parent_id=HOLIDAY))
    await db.flush()
    db.add(Category(id=BEACH, name="Beach hotels Fam", parent_id=HOTELS))
    await db.flush()
    db.add_all([
        Transaction(id="t_fam_hotel", account_id="acc_fam", booking_date=date(2026, 10, 8), amount=-500.0,
                    currency="EUR", category_id=HOTELS, counterparty_name="Hotel"),
        Transaction(id="t_fam_food", account_id="acc_fam", booking_date=date(2026, 10, 9), amount=-100.0,
                    currency="EUR", category_id=FOOD, counterparty_name="Shop"),
    ])
    if split:
        db.add(Transaction(
            id="t_fam_split", account_id="acc_fam", booking_date=date(2026, 10, 10), amount=-120.0,
            currency="EUR", category_id=FOOD, counterparty_name="Shop",
            splits=[{"category_id": FOOD, "amount": -100.0}, {"category_id": HOTELS, "amount": -20.0}],
        ))
    await db.commit()


async def _october(client: AsyncClient, monkeypatch: pytest.MonkeyPatch, dimensions: list[str]) -> list[Any]:
    async def _not_set_up(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _not_set_up)
    config = {
        "layout": [{"widgetId": "w1", "x": 0, "y": 0, "w": 6, "h": 4}],
        # What the panel stores when the reader unticks "Holiday", the only Holiday entry it lists.
        "filters": {"exclude_category_ids": [HOLIDAY]},
        "widgets": [{"id": "w1", "type": "table", "datasource": {
            "key": "income_vs_expense_trend", "dimensions": dimensions, "metrics": ["expense"], "filters": {},
        }}],
    }
    resp = await client.post("/api/v1/reports/preview", json={
        "from_date": "2026-10-01", "to_date": "2026-10-31", "locale": "en",
        "runtime_filters": {}, "config_json": config,
    })
    assert resp.status_code == 200, resp.text
    return list(resp.json()["resolved_widgets"][0]["dataset"])


@time_machine.travel("2026-11-13 12:00:00", tick=False)
async def test_a_report_without_a_parent_leaves_out_its_subcategories(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _ledger(db_session)

    assert await report_filter_label(db_session, ReportFilter(exclude_category_ids=(HOLIDAY,))) == (
        "without Holiday Fam"
    )
    october = await _october(client, monkeypatch, ["month"])
    assert [float(row["expense"]) for row in october] == [pytest.approx(100.0)]


@time_machine.travel("2026-11-13 12:00:00", tick=False)
async def test_a_split_part_under_a_subcategory_is_left_out_too(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _ledger(db_session, split=True)

    by_category = {row["category_id"]: float(row["expense"]) for row in await _october(client, monkeypatch, ["category"])}
    assert by_category == {FOOD: pytest.approx(200.0)}


async def test_the_scope_names_the_whole_family_at_any_depth(db_session: AsyncSession) -> None:
    await _ledger(db_session)

    scoped = await build_scope(db_session, "spend", report_filter=ReportFilter(exclude_category_ids=(HOLIDAY,)))

    assert scoped.scope.excluded_category_ids == (HOLIDAY, BEACH, HOTELS)


@time_machine.travel("2026-11-13 12:00:00", tick=False)
async def test_the_years_table_leaves_out_the_family_as_the_category_table_beside_it(
    db_session: AsyncSession,
) -> None:
    """The years table reads the ledger on its own (`insights_years._ledger`), not through the scope:
    one report must still give one answer (#1744), so it asks the same walk."""
    from app.services.report_planner import build_report_render_payload
    from app.services.report_templates import validate_template_config

    await _ledger(db_session)
    config: dict[str, Any] = {
        "widgets": [
            {"id": "w_years", "type": "years_table",
             "datasource": {"key": "insights_years", "dimensions": [], "metrics": [], "filters": {"lens": "year"}}},
            {"id": "w_cats", "type": "table",
             "datasource": {"key": "cashflow_by_category", "dimensions": ["category_id"], "metrics": ["expense"],
                            "filters": {}}},
        ],
        "layout": [
            {"widgetId": "w_years", "x": 0, "y": 0, "w": 12, "h": 8},
            {"widgetId": "w_cats", "x": 0, "y": 8, "w": 12, "h": 6},
        ],
        "filters": {"exclude_category_ids": [HOLIDAY]},
    }
    payload = await build_report_render_payload(
        db=db_session, config_json=validate_template_config(config),
        from_date=date(2026, 10, 1), to_date=date(2026, 10, 31), runtime_filters={},
    )
    years, cats = payload["resolved_widgets"]

    in_years = {row["id"] for row in years["years"]["rows"]}
    in_table = {row["category_id"] for row in cats["dataset"]}
    assert not in_years & {HOLIDAY, HOTELS, BEACH}, f"the years table still counts the family: {sorted(in_years)}"
    assert in_table == {FOOD}
