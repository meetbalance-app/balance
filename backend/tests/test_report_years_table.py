"""#1668 — the Insights table "Where your money goes" as a block of the report builder.

Her answer to #1662, section 8: "eens met jullie §3d, dit is bouwwerk". The block is the page's own
table: the planner answers it with `insights_years.build_years` for the block's lens, ending in the
report's last year, so the block and the page cannot disagree. Three claims:

- the validator holds the pair together: the years table reads `insights_years`, and nothing else
  reads it; the lens is one of the page's three;
- the planner's answer IS the page's, for the report's year;
- a report on an earlier year gets the eight years that end in it, where the page steps by seven.
"""
from __future__ import annotations

import itertools
from datetime import date
from typing import Any

import pytest
import time_machine
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.services import insights_years
from app.services.report_planner import build_report_render_payload
from app.services.report_templates import ReportTemplateValidationError, validate_template_config

NOW = "2026-09-15 12:00:00"
_ids = itertools.count()


def _block(lens: str | None = "year", *, widget_type: str = "years_table", key: str = "insights_years") -> dict[str, Any]:
    filters = {} if lens is None else {"lens": lens}
    return {
        "widgets": [
            {
                "id": "w_years",
                "type": widget_type,
                "datasource": {"key": key, "dimensions": [], "metrics": [], "filters": filters},
            }
        ],
        "layout": [{"widgetId": "w_years", "x": 0, "y": 0, "w": 12, "h": 8}],
    }


async def _ledger(db: AsyncSession, first_year: int) -> None:
    db.add(Account(id="acc_ytab", iban="NL00YTAB0000000001", name="Current", balance=0.0,
                   currency="EUR", is_active=True, is_manual=False))
    await db.flush()
    db.add_all([
        Transaction(id=f"txn_ytab_{next(_ids)}", account_id="acc_ytab", booking_date=date(y, m, 1),
                    amount=-100.0 - y % 7, currency="EUR", category_id="cat_groceries")
        for y in range(first_year, 2027) for m in range(1, 13) if (y, m) <= (2026, 9)
    ])
    await db.commit()


def test_the_years_table_reads_its_own_source_in_one_of_three_lenses() -> None:
    for lens in ("year", "income", "month", None):
        validate_template_config(_block(lens))
    with pytest.raises(ReportTemplateValidationError, match="lens"):
        validate_template_config(_block("quarter"))
    with pytest.raises(ReportTemplateValidationError, match="insights_years"):
        validate_template_config(_block(key="cashflow_by_category"))
    with pytest.raises(ReportTemplateValidationError, match="insights_years"):
        validate_template_config(_block(widget_type="table"))


@time_machine.travel(NOW, tick=False)
async def test_the_block_is_the_page_for_the_reports_year(db_session: AsyncSession) -> None:
    await _ledger(db_session, 2019)
    payload = await build_report_render_payload(
        db=db_session, config_json=validate_template_config(_block("income")),
        from_date=date(2026, 1, 1), to_date=date(2026, 9, 15), runtime_filters={},
    )
    (widget,) = payload["resolved_widgets"]
    assert (widget["widget_type"], widget["datasource_key"], widget["empty_reason"]) == (
        "years_table", "insights_years", None,
    )
    page = await insights_years.build_years(db_session, "income", 2026)
    assert widget["years"] == page


@time_machine.travel(NOW, tick=False)
async def test_a_report_on_an_earlier_year_gets_the_eight_years_ending_in_it(
    db_session: AsyncSession,
) -> None:
    await _ledger(db_session, 2012)
    # Through the planner, as a report on 2024 asks it: the year is the report's, not the page's
    # latest, which would be 2019 to 2026 (#1745).
    payload = await build_report_render_payload(
        db=db_session, config_json=validate_template_config(_block("year")),
        from_date=date(2024, 1, 1), to_date=date(2024, 12, 31), runtime_filters={},
    )
    (widget,) = payload["resolved_widgets"]
    view = widget["years"]
    assert view["columns"] == list(range(2017, 2025))
    assert view["nav"] == {"prev": None, "next": None}
    # The page's own windows are unchanged: the latest, and seven back.
    assert (await insights_years.build_years(db_session, "year", None))["columns"] == list(range(2019, 2027))
    assert (await insights_years.build_years(db_session, "year", 2019))["columns"] == list(range(2012, 2020))


@time_machine.travel(NOW, tick=False)
async def test_an_empty_ledger_is_an_empty_block(db_session: AsyncSession) -> None:
    payload = await build_report_render_payload(
        db=db_session, config_json=validate_template_config(_block()),
        from_date=date(2026, 1, 1), to_date=date(2026, 9, 15), runtime_filters={},
    )
    (widget,) = payload["resolved_widgets"]
    assert widget["empty_reason"] == "no_rows"
    assert widget["years"]["rows"] == []


@time_machine.travel(NOW, tick=False)
async def test_the_block_holds_to_the_report_filter(db_session: AsyncSession) -> None:
    """#1744: the report's head says "without Savings", so the years table leaves Savings out too.
    It called `build_years` without the filter and counted Groceries 2025 as 400 where the category
    table beside it, and the head, said 100."""
    db_session.add_all([
        Account(id="acc_ytab_a", iban="NL00YTAB0000000002", name="Current", balance=0.0,
                currency="EUR", is_active=True, is_manual=False),
        Account(id="acc_ytab_b", iban="NL00YTAB0000000003", name="Joint", balance=0.0,
                currency="EUR", is_active=True, is_manual=False),
    ])
    await db_session.flush()
    db_session.add_all([
        Transaction(id="txn_ytab_fa", account_id="acc_ytab_a", booking_date=date(2025, 3, 15),
                    amount=-100.0, currency="EUR", category_id="cat_groceries"),
        Transaction(id="txn_ytab_fb", account_id="acc_ytab_b", booking_date=date(2025, 3, 15),
                    amount=-300.0, currency="EUR", category_id="cat_groceries"),
    ])
    await db_session.commit()
    config = _block("year")
    config["widgets"].append({
        "id": "w_cats", "type": "table",
        "datasource": {"key": "cashflow_by_category", "dimensions": ["category_id"],
                       "metrics": ["expense"], "filters": {}},
    })
    config["layout"].append({"widgetId": "w_cats", "x": 0, "y": 8, "w": 12, "h": 6})
    config["filters"] = {"exclude_account_ids": ["acc_ytab_b"]}
    payload = await build_report_render_payload(
        db=db_session, config_json=validate_template_config(config),
        from_date=date(2025, 1, 1), to_date=date(2025, 12, 31), runtime_filters={},
    )
    years, cats = payload["resolved_widgets"]
    groceries = next(row for row in years["years"]["rows"] if row["id"] == "cat_groceries")
    in_2025 = groceries["cells"][years["years"]["columns"].index(2025)]["shown"]
    table = next(row["expense"] for row in cats["dataset"] if row["category_id"] == "cat_groceries")
    assert (in_2025, table) == (pytest.approx(100.0), pytest.approx(100.0))
