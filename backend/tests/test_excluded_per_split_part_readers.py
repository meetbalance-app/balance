"""#1580 — the six readers `_cashflow_excluded_category_ids` reached but never PASSED to a
split-aware total: `dashboard.py`, `dashboard_trends.py`, `dashboard_reports.py`, `assistant.py`,
`copilot_digest.py` and `insights_page.py`.

Since #1342 (see `test_excluded_per_split_part.py`), the board and the alert drop a split's OWN
PART when that part is filed under a category the reader excluded from cashflow — `conditions`
alone only drops a whole ROW under `is_excluded_from_cashflow`. These six readers already fetched
`excluded_cat_ids` for their whole-row filter, but never handed it on to `category_totals_eur`/
`category_totals_eur_by_month`, so a split's other part still counted in full under its OWN
category everywhere except the board and the alert — a second inconsistency next to the one
#1578 closed. The owner's decision on #1580 (27 September 2026): pass it through everywhere.

One scenario, one call per reader: a transaction split two ways, one part filed under a counted
category (GROC), the other under a category the reader excluded from cashflow (OUT). Each reader
must report GROC's own part (90) and never fold OUT's part into it.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import MONEY_EPSILON
from app.core.money import Money
from app.core.timezone import today_local
from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction
from app.services import exact_figures

pytestmark = pytest.mark.asyncio

GROC = "cat_groc_1580"
OUT = "cat_out_1580"
GROC_PART = -90.0
OUT_PART = -60.0


async def _seed(db: AsyncSession, *, day: date) -> None:
    db.add(Account(
        id="acc_1580", iban="NL00SPLT0000015801", name="Current", balance=0.0, currency="EUR",
        is_active=True, is_manual=False, is_own_account=True,
    ))
    db.add(Category(id=GROC, name="Groceries 1580"))
    db.add(Category(id=OUT, name="Left out 1580", is_excluded_from_cashflow=True))
    await db.flush()
    db.add(Transaction(
        id="t_1580", account_id="acc_1580", booking_date=day, currency="EUR", category_id=GROC,
        amount=GROC_PART + OUT_PART,
        splits=[{"category_id": GROC, "amount": GROC_PART}, {"category_id": OUT, "amount": OUT_PART}],
    ))
    await db.commit()


async def test_dashboard_category_breakdown(db_session: AsyncSession) -> None:
    from app.api.v1.endpoints.dashboard import get_categories

    today = today_local()
    await _seed(db_session, day=today)
    breakdown = await get_categories(
        from_date=today.replace(day=1), to_date=today, db=db_session
    )
    groc = next((i for i in breakdown.items if i.category_id == GROC), None)
    assert groc is not None and float(groc.total.amount) == pytest.approx(90.0)
    assert not any(i.category_id == OUT for i in breakdown.items)


async def test_dashboard_reports_annual(db_session: AsyncSession) -> None:
    from app.api.v1.endpoints.dashboard_reports import _build_annual_report

    day = date(2024, 6, 15)
    await _seed(db_session, day=day)
    report = await _build_annual_report(db_session, 2024)
    groc = next((c for c in report.categories if c.category_id == GROC), None)
    assert groc is not None and groc.total is not None and groc.total.amount == 90
    assert not any(c.category_id == OUT for c in report.categories)


async def test_dashboard_trends_category_trend(db_session: AsyncSession) -> None:
    from app.api.v1.endpoints.dashboard_trends import get_category_trend

    day = date(2024, 6, 15)
    await _seed(db_session, day=day)
    months = await get_category_trend(category_id=GROC, year=2024, db=db_session)
    june = next(m for m in months if m.month == 6)
    assert june.total is not None and june.total.amount == 90


async def test_dashboard_trends_multi_category_trend(db_session: AsyncSession) -> None:
    from app.api.v1.endpoints.dashboard_trends import get_multi_category_trend

    day = date(2024, 6, 15)
    await _seed(db_session, day=day)
    items = await get_multi_category_trend(year=2024, db=db_session)
    groc = next((i for i in items if i.category_id == GROC), None)
    june = None if groc is None else groc.months[5]  # index 5 = June
    assert june is not None and june.amount == 90
    assert not any(i.category_id == OUT for i in items)


async def test_assistant_top_categories(db_session: AsyncSession) -> None:
    from app.schemas.assistant import AssistantQuery
    from app.services.assistant import execute_query

    today = today_local()
    await _seed(db_session, day=today)
    q = AssistantQuery(
        intent="top_categories", entity=None, period_label="this_month",
        date_from=today.replace(day=1), date_to=today,
    )
    answer = await execute_query(db_session, q, source="test")
    groc_row = next((r for r in answer.rows if r.label == "Groceries 1580"), None)
    assert groc_row is not None and groc_row.amount == Money(Decimal(90), "EUR")
    assert not any(r.label == "Left out 1580" for r in answer.rows)


async def test_copilot_digest_top_category(db_session: AsyncSession) -> None:
    from app.services.copilot_digest import build_digest

    await _seed(db_session, day=today_local())
    digest = await build_digest(db_session, period="week")
    top = digest.facts["top_category"]
    assert top is not None
    assert top["name"] == "Groceries 1580"
    assert top["amount"] == pytest.approx(90.0)


async def test_insights_page_month(db_session: AsyncSession) -> None:
    from app.services.insights_page import build_month

    today = today_local()
    # The ledger must reach the 1st of the shown month to count as observed; seed a second,
    # earlier row on an ordinary category so the running month is not the ledger's first.
    await _seed(db_session, day=today)
    db_session.add(Transaction(
        id="t_1580_floor", account_id="acc_1580", booking_date=today.replace(day=1),
        currency="EUR", category_id=GROC, amount=-1.0,
    ))
    await db_session.commit()
    page = await build_month(db_session, None)
    groc = next((c for c in page["categories"] if c["id"] == GROC), None)
    assert groc is not None and groc["value"].amount == Decimal("91")
    assert not any(c["id"] == OUT for c in page["categories"])


async def test_assistant_category_spend_variation(db_session: AsyncSession) -> None:
    from app.services import assistant

    await _seed(db_session, day=date(2024, 6, 15))
    # A second split two months later: the variation needs two active months per category, or
    # neither category reaches the ranking and the assertion below would pass on nothing.
    db_session.add(Transaction(
        id="t_1580_aug", account_id="acc_1580", booking_date=date(2024, 8, 15), currency="EUR",
        category_id=GROC, amount=-30.0 + OUT_PART,
        splits=[{"category_id": GROC, "amount": -30.0}, {"category_id": OUT, "amount": OUT_PART}],
    ))
    await db_session.commit()
    rows = await assistant.category_spend_variation(
        db_session, date_from=date(2024, 1, 1), date_to=date(2024, 12, 31),
        filters=await assistant._cashflow_filters(db_session), conversion=await exact_figures.conversion(db_session),
        excluded_category_ids=await assistant._cashflow_excluded_category_ids(db_session),
    )
    names = [r["category"] for r in rows]
    assert "Groceries 1580" in names
    assert "Left out 1580" not in names


async def test_dashboard_uncategorized_is_not_the_excluded_part(db_session: AsyncSession) -> None:
    """#1707: the card's Uncategorized remainder held OUT's part, which is left out, not unfiled."""
    from app.api.v1.endpoints.dashboard import get_categories

    today = today_local()
    await _seed(db_session, day=today)
    breakdown = await get_categories(
        from_date=today.replace(day=1), to_date=today, db=db_session
    )
    assert float(breakdown.uncategorized_total.amount) == pytest.approx(0.0, abs=MONEY_EPSILON)
    assert float(breakdown.grand_total.amount) == pytest.approx(90.0)


async def test_report_category_table_leaves_the_excluded_part_out(db_session: AsyncSession) -> None:
    """#1707: the report builder's category table printed OUT's part as spending of its own."""
    from app.services.report_planner import _dataset_for_widget

    await _seed(db_session, day=date(2024, 6, 15))
    rows = await _dataset_for_widget(
        db=db_session, datasource_key="cashflow_by_category", from_date=date(2024, 6, 1),
        to_date=date(2024, 6, 30), dimensions=["category"], metrics=["expense"], merged_filters={},
    )
    assert {str(r["category"]): float(r["expense"]) for r in rows} == pytest.approx(
        {"Groceries 1580": 90.0}
    )


async def test_the_help_names_where_the_posts_and_the_expenses_gauge_part(
    db_session: AsyncSession,
) -> None:
    """#1976: the help said the Money flow posts come to the Expenses gauge exactly. A split
    crossing a left-out category is counted per part in the posts and whole, by the category the
    row is filed under, in the gauge (#1707): row A counts whole, row B drops whole."""
    from app.api.v1.endpoints.dashboard import get_categories, get_summary

    today = today_local()
    await _seed(db_session, day=today)
    db_session.add(Transaction(
        id="t_1976_b", account_id="acc_1580", booking_date=today, currency="EUR", category_id=OUT,
        amount=-100.0,
        splits=[{"category_id": OUT, "amount": -30.0}, {"category_id": GROC, "amount": -70.0}],
    ))
    await db_session.commit()
    period = {"from_date": today.replace(day=1), "to_date": today}
    breakdown = await get_categories(**period, db=db_session)
    summary = await get_summary(**period, db=db_session)
    assert breakdown.total_spend is not None and summary.total_expenses_month is not None
    assert float(breakdown.total_spend.amount) == pytest.approx(160.0)
    assert float(summary.total_expenses_month.amount) == pytest.approx(150.0)

    help_page = (Path(__file__).resolve().parents[2] / "docs/help/money-in-and-out.md").read_text(
        encoding="utf-8"
    )
    paragraph = next(p for p in help_page.split("\n\n") if p.startswith("A **post** is"))
    claim = next(s for s in paragraph.split(". ") if "Expenses gauge" in s)
    for words in ("split", "excluded category", "whole booking", "the category it is filed under"):
        assert words in claim, claim
