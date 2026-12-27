"""A scheduled workbook is written in the schedule's language (#1790).

The export sends the reader's words with the request (#1782), because every translation in this
app lives in the client. A schedule has no reader at a keyboard, and the dialog stopped making xlsx
schedules, but one made before that still goes out: it sent no words, so its workbook stayed
English on a Dutch schedule. The dispatcher now asks the frontend for the same words, in the
schedule's language, as it asks for the window's label. Every calendar day is derived from
`today_local()`.
"""

from __future__ import annotations

import io
import math
from datetime import date, timedelta

import httpx
import pytest
from openpyxl import load_workbook
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.auth import AuthUser
from app.models.report_template import ReportSubscription, ReportTemplate
from app.services import report_pdf_renderer
from app.services import report_subscriptions as subscription_service
from app.services.report_pdf_renderer import fetch_workbook_words
from tests.test_report_templates import _seed_account, _txn

pytestmark = pytest.mark.asyncio

_CONFIG = {
    "layout": [{"widgetId": "w1", "x": 0, "y": 0, "w": 6, "h": 4}],
    "widgets": [
        {
            "id": "w1",
            "type": "table",
            "datasource": {
                "key": "cashflow_by_category",
                "dimensions": ["category"],
                "metrics": ["income", "expense", "net"],
                "filters": {},
            },
            "style": {"title": "Spend by category"},
        }
    ],
}

_DUTCH = {
    "labels": {
        "overview": "Rapport",
        "sheet": "Tabblad",
        "type": "Soort",
        "rows": "Rijen",
        "type.table": "Tabel",
        "column.category": "Categorie",
    },
    "titles": {"w1": "Uitgaven per categorie"},
}


async def _xlsx_schedule(db: AsyncSession) -> tuple[ReportSubscription, date]:
    """An xlsx schedule in Dutch, made before the dialog stopped offering the format, and the day
    it goes out: today, so its window is last month, which holds one expense."""
    owner = AuthUser(username="wb_owner_1790", password_hash="dummy_hash")
    db.add(owner)
    await db.flush()
    account = await _seed_account(db, account_id="acc_wb_1790")
    today = today_local()
    last_month = today.replace(day=1) - timedelta(days=1)
    db.add(_txn(txn_id="wb1790", account_id=account.id, booking_date=last_month.replace(day=10),
                amount=-120.0, category_id="cat_groceries", counterparty_name="Albert Heijn"))
    db.add(ReportTemplate(id="tpl_wb_1790", user_id=owner.id, name="Cashflow", config_json=_CONFIG,
                          is_system=False, is_favorite=False))
    subscription = ReportSubscription(
        id="rpt_sub_wb_1790", user_id=owner.id, name="Maandelijkse kasstroom",
        recipient_email="board@example.com", report_format="xlsx", template_id="tpl_wb_1790",
        period_strategy="previous_month", locale="nl", day_of_month=1, is_active=True,
    )
    db.add(subscription)
    await db.commit()
    return subscription, today


async def test_the_dispatcher_asks_for_the_words_in_the_schedule_language(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: dict[str, object] = {}

    async def _dutch(**kwargs: object) -> dict[str, dict[str, str]]:
        asked.update(kwargs)
        return _DUTCH

    monkeypatch.setattr(report_pdf_renderer, "fetch_workbook_words", _dutch)
    subscription, today = await _xlsx_schedule(db_session)

    xlsx_bytes, _name = await subscription_service._build_template_xlsx(
        db=db_session, subscription=subscription, run_date=today
    )

    workbook = load_workbook(io.BytesIO(xlsx_bytes))
    assert workbook.sheetnames == ["Rapport", "Uitgaven per categorie"]
    rows = [[cell.value for cell in row] for row in workbook["Rapport"].iter_rows()]
    at = next(i for i, row in enumerate(rows) if row[0] == "Tabblad")
    assert rows[at][:3] == ["Tabblad", "Soort", "Rijen"]
    assert rows[at + 1][:2] == ["Uitgaven per categorie", "Tabel"]
    assert asked["locale"] == "nl"
    assert asked["titles"] == {"w1": "Spend by category"}
    widgets = asked["widgets"]
    assert isinstance(widgets, list) and [w["widget_id"] for w in widgets] == ["w1"]


async def test_a_frontend_that_cannot_answer_leaves_the_english_workbook(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The words never hold a delivery back: without them the workbook is the English it was."""

    async def _cannot_answer(**_kwargs: object) -> None:
        return None

    monkeypatch.setattr(report_pdf_renderer, "fetch_workbook_words", _cannot_answer)
    subscription, today = await _xlsx_schedule(db_session)

    xlsx_bytes, _name = await subscription_service._build_template_xlsx(
        db=db_session, subscription=subscription, run_date=today
    )

    assert load_workbook(io.BytesIO(xlsx_bytes)).sheetnames == ["Overview", "Spend by category"]


async def test_the_words_are_asked_with_the_names_only(monkeypatch: pytest.MonkeyPatch) -> None:
    """Only text travels: a figure, a date or a withheld NaN goes as null, which is all the words
    need (a column's key, a name's spelling, how many rows the slice holds)."""
    posted: dict[str, object] = {}

    async def _answer(_self: object, url: str, **kwargs: object) -> httpx.Response:
        posted["url"] = url
        posted["json"] = kwargs.get("json")
        return httpx.Response(200, json={
            "labels": {"overview": "Rapport", "rows": 3, "sheet": ""},
            "titles": {"w1": "Uitgaven per categorie", "w2": None},
        })

    monkeypatch.setattr("httpx.AsyncClient.post", _answer)
    words = await fetch_workbook_words(
        widgets=[{
            "widget_id": "w1",
            "widget_type": "table",
            "datasource_key": "cashflow_by_category",
            "total_rows": 4,
            "dataset": [{"category": "Groceries", "category_id": "cat_groceries",
                         "expense": math.nan, "month": date(2026, 8, 1)}],
        }],
        titles={"w1": "Spend by category"},
        locale="nl",
    )

    assert str(posted["url"]).endswith("/render/workbook-labels")
    assert posted["json"] == {
        "locale": "nl",
        "titles": {"w1": "Spend by category"},
        "widgets": [{
            "widget_id": "w1",
            "widget_type": "table",
            "total_rows": 4,
            "dataset": [{"category": "Groceries", "category_id": "cat_groceries",
                         "expense": None, "month": None}],
        }],
    }
    assert words == {"labels": {"overview": "Rapport"}, "titles": {"w1": "Uitgaven per categorie"}}


async def test_a_frontend_that_refuses_or_is_down_is_none(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _refuse(_self: object, url: str, **kwargs: object) -> httpx.Response:
        return httpx.Response(502, text="no")

    monkeypatch.setattr("httpx.AsyncClient.post", _refuse)
    assert await fetch_workbook_words(widgets=[], titles={}, locale="nl") is None

    async def _unreachable(_self: object, url: str, **kwargs: object) -> httpx.Response:
        raise httpx.ConnectError("down")

    monkeypatch.setattr("httpx.AsyncClient.post", _unreachable)
    assert await fetch_workbook_words(widgets=[], titles={}, locale="nl") is None
