"""The report says what it could not measure (#2008).

Five gaps the bug hunt of 4 October 2026 measured on the report, each a figure that left the
building without its reservation:

* the P&L printed `Total income` and `Total expenses` from the lines it could measure while a
  category in a currency without a rate stood apart, unmeasured;
* a category with spending in such a currency also had its income side withheld, because the
  income total carried a zero in that currency, and the money flow dropped it without a mark;
* a rate ten days old reached the dashboard's panels and no report, and the workbook said nothing
  about a currency without a rate either;
* the net-worth line printed a calculated day as if every part of it was known;
* the statement of net worth printed no Crypto line for a wallet that never synced, where the
  dashboard keeps it at 0 with a warning (the owner's decision of 23 September 2026, #1346).
"""

from __future__ import annotations

import io
from datetime import date, datetime, timedelta
from typing import Any

import httpx
import pytest
from httpx import AsyncClient
from openpyxl import load_workbook
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import from_minor
from app.core.timezone import today_local
from app.models.account import Account
from app.models.category import Category
from app.models.crypto_wallet import CryptoWallet
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from app.schemas.figure_trace import FLAG_CRYPTO_NEVER_VALUED
from app.services import net_worth_history, report_planner
from app.services.net_worth_entries import LEG_ACCOUNT, LEG_ASSET
from app.services.net_worth_history import NetWorthDay
from app.services.report_planner import _dataset_for_widget, _gross_by_category
from app.services.report_scope import require_scope, scope_for_datasource
from app.services.report_templates import validate_template_config

pytestmark = pytest.mark.asyncio

_FROM = date(2026, 6, 1)
_TO = date(2026, 6, 30)


def _txn(tid: str, account: str, amount: float, currency: str, category_id: str) -> Transaction:
    return Transaction(
        id=tid, account_id=account, booking_date=date(2026, 6, 5), value_date=date(2026, 6, 5),
        amount=amount, currency=currency, category_id=category_id, counterparty_name="Shop",
        is_internal_transfer=False,
    )


async def _one_aed_expense(db: AsyncSession) -> None:
    """Wages +3000 and Rent -1000 in euros; Groceries -400 in euros and -10 in dirhams, a currency
    the ECB does not publish and for which no rate is on file."""
    db.add_all(
        [
            Account(id="a_eur_2008", iban="NL00EUR0000002008", name="Main", balance=0.0,
                    currency="EUR", is_active=True, is_manual=False, is_own_account=True),
            Account(id="a_aed_2008", iban="AE00AED0000002008", name="Dubai", balance=0.0,
                    currency="AED", is_active=True, is_manual=False, is_own_account=True),
            Category(id="c_wage_2008", name="Wages", monthly_budget=0.0),
            Category(id="c_rent_2008", name="Rent", monthly_budget=0.0),
            Category(id="c_groc_2008", name="Groceries", monthly_budget=0.0),
        ]
    )
    await db.flush()
    db.add_all(
        [
            _txn("t_wage", "a_eur_2008", 3000.0, "EUR", "c_wage_2008"),
            _txn("t_rent", "a_eur_2008", -1000.0, "EUR", "c_rent_2008"),
            _txn("t_groc_eur", "a_eur_2008", -400.0, "EUR", "c_groc_2008"),
            _txn("t_groc_aed", "a_aed_2008", -10.0, "AED", "c_groc_2008"),
        ]
    )
    await db.commit()


async def _rows(
    db: AsyncSession, key: str, dimensions: list[str], metrics: list[str], *,
    from_date: date = _FROM, to_date: date = _TO,
) -> list[dict]:
    return await _dataset_for_widget(
        db=db, datasource_key=key, from_date=from_date, to_date=to_date, dimensions=dimensions,
        metrics=metrics, merged_filters={"compare_to": "none"},
    )


async def test_one_aed_expense_leaves_total_expenses_empty(db_session: AsyncSession) -> None:
    await _one_aed_expense(db_session)
    rows = await _rows(db_session, "profit_loss", ["line"], ["amount"])
    lines = {(r["group"], r["kind"], r["label"]): r["amount"] for r in rows}

    # The category the dirhams touch is listed blank, apart, as before.
    assert lines[("result", "line", "Groceries")] is None
    # Every total touching it is withheld: it belongs to neither section on the page, so neither
    # section's total is the sum of what it holds.
    assert lines[("expense", "total", "Total expenses")] is None, lines
    assert lines[("income", "total", "Total income")] is None, lines
    assert lines[("result", "total", "Net result")] is None
    # THE INSTRUMENT: the lines the dirhams never touched keep their figures.
    assert lines[("expense", "line", "Rent")] == pytest.approx(1000.0)
    assert lines[("income", "line", "Wages")] == pytest.approx(3000.0)


async def test_a_measured_statement_keeps_its_totals(db_session: AsyncSession) -> None:
    """The other half: without the dirhams both totals print, so the withholding is the line's."""
    await _one_aed_expense(db_session)
    await db_session.delete(await db_session.get(Transaction, "t_groc_aed"))
    await db_session.commit()
    rows = await _rows(db_session, "profit_loss", ["line"], ["amount"])
    lines = {(r["group"], r["kind"], r["label"]): r["amount"] for r in rows}
    assert lines[("expense", "total", "Total expenses")] == pytest.approx(1400.0)
    assert lines[("income", "total", "Total income")] == pytest.approx(3000.0)


async def test_a_side_without_the_currency_is_known(db_session: AsyncSession) -> None:
    """Groceries took no income: its income side is a known zero, whatever currency its spending
    was in. Only the side the dirhams are on is withheld."""
    await _one_aed_expense(db_session)
    scoped = require_scope(
        await scope_for_datasource(db_session, "profit_loss", include_internal_transfers=False),
        "profit_loss",
    )
    gross = await _gross_by_category(db_session, _FROM, _TO, scoped=scoped)
    income, expense = gross["Groceries"]
    assert expense is None
    assert income == from_minor(0, "EUR"), gross["Groceries"]


async def test_the_money_flow_marks_the_leg_it_leaves_out(db_session: AsyncSession) -> None:
    await _one_aed_expense(db_session)
    rows = await _rows(db_session, "money_flow", ["source", "target"], ["amount"])
    flows = {(r["source"], r["target"]): r["amount"] for r in rows}

    # Groceries is not drawn, and the dataset says so: its spending leg stands with no figure.
    assert ("Income", "Groceries") in flows, flows
    assert flows[("Income", "Groceries")] is None
    marked = next(r for r in rows if r["target"] == "Groceries")
    assert marked["target_category_id"] == "c_groc_2008"
    # Its income side is a known zero, so it is no source of the hub, marked or not.
    assert not any(source == "Groceries" for source, _target in flows), flows
    # No tail claims to balance a hub that left a leg off.
    assert not any(target == "Retained" or source == "Drawdown" for source, target in flows)
    # THE INSTRUMENT: the measured legs keep their figures.
    assert flows[("Wages", "Income")] == pytest.approx(3000.0)
    assert flows[("Income", "Rent")] == pytest.approx(1000.0)


def _hours_ago(hours: int) -> datetime:
    return datetime.utcnow() - timedelta(hours=hours)


async def _stale_pound_and_rateless_franc(db: AsyncSession) -> None:
    """A pound account whose rate is ten days old, and a franc account with no rate at all."""
    db.add_all(
        [
            Account(id="a_gbp_2008", iban="GB00GBP0000002008", name="London", balance=100.0,
                    currency="GBP", is_active=True, is_manual=True, is_own_account=True),
            Account(id="a_chf_2008", iban="CH00CHF0000002008", name="Alps", balance=100.0,
                    currency="CHF", is_active=True, is_manual=True, is_own_account=True),
            # An ECB quote, as the refresh writes it (`rate` is its inverse), ten days old.
            ExchangeRate(currency="GBP", rate=1.0 / 0.85, quote="0.85", source="ecb",
                         updated_at=_hours_ago(24 * 10)),
        ]
    )
    await db.commit()


_CONFIG: dict[str, Any] = {
    "layout": [{"widgetId": "w1", "x": 0, "y": 0, "w": 6, "h": 6}],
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
            "style": {"title": "Block"},
        }
    ],
}


async def test_a_rate_ten_days_old_is_in_the_payload(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _stale_pound_and_rateless_franc(db_session)
    resp = await client.post(
        "/api/v1/reports/preview",
        json={"from_date": _FROM.isoformat(), "to_date": _TO.isoformat(), "locale": "en",
              "runtime_filters": {}, "config_json": _CONFIG},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["fx_stale_currencies"] == ["GBP"]
    assert body["fx_estimate_currencies"] == ["CHF"]


async def test_a_rate_ten_days_old_travels_to_the_headless_pdf(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services.report_pdf_renderer import generate_template_pdf_bytes

    captured: dict[str, Any] = {}

    def _capture(payload: dict[str, Any], **_kwargs: object) -> str:
        captured.update(payload)
        return "sess_2008"

    async def _pdf(_self: object, _url: str, **_kwargs: object) -> httpx.Response:
        return httpx.Response(200, headers={"content-type": "application/pdf"}, content=b"%PDF-1.4")

    monkeypatch.setattr("app.services.report_render_session.create_render_session", _capture)
    monkeypatch.setattr("httpx.AsyncClient.post", _pdf)
    await _stale_pound_and_rateless_franc(db_session)

    await generate_template_pdf_bytes(
        db=db_session, config_json=_CONFIG, from_date=_FROM, to_date=_TO, runtime_filters={},
        title="Report", description="", locale="en", generated_at=None, file_name="report",
    )
    assert captured["fx_stale_currencies"] == ["GBP"]
    assert captured["fx_estimate_currencies"] == ["CHF"]


def _report_tab_lines(content: bytes) -> list[str]:
    tab = load_workbook(io.BytesIO(content)).worksheets[0]
    return [str(row[0]) for row in tab.iter_rows(values_only=True) if row and row[0] is not None]


async def test_a_rate_ten_days_old_is_on_the_worksheet(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _stale_pound_and_rateless_franc(db_session)

    async def _export(labels: dict[str, str] | None) -> list[str]:
        resp = await client.post(
            "/api/v1/reports/export.xlsx",
            json={"from_date": _FROM.isoformat(), "to_date": _TO.isoformat(), "locale": "en",
                  "runtime_filters": {}, "file_name": "report", "report_title": "Report",
                  "config_json": _CONFIG, **({"labels": labels} if labels else {})},
        )
        assert resp.status_code == 200, resp.text
        return _report_tab_lines(resp.content)

    # The English the workbook writes without a client's words.
    lines = await _export(None)
    assert "Exchange rate out of date: GBP" in lines, lines
    assert "No exchange rate available: CHF" in lines, lines
    # And the reader's own words, when the client sends them.
    lines = await _export({"fx_stale": "Wisselkoers niet actueel", "fx_estimate": "Geen koers"})
    assert "Wisselkoers niet actueel: GBP" in lines, lines
    assert "Geen koers: CHF" in lines, lines


async def test_a_scheduled_workbook_carries_the_rates_too(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services import report_pdf_renderer
    from app.services import report_subscriptions as subscription_service
    from tests.test_a_scheduled_workbook_speaks_its_language import _xlsx_schedule

    async def _no_words(**_kwargs: object) -> None:
        return None

    monkeypatch.setattr(report_pdf_renderer, "fetch_workbook_words", _no_words)
    await _stale_pound_and_rateless_franc(db_session)
    subscription, today = await _xlsx_schedule(db_session)

    content, _name = await subscription_service._build_template_xlsx(
        db=db_session, subscription=subscription, run_date=today
    )
    lines = _report_tab_lines(content)
    assert "Exchange rate out of date: GBP" in lines, lines
    assert "No exchange rate available: CHF" in lines, lines


async def test_the_never_synced_wallet_carries_its_flag_in_the_balance(
    db_session: AsyncSession,
) -> None:
    db_session.add(CryptoWallet(id="w_2008", label="Cold", blockchain="BTC", address="bc1q2008"))
    await db_session.commit()

    # The running month: its statement is today's, where a wallet has a value (RPT-6, #2825).
    today = today_local()
    rows = await _rows(
        db_session, "balance_statement", ["line"], ["amount"], from_date=today.replace(day=1),
        to_date=today,
    )
    crypto = next((r for r in rows if r["label"] == "Crypto"), None)
    # It stays in at 0, as the dashboard keeps it (#1346), and the line says why it is 0.
    assert crypto is not None, [r["label"] for r in rows]
    assert crypto["amount"] == pytest.approx(0.0)
    assert crypto["flags"] == [FLAG_CRYPTO_NEVER_VALUED]


async def test_a_synced_wallet_carries_no_flag(db_session: AsyncSession) -> None:
    db_session.add(
        CryptoWallet(id="w_2008b", label="Hot", blockchain="BTC", address="bc1q2008b",
                     balance_eur=250.0, last_synced_at=datetime(2026, 6, 1, 12, 0))
    )
    await db_session.commit()

    today = today_local()
    rows = await _rows(
        db_session, "balance_statement", ["line"], ["amount"], from_date=today.replace(day=1),
        to_date=today,
    )
    crypto = next(r for r in rows if r["label"] == "Crypto")
    assert crypto["amount"] == pytest.approx(250.0)
    assert "flags" not in crypto


async def test_a_calculated_month_names_the_legs_not_known_yet(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """June is calculated without the account, July calculated in full, August stored."""
    euro = "EUR"

    async def _series(*_args: object, **_kwargs: object) -> list[NetWorthDay]:
        return [
            NetWorthDay(day=date(2026, 6, 30), as_of=date(2026, 6, 30), computed=True,
                        unknown_legs=(LEG_ACCOUNT, LEG_ASSET), figure=from_minor(10_000_000, euro)),
            NetWorthDay(day=date(2026, 7, 31), as_of=date(2026, 7, 31), computed=True,
                        unknown_legs=(), figure=from_minor(10_500_000, euro)),
            NetWorthDay(day=date(2026, 8, 31), as_of=date(2026, 8, 31), computed=False,
                        unknown_legs=(), figure=from_minor(10_600_000, euro)),
        ]

    monkeypatch.setattr(net_worth_history, "net_worth_series", _series)
    db_session.add(
        Account(id="a_nw_2008", iban="NL00NWH0000002008", name="Main", balance=0.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True)
    )
    await db_session.commit()

    rows = await report_planner._dataset_for_widget(
        db=db_session, datasource_key="net_worth_history", from_date=date(2026, 6, 1),
        to_date=date(2026, 8, 31), dimensions=["month"], metrics=["net_worth"], merged_filters={},
    )
    by_month = {r["month"]: r for r in rows}
    assert (by_month["2026-06"]["computed"], by_month["2026-06"]["unknown_legs"]) == (
        True, [LEG_ACCOUNT, LEG_ASSET]
    )
    assert (by_month["2026-07"]["computed"], by_month["2026-07"]["unknown_legs"]) == (True, [])
    assert (by_month["2026-08"]["computed"], by_month["2026-08"]["unknown_legs"]) == (False, [])
    assert by_month["2026-06"]["net_worth"] == pytest.approx(100_000.0)


async def test_the_workbook_writes_no_list_a_row_carries(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """A block asked with no dimensions keeps every column its rows carry; a line's flags are a
    list, which no cell can hold, so the sheet leaves that column out rather than failing."""
    db_session.add(CryptoWallet(id="w_2008c", label="Cold", blockchain="BTC", address="bc1q2008c"))
    await db_session.commit()
    config = {
        "layout": [{"widgetId": "w1", "x": 0, "y": 0, "w": 6, "h": 6}],
        "widgets": [{"id": "w1", "type": "statement", "style": {"title": "Balance"},
                     "datasource": {"key": "balance_statement", "dimensions": [],
                                    "metrics": [], "filters": {}}}],
    }
    validate_template_config(config)
    resp = await client.post(
        "/api/v1/reports/export.xlsx",
        json={"from_date": "2026-06-01", "to_date": "2026-06-30", "locale": "en",
              "runtime_filters": {}, "file_name": "nw", "report_title": "NW", "config_json": config},
    )
    assert resp.status_code == 200, resp.text
    sheet = load_workbook(io.BytesIO(resp.content))["Balance"]
    heads = [sheet.cell(row=3, column=c).value for c in range(1, sheet.max_column + 1)]
    assert "Label" in heads and "Flags" not in heads, heads
