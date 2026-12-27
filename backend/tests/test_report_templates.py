from __future__ import annotations

import ast
import copy
import io
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import time_machine
from httpx import AsyncClient
from openpyxl import load_workbook
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from app.models.auth import AuthUser
from app.models.category import Category
from app.models.investment import Investment
from app.models.investment_snapshot import InvestmentSnapshot
from app.models.manual_asset import ManualAsset
from app.models.net_worth_snapshot import NetWorthSnapshot
from app.models.report_template import ReportArchive, ReportRun, ReportTemplate
from app.models.transaction import Transaction
from app.services.report_templates import ReportTemplateValidationError, validate_template_config

_VALID_CONFIG = {
    "layout": [{"widgetId": "w1", "x": 0, "y": 0, "w": 6, "h": 4}],
    "widgets": [
        {
            "id": "w1",
            "type": "sankey",
            "datasource": {
                "key": "cashflow_by_category",
                "dimensions": ["month", "category"],
                "metrics": ["amount"],
                "filters": {"exclude_internal": True},
            },
        }
    ],
}

_VALID_EXTENDED_CONFIG = {
    "layout": [{"widgetId": "w1", "x": 0, "y": 0, "w": 6, "h": 4}],
    "widgets": [
        {
            "id": "w1",
            "type": "area",
            "datasource": {
                "key": "net_worth_history",
                "dimensions": ["month"],
                "metrics": ["net_worth"],
                "filters": {},
            },
        }
    ],
}


async def _seed_account(
    db_session: AsyncSession,
    *,
    account_id: str = "acc_reports",
    account_name: str = "Report account",
    account_iban: str = "NL91TEST0000000091",
) -> Account:
    account = Account(
        id=account_id,
        iban=account_iban,
        name=account_name,
        balance=0.0,
        currency="EUR",
        is_active=True,
    )
    db_session.add(account)
    await db_session.flush()
    return account


async def _seed_investment(db_session: AsyncSession, *, investment_id: str = "inv_reports") -> Investment:
    investment = Investment(
        id=investment_id,
        name="World ETF",
        kind="etf",
        current_value=0.0,
        currency="EUR",
        is_active=True,
    )
    db_session.add(investment)
    await db_session.flush()
    return investment


def _txn(
    *,
    txn_id: str,
    account_id: str,
    booking_date: date,
    amount: float,
    category_id: str | None,
    counterparty_name: str | None,
    is_internal_transfer: bool = False,
) -> Transaction:
    return Transaction(
        id=txn_id,
        account_id=account_id,
        booking_date=booking_date,
        amount=amount,
        currency="EUR",
        category_id=category_id,
        counterparty_name=counterparty_name,
        is_internal_transfer=is_internal_transfer,
    )


def test_validate_template_config_accepts_valid_payload() -> None:
    normalized = validate_template_config(_VALID_CONFIG)
    assert normalized["widgets"][0]["id"] == "w1"
    assert normalized["widgets"][0]["datasource"]["key"] == "cashflow_by_category"


def test_validate_template_config_rejects_duplicate_widget_ids() -> None:
    config = {
        "layout": [
            {"widgetId": "w1", "x": 0, "y": 0, "w": 6, "h": 4},
            {"widgetId": "w1", "x": 6, "y": 0, "w": 6, "h": 4},
        ],
        "widgets": [
            {
                "id": "w1",
                "type": "bar",
                "datasource": {
                    "key": "cashflow_by_category",
                    "dimensions": ["month"],
                    "metrics": ["amount"],
                    "filters": {},
                },
            },
            {
                "id": "w1",
                "type": "line",
                "datasource": {
                    "key": "cashflow_by_category",
                    "dimensions": ["month"],
                    "metrics": ["amount"],
                    "filters": {},
                },
            },
        ],
    }

    with pytest.raises(ReportTemplateValidationError):
        validate_template_config(config)


def test_validate_template_config_accepts_extended_widget_and_datasource() -> None:
    normalized = validate_template_config(_VALID_EXTENDED_CONFIG)
    assert normalized["widgets"][0]["type"] == "area"
    assert normalized["widgets"][0]["datasource"]["key"] == "net_worth_history"


def test_safe_eval_formula_computes_and_refuses_unsafe_input() -> None:
    from app.services.report_planner import _safe_eval_formula

    variables = {"income": 1000.0, "expense": 600.0, "net": 400.0}
    assert _safe_eval_formula("(income - expense) / income * 100", variables) == 40.0
    assert _safe_eval_formula("min(net, 100) + abs(-5)", variables) == 105.0
    assert _safe_eval_formula("net / (income - 1000)", variables) is None  # division by zero
    with pytest.raises(ValueError):
        _safe_eval_formula("unknown_var * 2", variables)  # unknown variable
    with pytest.raises(ValueError):
        _safe_eval_formula("__import__('os').system('id')", variables)  # no calls/attributes


@pytest.mark.asyncio
async def test_render_template_returns_404_for_unknown_template(client: AsyncClient) -> None:
    resp = await client.post(
        "/api/v1/reports/templates/rpt_missing/render",
        json={
            "from_date": date(2026, 1, 1).isoformat(),
            "to_date": date(2026, 1, 31).isoformat(),
            "locale": "nl",
            "runtime_filters": {"exclude_internal": True},
        },
    )
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_render_template_stores_run(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)

    user = AuthUser(username="report_admin", password_hash="dummy_hash")
    db_session.add(user)
    await db_session.flush()

    template = ReportTemplate(
        id="rpt_tpl_1",
        user_id=user.id,
        name="Cashflow template",
        description="test",
        category="cashflow",
        config_json=_VALID_CONFIG,
    )
    db_session.add(template)
    await db_session.commit()

    resp = await client.post(
        "/api/v1/reports/templates/rpt_tpl_1/render",
        json={
            "from_date": date(2026, 1, 1).isoformat(),
            "to_date": date(2026, 1, 31).isoformat(),
            "locale": "nl",
            "runtime_filters": {"exclude_internal": True},
        },
    )
    assert resp.status_code == 200

    payload = resp.json()
    assert payload["template_id"] == "rpt_tpl_1"
    assert len(payload["resolved_widgets"]) == 1
    assert payload["resolved_widgets"][0]["widget_id"] == "w1"
    assert payload["resolved_widgets"][0]["dataset"] == []
    assert payload["warnings"] == []
    # The FX caveat reaches the WIRE, not just the planner's dict. The drop was in the endpoint,
    # not in the schema, so asserting on the model would have proved nothing. This install is
    # EUR-only, hence empty — the point is that the key is there at all.
    assert payload["fx_estimate_currencies"] == []

    result = await db_session.execute(
        select(ReportRun).where(ReportRun.template_id == "rpt_tpl_1")
    )
    run = result.scalar_one_or_none()
    assert run is not None
    assert run.output_json["resolved_widgets"][0]["widget_id"] == "w1"


@pytest.mark.asyncio
async def test_preview_template_accepts_draft_config_without_template_id(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)

    resp = await client.post(
        "/api/v1/reports/preview",
        json={
            "from_date": date(2026, 1, 1).isoformat(),
            "to_date": date(2026, 1, 31).isoformat(),
            "locale": "nl",
            "runtime_filters": {"exclude_internal": True},
            "config_json": _VALID_EXTENDED_CONFIG,
        },
    )
    assert resp.status_code == 200

    payload = resp.json()
    assert payload["template_id"] == "draft_preview"
    assert payload["resolved_widgets"][0]["widget_id"] == "w1"
    assert payload["resolved_widgets"][0]["dataset"] == []
    assert payload["warnings"] == []

    result = await db_session.execute(select(ReportRun))
    assert result.scalar_one_or_none() is None


@pytest.mark.asyncio
async def test_preview_template_top_merchants_returns_aggregated_data(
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
            _txn(
                txn_id="txn_top_1",
                account_id=account.id,
                booking_date=date(2026, 1, 5),
                amount=-120.0,
                category_id="cat_groceries",
                counterparty_name="Albert Heijn",
            ),
            _txn(
                txn_id="txn_top_2",
                account_id=account.id,
                booking_date=date(2026, 1, 7),
                amount=-80.0,
                category_id="cat_groceries",
                counterparty_name="Albert Heijn",
            ),
            _txn(
                txn_id="txn_top_3",
                account_id=account.id,
                booking_date=date(2026, 1, 8),
                amount=-90.0,
                category_id="cat_transport",
                counterparty_name="NS",
            ),
            _txn(
                txn_id="txn_top_internal",
                account_id=account.id,
                booking_date=date(2026, 1, 9),
                amount=-500.0,
                category_id="cat_internal",
                counterparty_name="Internal Transfer",
                is_internal_transfer=True,
            ),
        ]
    )
    await db_session.commit()

    resp = await client.post(
        "/api/v1/reports/preview",
        json={
            "from_date": date(2026, 1, 1).isoformat(),
            "to_date": date(2026, 1, 31).isoformat(),
            "locale": "nl",
            "runtime_filters": {"exclude_internal": True},
            "config_json": {
                "layout": [{"widgetId": "w1", "x": 0, "y": 0, "w": 6, "h": 4}],
                "widgets": [
                    {
                        "id": "w1",
                        "type": "table",
                        "datasource": {
                            "key": "top_merchants",
                            "dimensions": ["merchant"],
                            "metrics": ["amount", "transaction_count"],
                            "filters": {},
                        },
                    }
                ],
            },
        },
    )

    assert resp.status_code == 200
    payload = resp.json()
    dataset = payload["resolved_widgets"][0]["dataset"]
    assert payload["warnings"] == []
    assert dataset[0]["merchant"] == "Albert Heijn"
    assert dataset[0]["amount"] == 200.0
    assert dataset[0]["transaction_count"] == 2
    assert dataset[1]["merchant"] == "NS"
    assert dataset[1]["amount"] == 90.0
    assert dataset[1]["transaction_count"] == 1


@pytest.mark.asyncio
async def test_preview_template_top_merchants_cleans_noisy_payment_strings(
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
            _txn(
                txn_id="txn_noise_1",
                account_id=account.id,
                booking_date=date(2026, 1, 4),
                amount=-55.0,
                category_id="cat_transport",
                counterparty_name="BEA, Apple Pay | Tango Voorbeeldstad, PAS301 | NR:1234",
            ),
            _txn(
                txn_id="txn_noise_2",
                account_id=account.id,
                booking_date=date(2026, 1, 6),
                amount=-45.0,
                category_id="cat_transport",
                counterparty_name="Tango via Rabo Betaalv",
            ),
        ]
    )
    await db_session.commit()

    resp = await client.post(
        "/api/v1/reports/preview",
        json={
            "from_date": date(2026, 1, 1).isoformat(),
            "to_date": date(2026, 1, 31).isoformat(),
            "locale": "nl",
            "runtime_filters": {"exclude_internal": True},
            "config_json": {
                "layout": [{"widgetId": "w1", "x": 0, "y": 0, "w": 6, "h": 4}],
                "widgets": [
                    {
                        "id": "w1",
                        "type": "table",
                        "datasource": {
                            "key": "top_merchants",
                            "dimensions": ["merchant"],
                            "metrics": ["amount", "transaction_count"],
                            "filters": {},
                        },
                    }
                ],
            },
        },
    )

    assert resp.status_code == 200
    payload = resp.json()
    dataset = payload["resolved_widgets"][0]["dataset"]
    assert payload["warnings"] == []
    assert dataset[0]["merchant"] == "Tango"
    assert dataset[0]["amount"] == 100.0
    assert dataset[0]["transaction_count"] == 2


@pytest.mark.asyncio
async def test_preview_template_cashflow_by_category_returns_monthly_aggregation(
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
            _txn(
                txn_id="txn_cash_1",
                account_id=account.id,
                booking_date=date(2026, 1, 10),
                amount=2500.0,
                category_id="cat_salary",
                counterparty_name="Employer",
            ),
            _txn(
                txn_id="txn_cash_2",
                account_id=account.id,
                booking_date=date(2026, 1, 11),
                amount=-120.0,
                category_id="cat_groceries",
                counterparty_name="Albert Heijn",
            ),
            _txn(
                txn_id="txn_cash_3",
                account_id=account.id,
                booking_date=date(2026, 2, 2),
                amount=-140.0,
                category_id="cat_groceries",
                counterparty_name="Albert Heijn",
            ),
            _txn(
                txn_id="txn_cash_4",
                account_id=account.id,
                booking_date=date(2026, 2, 3),
                amount=-50.0,
                category_id="cat_internal",
                counterparty_name="Internal Transfer",
                is_internal_transfer=True,
            ),
        ]
    )
    await db_session.commit()

    resp = await client.post(
        "/api/v1/reports/preview",
        json={
            "from_date": date(2026, 1, 1).isoformat(),
            "to_date": date(2026, 2, 28).isoformat(),
            "locale": "nl",
            "runtime_filters": {"exclude_internal": True},
            "config_json": {
                "layout": [{"widgetId": "w1", "x": 0, "y": 0, "w": 6, "h": 4}],
                "widgets": [
                    {
                        "id": "w1",
                        "type": "bar",
                        "datasource": {
                            "key": "cashflow_by_category",
                            "dimensions": ["month", "category"],
                            "metrics": ["income", "expense", "net", "transaction_count"],
                            "filters": {},
                        },
                    }
                ],
            },
        },
    )

    assert resp.status_code == 200
    payload = resp.json()
    assert payload["warnings"] == []

    dataset = payload["resolved_widgets"][0]["dataset"]
    by_key = {(row["month"], row["category"]): row for row in dataset}

    salary = by_key[("2026-01", "Salaris")]
    groceries_jan = by_key[("2026-01", "Boodschappen")]
    groceries_feb = by_key[("2026-02", "Boodschappen")]

    assert salary["income"] == 2500.0
    assert salary["expense"] == 0.0
    assert salary["net"] == 2500.0
    assert salary["transaction_count"] == 1

    assert groceries_jan["income"] == 0.0
    assert groceries_jan["expense"] == 120.0
    assert groceries_jan["net"] == -120.0
    assert groceries_jan["transaction_count"] == 1

    assert groceries_feb["income"] == 0.0
    assert groceries_feb["expense"] == 140.0
    assert groceries_feb["net"] == -140.0
    assert groceries_feb["transaction_count"] == 1


@pytest.mark.asyncio
async def test_preview_template_money_flow_returns_balanced_acyclic_flows(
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
            _txn(
                txn_id="mf_1",
                account_id=account.id,
                booking_date=date(2026, 1, 10),
                amount=2500.0,
                category_id="cat_salary",
                counterparty_name="Employer",
            ),
            _txn(
                txn_id="mf_2",
                account_id=account.id,
                booking_date=date(2026, 1, 11),
                amount=-120.0,
                category_id="cat_groceries",
                counterparty_name="Albert Heijn",
            ),
            _txn(
                txn_id="mf_3",
                account_id=account.id,
                booking_date=date(2026, 1, 12),
                amount=-80.0,
                category_id="cat_internal",
                counterparty_name="Internal",
                is_internal_transfer=True,
            ),
        ]
    )
    await db_session.commit()

    resp = await client.post(
        "/api/v1/reports/preview",
        json={
            "from_date": date(2026, 1, 1).isoformat(),
            "to_date": date(2026, 1, 31).isoformat(),
            "config_json": {
                "layout": [{"widgetId": "w1", "x": 0, "y": 0, "w": 8, "h": 5}],
                "widgets": [
                    {
                        "id": "w1",
                        "type": "sankey",
                        "datasource": {
                            "key": "money_flow",
                            "dimensions": ["source", "target"],
                            "metrics": ["amount"],
                            "filters": {"exclude_internal": True},
                        },
                    }
                ],
            },
        },
    )

    assert resp.status_code == 200
    dataset = resp.json()["resolved_widgets"][0]["dataset"]
    flows = {(row["source"], row["target"]): row["amount"] for row in dataset}

    # income -> hub, hub -> expense, hub -> retained (the surplus that stayed put)
    assert flows[("Salaris", "Income")] == 2500.0
    assert flows[("Income", "Boodschappen")] == 120.0
    # 2380 confirms the internal transfer (-80) was excluded from the expense side.
    #
    # THE NODE IS `Retained`, NOT `Savings`, SINCE 2 SEPTEMBER. Savings now carries the MEASURED
    # transfers to the reader's own savings accounts — the row the sheet draws with the transfer
    # swatch and her footnote about transfers — and what is left over after spending and
    # transferring is a different fact under its own name. The internal transfer in this fixture
    # has no matched counterpart on a savings-kind account, so nothing is measured and the whole
    # surplus is retained.
    assert flows[("Income", "Retained")] == 2380.0
    assert ("Income", "Savings") not in flows

    # balanced: total into the hub equals total out of it
    into_hub = sum(v for (_s, t), v in flows.items() if t == "Income")
    out_of_hub = sum(v for (s, _t), v in flows.items() if s == "Income")
    assert round(into_hub, 2) == round(out_of_hub, 2)

    # acyclic: only the hub is both a source and a target (no node on both sides)
    sources = {s for s, _t in flows}
    targets = {t for _s, t in flows}
    assert (sources & targets) == {"Income"}


async def _money_flow_rows(client: AsyncClient, from_date: date, to_date: date) -> list[dict]:
    resp = await client.post(
        "/api/v1/reports/preview",
        json={
            "from_date": from_date.isoformat(),
            "to_date": to_date.isoformat(),
            "config_json": {
                "layout": [{"widgetId": "w1", "x": 0, "y": 0, "w": 8, "h": 5}],
                "widgets": [
                    {
                        "id": "w1",
                        "type": "sankey",
                        "datasource": {
                            "key": "money_flow",
                            "dimensions": ["source", "target"],
                            "metrics": ["amount"],
                            "filters": {"exclude_internal": True},
                        },
                    }
                ],
            },
        },
    )
    assert resp.status_code == 200
    return resp.json()["resolved_widgets"][0]["dataset"]


@pytest.mark.asyncio
async def test_preview_template_money_flow_balances_a_deficit_with_a_drawdown(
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
            _txn(txn_id="mfd1", account_id=account.id, booking_date=date(2026, 1, 10),
                 amount=1000.0, category_id="cat_salary", counterparty_name="Employer"),
            _txn(txn_id="mfd2", account_id=account.id, booking_date=date(2026, 1, 11),
                 amount=-1500.0, category_id="cat_groceries", counterparty_name="Albert Heijn"),
        ]
    )
    await db_session.commit()

    flows = await _money_flow_rows(client, date(2026, 1, 1), date(2026, 1, 31))
    # income (1000) < expense (1500): a Drawdown funds the 500 gap so the hub balances.
    assert {"source": "Drawdown", "target": "Income", "amount": 500.0} in flows
    into_hub = sum(r["amount"] for r in flows if r["target"] == "Income")
    out_of_hub = sum(r["amount"] for r in flows if r["source"] == "Income")
    assert round(into_hub, 2) == round(out_of_hub, 2)


@pytest.mark.asyncio
async def test_preview_template_money_flow_names_each_category_end_by_its_id(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#1782. The sheet names a curated category by `categoryNames.<id>`, and a flow row carried
    only the stored name, so a Dutch flow printed `Groceries`. The end of a row that is a category
    carries its id beside it (`source_category_id` / `target_category_id`); an unfiled share
    carries `cat_uncategorized`, as the grouped datasets do; the planner's own nodes carry none."""

    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)

    last_month_end = today_local().replace(day=1) - timedelta(days=1)
    start = last_month_end.replace(day=1)
    account = await _seed_account(db_session)
    db_session.add_all(
        [
            _txn(txn_id="mfi1", account_id=account.id, booking_date=start + timedelta(days=4),
                 amount=1000.0, category_id="cat_salary", counterparty_name="Employer"),
            _txn(txn_id="mfi2", account_id=account.id, booking_date=start + timedelta(days=5),
                 amount=-1200.0, category_id="cat_groceries", counterparty_name="Albert Heijn"),
            _txn(txn_id="mfi3", account_id=account.id, booking_date=start + timedelta(days=6),
                 amount=-300.0, category_id=None, counterparty_name="Unknown shop"),
        ]
    )
    await db_session.commit()
    names = dict((await db_session.execute(select(Category.id, Category.name))).tuples().all())

    flows = await _money_flow_rows(client, start, last_month_end)
    salary = next(r for r in flows if r["source"] == names["cat_salary"])
    groceries = next(r for r in flows if r["target"] == names["cat_groceries"])
    unfiled = next(r for r in flows if r["target"] == "Uncategorized")
    drawdown = next(r for r in flows if r["source"] == "Drawdown")
    assert salary["source_category_id"] == "cat_salary"
    assert "target_category_id" not in salary, "the hub is the planner's, not a category"
    assert groceries["target_category_id"] == "cat_groceries"
    assert "source_category_id" not in groceries
    assert unfiled["target_category_id"] == "cat_uncategorized"
    assert "source_category_id" not in drawdown and "target_category_id" not in drawdown


@pytest.mark.asyncio
@pytest.mark.parametrize("datasource_key", ["profit_loss", "cashflow_statement"])
async def test_preview_template_statement_lines_carry_their_category_id(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    datasource_key: str,
) -> None:
    """#1782. A profit and loss or cash flow statement lists categories as lines, and a line
    carried only the stored name, so the sheet, the appendix and the workbook printed `Groceries`
    on a Dutch report. A line that is a category carries its id beside its name
    (`label_category_id`); an unfiled line `cat_uncategorized`; the planner's totals none."""

    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)

    last_month_end = today_local().replace(day=1) - timedelta(days=1)
    start = last_month_end.replace(day=1)
    account = await _seed_account(db_session)
    db_session.add_all(
        [
            _txn(txn_id="sli1", account_id=account.id, booking_date=start + timedelta(days=4),
                 amount=1000.0, category_id="cat_salary", counterparty_name="Employer"),
            _txn(txn_id="sli2", account_id=account.id, booking_date=start + timedelta(days=5),
                 amount=-400.0, category_id="cat_groceries", counterparty_name="Albert Heijn"),
            _txn(txn_id="sli3", account_id=account.id, booking_date=start + timedelta(days=6),
                 amount=-50.0, category_id=None, counterparty_name="Unknown shop"),
        ]
    )
    await db_session.commit()
    names = dict((await db_session.execute(select(Category.id, Category.name))).tuples().all())

    resp = await client.post(
        "/api/v1/reports/preview",
        json={
            "from_date": start.isoformat(),
            "to_date": last_month_end.isoformat(),
            "config_json": {
                "layout": [{"widgetId": "w1", "x": 0, "y": 0, "w": 12, "h": 5}],
                "widgets": [
                    {
                        "id": "w1",
                        "type": "statement",
                        "datasource": {
                            "key": datasource_key,
                            "dimensions": ["line"],
                            "metrics": ["amount"],
                            "filters": {"compare_to": "none"},
                        },
                    }
                ],
            },
        },
    )
    assert resp.status_code == 200
    rows = resp.json()["resolved_widgets"][0]["dataset"]
    by_label = {r["label"]: r for r in rows}
    assert by_label[names["cat_salary"]]["label_category_id"] == "cat_salary"
    assert by_label[names["cat_groceries"]]["label_category_id"] == "cat_groceries"
    assert by_label["Uncategorized"]["label_category_id"] == "cat_uncategorized"
    assert all("label_category_id" not in r for r in rows if r["kind"] == "total")


@pytest.mark.asyncio
async def test_preview_template_money_flow_avoids_label_collisions(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)

    # A category literally named "Income" must not collide with the hub label and
    # form a self-loop / cycle that crashes the Sankey.
    db_session.add(Category(id="cat_named_income", name="Income", monthly_budget=0.0))
    account = await _seed_account(db_session)
    db_session.add_all(
        [
            _txn(txn_id="mfc1", account_id=account.id, booking_date=date(2026, 1, 10),
                 amount=2000.0, category_id="cat_named_income", counterparty_name="Side gig"),
            _txn(txn_id="mfc2", account_id=account.id, booking_date=date(2026, 1, 11),
                 amount=-500.0, category_id="cat_groceries", counterparty_name="Albert Heijn"),
        ]
    )
    await db_session.commit()

    flows = await _money_flow_rows(client, date(2026, 1, 1), date(2026, 1, 31))

    # A NODE IS ITS CATEGORY'S ID, OR THE PLANNER'S NAME (#1782). The planner used to pad the hub
    # to "Income " so the two names differed, and the sheet trims a name — so the category and the
    # hub were one node again there, and the category's flow was dropped as a self-loop. The id
    # tells them apart on both sides, and the hub keeps its own name.
    def node(row: dict, end: str) -> str:
        return row.get(f"{end}_category_id") or row[end]

    # no self-loops, and only the hub is on both sides (acyclic)
    assert all(node(r, "source") != node(r, "target") for r in flows)
    sources = {node(r, "source") for r in flows}
    targets = {node(r, "target") for r in flows}
    assert sources & targets == {"Income"}
    side_gig = next(r for r in flows if r.get("source_category_id") == "cat_named_income")
    assert side_gig["source"] == "Income"
    assert side_gig["target"] == "Income", "the hub carries its own name, unpadded"


@pytest.mark.asyncio
async def test_preview_template_money_flow_rolls_the_tail_up_instead_of_dropping_it(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The eight bands a money flow draws are not the whole story, and it says so in money.

    HELD BY NOTHING until now, and the reason is visible in the fixtures: every existing
    money_flow test seeds two or three categories, so `incomes[:limit]` / `expenses[:limit]`
    have never cut and the rollup branches beside them have never executed once. The strings
    "Other income" and "Other spending" appear nowhere in this repo outside the three lines
    that write them.

    THE INVARIANT. `top_merchants` cuts at 25 and its 26th merchant is simply gone. `money_flow`
    cuts at 8 and does the opposite: the tail rolls into a synthetic node, the hub still
    balances, and the diagram still accounts for every euro of the period. Delete the rollup and
    the picture stays plausible — eight bands, a hub, a savings leg — while quietly understating
    the household by whatever the ninth category onward was worth.

    SAVINGS IS THE SHARP EDGE: it is measured over the WHOLE population, not the shown slice, so
    a rollup that went missing would turn up as a savings figure that is too large by exactly the
    money that disappeared.
    """

    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)

    account = await _seed_account(db_session)
    # Ten in, ten out — enough that the datasource's own cut of eight per side has to fire.
    # The Category rows are mandatory, not decoration: the grouping resolves a name per id.
    incomes = [1000.0, 900.0, 800.0, 700.0, 600.0, 500.0, 400.0, 300.0, 200.0, 100.0]
    expenses = [700.0, 600.0, 500.0, 400.0, 300.0, 200.0, 150.0, 100.0, 100.0, 50.0]
    for i in range(10):
        db_session.add(
            Category(id=f"cat_mfr_inc_{i:02d}", name=f"Stream {i + 1:02d}", monthly_budget=0.0)
        )
        db_session.add(
            Category(id=f"cat_mfr_exp_{i:02d}", name=f"Outgo {i + 1:02d}", monthly_budget=0.0)
        )
    db_session.add_all(
        [
            _txn(
                txn_id=f"mfr_in_{i:02d}",
                account_id=account.id,
                booking_date=date(2026, 1, 5),
                amount=amount,
                category_id=f"cat_mfr_inc_{i:02d}",
                counterparty_name=f"Payer {i:02d}",
            )
            for i, amount in enumerate(incomes)
        ]
        + [
            _txn(
                txn_id=f"mfr_out_{i:02d}",
                account_id=account.id,
                booking_date=date(2026, 1, 6),
                amount=-amount,
                category_id=f"cat_mfr_exp_{i:02d}",
                counterparty_name=f"Payee {i:02d}",
            )
            for i, amount in enumerate(expenses)
        ]
    )
    await db_session.commit()

    flows = await _money_flow_rows(client, date(2026, 1, 1), date(2026, 1, 31))
    legs = {
        (str(row["source"]).strip(), str(row["target"]).strip()): float(row["amount"])
        for row in flows
    }

    # THE INSTRUMENT. If the cut did not fire, every assertion below holds for a reason that has
    # nothing to do with the rollup.
    named_income = [s for (s, t) in legs if t == "Income" and s not in {"Other income", "Drawdown"}]
    named_expense = [
        t
        for (s, t) in legs
        # `Retained` joined `Savings` and `Other spending` as a synthetic tail on 2 September: it
        # is not one of the eight named categories this cut is about.
        if s == "Income" and t not in {"Other spending", "Savings", "Retained"}
    ]
    assert len(named_income) == 8, f"the income side did not cut to eight: {sorted(named_income)}"
    assert len(named_expense) == 8, f"the expense side did not cut to eight: {sorted(named_expense)}"

    # The tail is not shown by name — that half is the cut doing its job.
    assert "Stream 09" not in {s for (s, _t) in legs}
    assert "Outgo 10" not in {t for (_s, t) in legs}

    # THE INVARIANT: its money is still on the diagram, under a name that says what it is.
    assert legs.get(("Other income", "Income")) == pytest.approx(300.0), (
        "the ninth and tenth income streams were cut and their money went with them"
    )
    assert legs.get(("Income", "Other spending")) == pytest.approx(150.0), (
        "the ninth and tenth spending categories were cut and their money went with them"
    )

    # NOTHING IS DROPPED, and the hub balances with the cut in force.
    into_hub = sum(value for (_s, target), value in legs.items() if target == "Income")
    out_of_hub = sum(value for (source, _t), value in legs.items() if source == "Income")
    assert into_hub == pytest.approx(5500.0), "every seeded euro of income must reach the diagram"
    assert out_of_hub == pytest.approx(into_hub), "the hub does not balance"

    # THE RESIDUAL IS MEASURED OVER THE WHOLE POPULATION, not the shown slice: 5500 − 3100 = 2400,
    # never 5200 − 2950 = 2250. A rollup that went missing surfaces here as a retained figure that
    # is too big by exactly the money that disappeared.
    #
    # ON `Retained` SINCE 2 SEPTEMBER. This assertion was on `Savings`, which was the residual
    # then; Savings now carries the measured transfers to the reader's own savings accounts, and
    # this fixture makes none. The claim — the rollup is counted, not dropped — is unchanged.
    assert legs.get(("Income", "Retained")) == pytest.approx(2400.0)

    # Still acyclic with the synthetic nodes present.
    assert {s for (s, _t) in legs} & {t for (_s, t) in legs} == {"Income"}


@pytest.mark.asyncio
async def test_preview_template_profit_loss_compares_to_previous_period(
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
            # current period: January 2026
            _txn(txn_id="pl_c1", account_id=account.id, booking_date=date(2026, 1, 10),
                 amount=2500.0, category_id="cat_salary", counterparty_name="Employer"),
            _txn(txn_id="pl_c2", account_id=account.id, booking_date=date(2026, 1, 11),
                 amount=-120.0, category_id="cat_groceries", counterparty_name="Albert Heijn"),
            # previous period: December 2025 (the equal-length window before January). The FIRST
            # row sits on the window's first day: a window that begins before the data is not
            # compared at all (her 26.3, since 13 September).
            _txn(txn_id="pl_p1", account_id=account.id, booking_date=date(2025, 12, 1),
                 amount=2000.0, category_id="cat_salary", counterparty_name="Employer"),
            _txn(txn_id="pl_p2", account_id=account.id, booking_date=date(2025, 12, 11),
                 amount=-100.0, category_id="cat_groceries", counterparty_name="Albert Heijn"),
        ]
    )
    await db_session.commit()

    resp = await client.post(
        "/api/v1/reports/preview",
        json={
            "from_date": date(2026, 1, 1).isoformat(),
            "to_date": date(2026, 1, 31).isoformat(),
            "config_json": {
                "layout": [{"widgetId": "w1", "x": 0, "y": 0, "w": 6, "h": 7}],
                "widgets": [
                    {
                        "id": "w1",
                        "type": "statement",
                        "datasource": {
                            "key": "profit_loss",
                            "dimensions": ["line"],
                            "metrics": ["amount", "previous", "delta_pct"],
                            "filters": {"exclude_internal": True, "compare_to": "previous_period"},
                        },
                    }
                ],
            },
        },
    )

    assert resp.status_code == 200
    dataset = resp.json()["resolved_widgets"][0]["dataset"]
    by_label = {row["label"]: row for row in dataset}

    salary = by_label["Salaris"]
    assert salary["group"] == "income"
    assert salary["amount"] == 2500.0
    assert salary["previous"] == 2000.0
    assert salary["delta_pct"] == 25.0

    groceries = by_label["Boodschappen"]
    assert groceries["group"] == "expense"
    assert groceries["amount"] == 120.0
    assert groceries["previous"] == 100.0
    assert groceries["delta_pct"] == 20.0

    net = by_label["Net result"]
    assert net["group"] == "result"
    assert net["amount"] == 2380.0
    assert net["previous"] == 1900.0


@pytest.mark.asyncio
async def test_preview_template_profit_loss_gross_splits_a_mixed_category(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)

    # A category with both spend and refunds must appear on BOTH sides (gross),
    # not net into one — so the refund can't masquerade as income.
    db_session.add(Category(id="cat_shop", name="Mixed Refund Test", monthly_budget=0.0))
    account = await _seed_account(db_session)
    db_session.add_all(
        [
            _txn(txn_id="pg1", account_id=account.id, booking_date=date(2026, 1, 10),
                 amount=2000.0, category_id="cat_salary", counterparty_name="Employer"),
            _txn(txn_id="pg2", account_id=account.id, booking_date=date(2026, 1, 11),
                 amount=-1000.0, category_id="cat_shop", counterparty_name="Webshop"),
            _txn(txn_id="pg3", account_id=account.id, booking_date=date(2026, 1, 20),
                 amount=300.0, category_id="cat_shop", counterparty_name="Webshop"),
        ]
    )
    await db_session.commit()

    resp = await client.post(
        "/api/v1/reports/preview",
        json={
            "from_date": date(2026, 1, 1).isoformat(),
            "to_date": date(2026, 1, 31).isoformat(),
            "config_json": {
                "layout": [{"widgetId": "w1", "x": 0, "y": 0, "w": 6, "h": 7}],
                "widgets": [
                    {
                        "id": "w1",
                        "type": "statement",
                        "datasource": {
                            "key": "profit_loss",
                            "dimensions": ["line"],
                            "metrics": ["amount", "previous", "delta_pct"],
                            "filters": {"exclude_internal": True, "compare_to": "none"},
                        },
                    }
                ],
            },
        },
    )

    assert resp.status_code == 200
    dataset = resp.json()["resolved_widgets"][0]["dataset"]
    income_lines = {r["label"]: r for r in dataset if r["group"] == "income" and r["kind"] == "line"}
    expense_lines = {r["label"]: r for r in dataset if r["group"] == "expense" and r["kind"] == "line"}

    # the mixed category shows its gross refund as income AND its gross spend as expense
    assert income_lines["Mixed Refund Test"]["amount"] == 300.0
    assert expense_lines["Mixed Refund Test"]["amount"] == 1000.0
    # salary is income only, never an expense line
    assert income_lines["Salaris"]["amount"] == 2000.0
    assert "Salaris" not in expense_lines

    totals = {r["group"]: r for r in dataset if r["kind"] == "total"}
    assert totals["income"]["amount"] == 2300.0
    assert totals["expense"]["amount"] == 1000.0
    assert totals["result"]["amount"] == 1300.0


@pytest.mark.asyncio
async def test_preview_template_profit_loss_nets_an_immaterial_refund(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)

    # A small refund (€20 against €1000 of spend) is immaterial, so the category
    # is netted into expenses (€980) rather than cluttering income with a €20 line.
    db_session.add(Category(id="cat_tiny", name="Tiny Refund Test", monthly_budget=0.0))
    account = await _seed_account(db_session)
    db_session.add_all(
        [
            _txn(txn_id="pt1", account_id=account.id, booking_date=date(2026, 1, 10),
                 amount=2000.0, category_id="cat_salary", counterparty_name="Employer"),
            _txn(txn_id="pt2", account_id=account.id, booking_date=date(2026, 1, 11),
                 amount=-1000.0, category_id="cat_tiny", counterparty_name="Webshop"),
            _txn(txn_id="pt3", account_id=account.id, booking_date=date(2026, 1, 20),
                 amount=20.0, category_id="cat_tiny", counterparty_name="Webshop"),
        ]
    )
    await db_session.commit()

    resp = await client.post(
        "/api/v1/reports/preview",
        json={
            "from_date": date(2026, 1, 1).isoformat(),
            "to_date": date(2026, 1, 31).isoformat(),
            "config_json": {
                "layout": [{"widgetId": "w1", "x": 0, "y": 0, "w": 6, "h": 7}],
                "widgets": [
                    {
                        "id": "w1",
                        "type": "statement",
                        "datasource": {
                            "key": "profit_loss",
                            "dimensions": ["line"],
                            "metrics": ["amount", "previous", "delta_pct"],
                            "filters": {"exclude_internal": True, "compare_to": "none"},
                        },
                    }
                ],
            },
        },
    )

    assert resp.status_code == 200
    dataset = resp.json()["resolved_widgets"][0]["dataset"]
    income_lines = {r["label"] for r in dataset if r["group"] == "income" and r["kind"] == "line"}
    expense_lines = {r["label"]: r for r in dataset if r["group"] == "expense" and r["kind"] == "line"}

    assert "Tiny Refund Test" not in income_lines  # not split out as income
    assert expense_lines["Tiny Refund Test"]["amount"] == 980.0  # netted into expenses
    totals = {r["group"]: r for r in dataset if r["kind"] == "total"}
    assert totals["result"]["amount"] == 1020.0


@pytest.mark.asyncio
async def test_preview_template_cashflow_statement_classifies_and_signs(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)

    db_session.add(Category(id="cat_mortgage", name="Hypotheek", monthly_budget=0.0))
    account = await _seed_account(db_session)
    db_session.add_all(
        [
            _txn(txn_id="cf1", account_id=account.id, booking_date=date(2026, 1, 10),
                 amount=2500.0, category_id="cat_salary", counterparty_name="Employer"),
            _txn(txn_id="cf2", account_id=account.id, booking_date=date(2026, 1, 11),
                 amount=-120.0, category_id="cat_groceries", counterparty_name="Albert Heijn"),
            _txn(txn_id="cf3", account_id=account.id, booking_date=date(2026, 1, 12),
                 amount=-800.0, category_id="cat_mortgage", counterparty_name="Bank"),
        ]
    )
    await db_session.commit()

    resp = await client.post(
        "/api/v1/reports/preview",
        json={
            "from_date": date(2026, 1, 1).isoformat(),
            "to_date": date(2026, 1, 31).isoformat(),
            "config_json": {
                "layout": [{"widgetId": "w1", "x": 0, "y": 0, "w": 6, "h": 7}],
                "widgets": [
                    {
                        "id": "w1",
                        "type": "statement",
                        "datasource": {
                            "key": "cashflow_statement",
                            "dimensions": ["line"],
                            "metrics": ["amount", "previous", "delta_pct"],
                            "filters": {"exclude_internal": True, "compare_to": "none"},
                        },
                    }
                ],
            },
        },
    )

    assert resp.status_code == 200
    dataset = resp.json()["resolved_widgets"][0]["dataset"]
    by_label = {row["label"]: row for row in dataset}

    # operating: salary inflow (+), groceries outflow (−), both signed
    assert by_label["Salaris"]["group"] == "operating"
    assert by_label["Salaris"]["amount"] == 2500.0
    assert by_label["Salaris"]["signed"] is True
    assert by_label["Boodschappen"]["amount"] == -120.0
    # the mortgage is classified as a financing activity, not operating
    assert by_label["Hypotheek"]["group"] == "financing"
    assert by_label["Hypotheek"]["amount"] == -800.0

    by_group_total = {row["group"]: row for row in dataset if row["kind"] == "total"}
    assert by_group_total["operating"]["amount"] == 2380.0
    assert by_group_total["financing"]["amount"] == -800.0
    assert by_group_total["result"]["amount"] == 1580.0


@pytest.mark.asyncio
async def test_preview_template_cashflow_statement_reconciles_a_prior_only_section(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)

    db_session.add(Category(id="cat_mortgage", name="Hypotheek", monthly_budget=0.0))
    account = await _seed_account(db_session)
    db_session.add_all(
        [
            # current period (February): operating only
            _txn(txn_id="cfp1", account_id=account.id, booking_date=date(2026, 2, 10),
                 amount=2000.0, category_id="cat_salary", counterparty_name="Employer"),
            _txn(txn_id="cfp2", account_id=account.id, booking_date=date(2026, 2, 11),
                 amount=-300.0, category_id="cat_groceries", counterparty_name="Albert Heijn"),
            # previous period (January): operating + a financing flow that stops this period. The
            # first row sits on the previous calendar month's first day (1 January for February,
            # #2752): a window that begins before the data is not compared (her 26.3).
            _txn(txn_id="cfp3", account_id=account.id, booking_date=date(2026, 1, 1),
                 amount=2000.0, category_id="cat_salary", counterparty_name="Employer"),
            _txn(txn_id="cfp4", account_id=account.id, booking_date=date(2026, 1, 12),
                 amount=-800.0, category_id="cat_mortgage", counterparty_name="Bank"),
        ]
    )
    await db_session.commit()

    resp = await client.post(
        "/api/v1/reports/preview",
        json={
            "from_date": date(2026, 2, 1).isoformat(),
            "to_date": date(2026, 2, 28).isoformat(),
            "config_json": {
                "layout": [{"widgetId": "w1", "x": 0, "y": 0, "w": 6, "h": 7}],
                "widgets": [
                    {
                        "id": "w1",
                        "type": "statement",
                        "datasource": {
                            "key": "cashflow_statement",
                            "dimensions": ["line"],
                            "metrics": ["amount", "previous", "delta_pct"],
                            "filters": {"exclude_internal": True, "compare_to": "previous_period"},
                        },
                    }
                ],
            },
        },
    )

    assert resp.status_code == 200
    dataset = resp.json()["resolved_widgets"][0]["dataset"]
    totals = {row["group"]: row for row in dataset if row["kind"] == "total"}

    # the financing section had no current activity but moved last period: it is
    # still shown (0 now, −800 prev) so the previous column reconciles.
    assert totals["financing"]["amount"] == 0.0
    assert totals["financing"]["previous"] == -800.0
    # net cash flow previous foots to the visible section subtotals' previous
    assert totals["result"]["previous"] == totals["operating"]["previous"] + totals["financing"]["previous"]
    assert totals["result"]["previous"] == 1200.0


@pytest.mark.asyncio
async def test_preview_template_balance_statement_classifies_assets_and_liabilities(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)

    db_session.add_all(
        [
            Account(id="acc_cash", iban="NL00TEST0000000801", name="Checking",
                    balance=1000.0, currency="EUR", is_active=True),
            Account(id="acc_sav", iban="NL00TEST0000000802", name="Savings",
                    balance=5000.0, currency="EUR", is_active=True, manual_account_kind="savings"),
            ManualAsset(id="ma_house", name="House", kind="property",
                        current_value=200000.0, currency="EUR", is_active=True),
            ManualAsset(id="ma_mortgage", name="Mortgage", kind="mortgage",
                        current_value=150000.0, currency="EUR", is_active=True),
        ]
    )
    await db_session.commit()

    resp = await client.post(
        "/api/v1/reports/preview",
        json={
            # The running month: its statement is today's (RPT-6, #2825).
            "from_date": today_local().replace(day=1).isoformat(),
            "to_date": today_local().isoformat(),
            "config_json": {
                "layout": [{"widgetId": "w1", "x": 0, "y": 0, "w": 6, "h": 7}],
                "widgets": [
                    {
                        "id": "w1",
                        "type": "statement",
                        "datasource": {"key": "balance_statement", "dimensions": ["line"], "metrics": ["amount"], "filters": {}},
                    }
                ],
            },
        },
    )

    assert resp.status_code == 200
    dataset = resp.json()["resolved_widgets"][0]["dataset"]
    by_label = {row["label"]: row for row in dataset}

    assert by_label["Cash & bank"]["amount"] == 1000.0
    assert by_label["Savings"]["amount"] == 5000.0
    assert by_label["Property"]["group"] == "asset"
    assert by_label["Property"]["amount"] == 200000.0
    assert by_label["Mortgage"]["group"] == "liability"
    assert by_label["Mortgage"]["amount"] == 150000.0
    assert by_label["Total assets"]["amount"] == 206000.0
    assert by_label["Total liabilities"]["amount"] == 150000.0
    assert by_label["Net worth"]["amount"] == 56000.0


@pytest.mark.asyncio
async def test_preview_template_formula_computes_savings_rate(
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
            _txn(txn_id="f1", account_id=account.id, booking_date=date(2026, 1, 10),
                 amount=2000.0, category_id="cat_salary", counterparty_name="Employer"),
            _txn(txn_id="f2", account_id=account.id, booking_date=date(2026, 1, 11),
                 amount=-500.0, category_id="cat_groceries", counterparty_name="Albert Heijn"),
        ]
    )
    await db_session.commit()

    resp = await client.post(
        "/api/v1/reports/preview",
        json={
            "from_date": date(2026, 1, 1).isoformat(),
            "to_date": date(2026, 1, 31).isoformat(),
            "config_json": {
                "layout": [{"widgetId": "w1", "x": 0, "y": 0, "w": 3, "h": 3}],
                "widgets": [
                    {
                        "id": "w1",
                        "type": "custom_kpi",
                        "datasource": {
                            "key": "formula",
                            "dimensions": ["line"],
                            "metrics": ["value"],
                            "filters": {"formula": "(income - expense) / income * 100", "label": "Savings rate"},
                        },
                        "style": {"format": "percent"},
                    }
                ],
            },
        },
    )

    assert resp.status_code == 200
    row = resp.json()["resolved_widgets"][0]["dataset"][0]
    # 2000 in and 500 out keeps 1500 of 2000: a savings rate of 75 percent.
    assert row["value"] == 75.0
    assert row["label"] == "Savings rate"


@pytest.mark.asyncio
async def test_export_report_pdf_archives_generated_document(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    async def _mock_generate_report_pdf_bytes(*, body):
        assert body.file_name == "Board Pack"
        return b"%PDF-1.4\nmock-pdf"

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)
    monkeypatch.setattr(
        "app.api.v1.endpoints.reports.generate_report_pdf_bytes",
        _mock_generate_report_pdf_bytes,
    )

    user = AuthUser(username="report_export_owner", password_hash="dummy_hash")
    db_session.add(user)
    await db_session.commit()

    resp = await client.post(
        "/api/v1/reports/export",
        json={
            "report_html": "<div id='report-builder-print-target'>Export content</div>",
            "stylesheet_hrefs": [],
            "inline_style_blocks": [],
            "file_name": "Board Pack",
            "export_profile": "comfortable",
        },
    )

    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("application/pdf")
    assert resp.content.startswith(b"%PDF-1.4")

    archived = (
        await db_session.execute(
            select(ReportArchive).where(ReportArchive.user_id == user.id)
        )
    ).scalar_one()
    assert archived.filename.endswith(".pdf")


@pytest.mark.asyncio
async def test_share_report_pdf_sends_email_and_archives_document(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    async def _mock_generate_report_pdf_bytes(*, body):
        assert body.recipient_email == "board@example.com"
        return b"%PDF-1.4\nmock-share-pdf"

    captured: dict[str, str] = {}

    async def _mock_send_report_email(**kwargs):
        captured["recipient"] = kwargs["recipient_email"]
        captured["report_name"] = kwargs["report_name"]
        return SimpleNamespace(provider="mock-local", mocked=True)

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)
    monkeypatch.setattr(
        "app.api.v1.endpoints.reports.generate_report_pdf_bytes",
        _mock_generate_report_pdf_bytes,
    )
    monkeypatch.setattr(
        "app.api.v1.endpoints.reports.send_report_email",
        _mock_send_report_email,
    )

    user = AuthUser(username="report_share_owner", password_hash="dummy_hash")
    db_session.add(user)
    await db_session.commit()

    resp = await client.post(
        "/api/v1/reports/share",
        json={
            "recipient_email": "board@example.com",
            "message": "Please review before Monday.",
            "report_html": "<div id='report-builder-print-target'>Share content</div>",
            "stylesheet_hrefs": [],
            "inline_style_blocks": [],
            "file_name": "Board Pack",
            "export_profile": "standard",
        },
    )

    assert resp.status_code == 200
    payload = resp.json()
    assert payload["sent"] is True
    assert payload["provider"] == "mock-local"
    assert payload["mocked_delivery"] is True
    assert captured == {
        "recipient": "board@example.com",
        "report_name": "Board Pack",
    }

    archived = (
        await db_session.execute(
            select(ReportArchive).where(ReportArchive.user_id == user.id)
        )
    ).scalar_one()
    assert archived.filename.endswith(".pdf")


@pytest.mark.asyncio
async def test_preview_template_net_worth_history_returns_snapshot_data(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)

    db_session.add_all(
        [
            NetWorthSnapshot(snapshot_date=date(2026, 1, 31), total_balance=10_000.0),
            NetWorthSnapshot(snapshot_date=date(2026, 2, 28), total_balance=10_450.0),
        ]
    )
    await db_session.commit()

    resp = await client.post(
        "/api/v1/reports/preview",
        json={
            "from_date": date(2026, 1, 1).isoformat(),
            "to_date": date(2026, 2, 28).isoformat(),
            "locale": "nl",
            "runtime_filters": {},
            "config_json": {
                "layout": [{"widgetId": "w1", "x": 0, "y": 0, "w": 6, "h": 4}],
                "widgets": [
                    {
                        "id": "w1",
                        "type": "area",
                        "datasource": {
                            "key": "net_worth_history",
                            "dimensions": ["month"],
                            "metrics": ["net_worth", "snapshot_count"],
                            "filters": {},
                        },
                    }
                ],
            },
        },
    )

    assert resp.status_code == 200
    payload = resp.json()
    assert payload["warnings"] == []

    dataset = payload["resolved_widgets"][0]["dataset"]
    jan = next(row for row in dataset if row["month"] == "2026-01")
    feb = next(row for row in dataset if row["month"] == "2026-02")

    assert jan["net_worth"] == 10000.0
    assert feb["net_worth"] == 10450.0
    assert jan["snapshot_count"] == 1
    assert feb["snapshot_count"] == 1


@pytest.mark.asyncio
async def test_preview_template_net_worth_history_uses_latest_snapshot_per_month(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)

    db_session.add_all(
        [
            NetWorthSnapshot(snapshot_date=date(2026, 1, 12), total_balance=9_500.0),
            NetWorthSnapshot(snapshot_date=date(2026, 1, 31), total_balance=10_250.0),
        ]
    )
    await db_session.commit()

    resp = await client.post(
        "/api/v1/reports/preview",
        json={
            "from_date": date(2026, 1, 1).isoformat(),
            "to_date": date(2026, 1, 31).isoformat(),
            "locale": "nl",
            "runtime_filters": {},
            "config_json": {
                "layout": [{"widgetId": "w1", "x": 0, "y": 0, "w": 6, "h": 4}],
                "widgets": [
                    {
                        "id": "w1",
                        "type": "area",
                        "datasource": {
                            "key": "net_worth_history",
                            "dimensions": ["month"],
                            "metrics": ["net_worth", "assets", "snapshot_count"],
                            "filters": {},
                        },
                    }
                ],
            },
        },
    )

    assert resp.status_code == 200
    payload = resp.json()
    dataset = payload["resolved_widgets"][0]["dataset"]
    assert payload["warnings"] == []
    # NO `assets` KEY, and this expectation used to carry one — holding 10250.0, byte-identical to
    # `net_worth`, because that is all it ever was. The snapshot stores a single value column, so
    # there was never an asset figure to report; the test recorded the fabrication rather than
    # catching it. `assets` and `liabilities` are withdrawn (#643): a widget that still names them
    # keeps working and draws the one figure that is real, instead of taking the whole report down
    # with a 422.
    # A stored month, so nothing in it is calculated and no leg is unknown (#2008).
    assert dataset == [
        {
            "month": "2026-01",
            "net_worth": 10250.0,
            "snapshot_count": 2,
            "computed": False,
            "unknown_legs": [],
        }
    ]


# January is the month we are in, so its plan stands without a row: a recorded past month without its
# envelope row assigns 0 (#2260).
@time_machine.travel("2026-01-31 12:00:00", tick=False)
@pytest.mark.asyncio
async def test_preview_template_budget_vs_actual_envelope_returns_budget_actual_variance(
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
            _txn(
                txn_id="txn_budget_1",
                account_id=account.id,
                booking_date=date(2026, 1, 4),
                amount=-120.0,
                category_id="cat_groceries",
                counterparty_name="Albert Heijn",
            ),
            _txn(
                txn_id="txn_budget_2",
                account_id=account.id,
                booking_date=date(2026, 1, 8),
                amount=-80.0,
                category_id="cat_groceries",
                counterparty_name="Lidl",
            ),
        ]
    )
    await db_session.commit()

    resp = await client.post(
        "/api/v1/reports/preview",
        json={
            "from_date": date(2026, 1, 1).isoformat(),
            "to_date": date(2026, 1, 31).isoformat(),
            "locale": "nl",
            "runtime_filters": {"exclude_internal": True},
            "config_json": {
                "layout": [{"widgetId": "w1", "x": 0, "y": 0, "w": 6, "h": 4}],
                "widgets": [
                    {
                        "id": "w1",
                        "type": "bar",
                        "datasource": {
                            "key": "budget_vs_actual_envelope",
                            "dimensions": ["month", "category"],
                            "metrics": ["budget", "actual", "variance", "utilization_pct"],
                            "filters": {},
                        },
                    }
                ],
            },
        },
    )

    assert resp.status_code == 200
    payload = resp.json()
    assert payload["warnings"] == []

    row = next(
        item
        for item in payload["resolved_widgets"][0]["dataset"]
        if item["month"] == "2026-01" and item["category"] == "Boodschappen"
    )
    assert row["budget"] == 400.0
    assert row["actual"] == 200.0
    assert row["variance"] == 200.0
    assert row["utilization_pct"] == 50.0


@pytest.mark.asyncio
async def test_budget_vs_actual_envelope_uses_envelope_effective_budget(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """D3: the budget reflects the ENVELOPE effective budget (carry-over + allocation), matching
    the dashboard + alerts — not the raw monthly_budget."""
    from app.models.budget_envelope import BudgetEnvelope

    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)

    account = await _seed_account(db_session)
    # cat_groceries seeds monthly_budget=400. A Jan envelope with €50 carried over → effective 450.
    # THE 50 IS CARRIED IN FROM DECEMBER (#1335): the budget reads the opening the board derives,
    # so it has a month behind it rather than being written into the stored column alone.
    db_session.add(
        BudgetEnvelope(
            id="env_d3_dec",
            month_key="2025-12",
            category_id="cat_groceries",
            opening_balance=0.0,
            budgeted_amount=50.0,
            spent_amount=0.0,
            status="closed",
        )
    )
    db_session.add(
        BudgetEnvelope(
            id="env_d3_jan",
            month_key="2026-01",
            category_id="cat_groceries",
            opening_balance=50.0,
            budgeted_amount=400.0,
            spent_amount=0.0,
            status="open",
        )
    )
    db_session.add(
        _txn(
            txn_id="txn_d3",
            account_id=account.id,
            booking_date=date(2026, 1, 5),
            amount=-120.0,
            category_id="cat_groceries",
            counterparty_name="Albert Heijn",
        )
    )
    await db_session.commit()

    resp = await client.post(
        "/api/v1/reports/preview",
        json={
            "from_date": date(2026, 1, 1).isoformat(),
            "to_date": date(2026, 1, 31).isoformat(),
            "locale": "nl",
            "runtime_filters": {"exclude_internal": True},
            "config_json": {
                "layout": [{"widgetId": "w1", "x": 0, "y": 0, "w": 6, "h": 4}],
                "widgets": [
                    {
                        "id": "w1",
                        "type": "bar",
                        "datasource": {
                            "key": "budget_vs_actual_envelope",
                            "dimensions": ["month", "category"],
                            "metrics": ["budget", "actual", "variance"],
                            "filters": {},
                        },
                    }
                ],
            },
        },
    )
    assert resp.status_code == 200
    row = next(
        item
        for item in resp.json()["resolved_widgets"][0]["dataset"]
        if item["month"] == "2026-01" and item["category"] == "Boodschappen"
    )
    assert row["budget"] == 450.0  # envelope effective (50 carry-over + 400 allocation), not raw 400
    assert row["actual"] == 120.0
    assert row["variance"] == 330.0


@pytest.mark.asyncio
async def test_preview_template_investment_value_history_returns_time_series(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)

    investment = await _seed_investment(db_session)
    db_session.add_all(
        [
            InvestmentSnapshot(
                id="inv_snap_1",
                investment_id=investment.id,
                snapshot_date=date(2026, 1, 15),
                value_eur=5_000.0,
            ),
            InvestmentSnapshot(
                id="inv_snap_2",
                investment_id=investment.id,
                snapshot_date=date(2026, 2, 15),
                value_eur=5_150.0,
            ),
        ]
    )
    await db_session.commit()

    resp = await client.post(
        "/api/v1/reports/preview",
        json={
            "from_date": date(2026, 1, 1).isoformat(),
            "to_date": date(2026, 2, 28).isoformat(),
            "locale": "nl",
            "runtime_filters": {},
            "config_json": {
                "layout": [{"widgetId": "w1", "x": 0, "y": 0, "w": 6, "h": 4}],
                "widgets": [
                    {
                        "id": "w1",
                        "type": "line",
                        "datasource": {
                            "key": "investment_value_history",
                            "dimensions": ["month", "investment"],
                            "metrics": ["value_eur", "position_count"],
                            "filters": {},
                        },
                    }
                ],
            },
        },
    )

    assert resp.status_code == 200
    payload = resp.json()
    assert payload["warnings"] == []

    dataset = payload["resolved_widgets"][0]["dataset"]
    jan = next(row for row in dataset if row["month"] == "2026-01")
    feb = next(row for row in dataset if row["month"] == "2026-02")

    assert jan["investment"] == "World ETF"
    assert jan["value_eur"] == 5000.0
    assert jan["position_count"] == 1

    assert feb["investment"] == "World ETF"
    assert feb["value_eur"] == 5150.0
    assert feb["position_count"] == 1


@pytest.mark.asyncio
async def test_preview_template_cashflow_by_account_returns_grouped_rows(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)

    account_a = await _seed_account(
        db_session,
        account_id="acc_a",
        account_name="Main account",
        account_iban="NL91TEST0000000001",
    )
    account_b = await _seed_account(
        db_session,
        account_id="acc_b",
        account_name="Savings account",
        account_iban="NL91TEST0000000002",
    )

    db_session.add_all(
        [
            _txn(
                txn_id="txn_acc_1",
                account_id=account_a.id,
                booking_date=date(2026, 1, 5),
                amount=100.0,
                category_id="cat_income_other",
                counterparty_name="Employer",
            ),
            _txn(
                txn_id="txn_acc_2",
                account_id=account_a.id,
                booking_date=date(2026, 1, 8),
                amount=-40.0,
                category_id="cat_groceries",
                counterparty_name="Albert Heijn",
            ),
            _txn(
                txn_id="txn_acc_3",
                account_id=account_b.id,
                booking_date=date(2026, 1, 9),
                amount=-20.0,
                category_id="cat_transport",
                counterparty_name="NS",
            ),
        ]
    )
    await db_session.commit()

    resp = await client.post(
        "/api/v1/reports/preview",
        json={
            "from_date": date(2026, 1, 1).isoformat(),
            "to_date": date(2026, 1, 31).isoformat(),
            "locale": "nl",
            "runtime_filters": {"exclude_internal": True},
            "config_json": {
                "layout": [{"widgetId": "w1", "x": 0, "y": 0, "w": 6, "h": 4}],
                "widgets": [
                    {
                        "id": "w1",
                        "type": "bar",
                        "datasource": {
                            "key": "cashflow_by_account",
                            "dimensions": ["month", "account"],
                            "metrics": ["income", "expense", "net", "transaction_count"],
                            "filters": {},
                        },
                    }
                ],
            },
        },
    )

    assert resp.status_code == 200
    payload = resp.json()
    assert payload["warnings"] == []

    dataset = payload["resolved_widgets"][0]["dataset"]
    by_key = {(row["month"], row["account"]): row for row in dataset}

    main = by_key[("2026-01", "Main account")]
    savings = by_key[("2026-01", "Savings account")]

    assert main["income"] == 100.0
    assert main["expense"] == 40.0
    assert main["net"] == 60.0
    assert main["transaction_count"] == 2

    assert savings["income"] == 0.0
    assert savings["expense"] == 20.0
    assert savings["net"] == -20.0
    assert savings["transaction_count"] == 1


@pytest.mark.asyncio
async def test_preview_template_top_categories_by_spend_respects_row_limit(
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
            _txn(
                txn_id="txn_cat_1",
                account_id=account.id,
                booking_date=date(2026, 1, 5),
                amount=-300.0,
                category_id="cat_fixed_costs",
                counterparty_name="Landlord",
            ),
            _txn(
                txn_id="txn_cat_2",
                account_id=account.id,
                booking_date=date(2026, 1, 7),
                amount=-200.0,
                category_id="cat_groceries",
                counterparty_name="Albert Heijn",
            ),
            _txn(
                txn_id="txn_cat_3",
                account_id=account.id,
                booking_date=date(2026, 1, 8),
                amount=-100.0,
                category_id="cat_transport",
                counterparty_name="NS",
            ),
        ]
    )
    await db_session.commit()

    resp = await client.post(
        "/api/v1/reports/preview",
        json={
            "from_date": date(2026, 1, 1).isoformat(),
            "to_date": date(2026, 1, 31).isoformat(),
            "locale": "nl",
            "runtime_filters": {},
            "config_json": {
                "layout": [{"widgetId": "w1", "x": 0, "y": 0, "w": 6, "h": 4}],
                "widgets": [
                    {
                        "id": "w1",
                        "type": "table",
                        "datasource": {
                            "key": "top_categories_by_spend",
                            "dimensions": ["category"],
                            "metrics": ["expense", "transaction_count"],
                            "filters": {"limit": 2},
                        },
                    }
                ],
            },
        },
    )

    assert resp.status_code == 200
    payload = resp.json()
    assert payload["warnings"] == []

    dataset = payload["resolved_widgets"][0]["dataset"]
    assert len(dataset) == 2
    assert dataset[0]["category"] == "Vaste Lasten"
    assert dataset[0]["expense"] == 300.0
    assert dataset[1]["category"] == "Boodschappen"
    assert dataset[1]["expense"] == 200.0


@pytest.mark.asyncio
async def test_report_templates_crud_lists_and_versions(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)

    user = AuthUser(username="report_templates_owner", password_hash="dummy_hash")
    db_session.add(user)
    await db_session.commit()

    create_resp = await client.post(
        "/api/v1/reports/templates",
        json={
            "name": "Persisted cashflow",
            "description": "Saved from builder",
            "category": "builder",
            "config_json": _VALID_CONFIG,
        },
    )
    assert create_resp.status_code == 201
    created = create_resp.json()
    template_id = created["id"]
    assert created["name"] == "Persisted cashflow"

    list_resp = await client.get("/api/v1/reports/templates")
    assert list_resp.status_code == 200
    ids = {item["id"] for item in list_resp.json()}
    assert template_id in ids

    versions_resp = await client.get(f"/api/v1/reports/templates/{template_id}/versions")
    assert versions_resp.status_code == 200
    versions = versions_resp.json()
    assert len(versions) == 1
    assert versions[0]["version_no"] == 1


def test_a_note_is_the_one_block_that_carries_no_datasource() -> None:
    """Her section 22, at the wire.

    THE TWO EASY WRONG WAYS, and the validator refuses both. A note with a fake datasource would be
    answered by the planner, stamped with a scope, and printed beside figures as though somebody had
    computed it — the exact thing the block must never look like. A note smuggled past the validator
    would reach a renderer that reads `datasource.key` on it.

    So: a note is accepted WITHOUT a source, refused WITH one, and its paragraph is bounded.
    """
    from app.services.report_templates import (
        NOTE_MAX_LENGTH,
        ReportTemplateValidationError,
        validate_template_config,
    )

    def config(widget: dict[str, Any]) -> dict[str, Any]:
        return {"layout": [{"widgetId": widget["id"], "x": 0, "y": 0, "w": 12, "h": 2}], "widgets": [widget]}

    accepted = validate_template_config(
        config({"id": "n1", "type": "note", "style": {"text": "De piek in juli is de premie."}})
    )
    stored = accepted["widgets"][0]
    assert stored["type"] == "note"
    assert "datasource" not in stored
    assert stored["style"]["text"] == "De piek in juli is de premie."

    with pytest.raises(ReportTemplateValidationError, match="must not carry a datasource"):
        validate_template_config(
            config(
                {
                    "id": "n1",
                    "type": "note",
                    "style": {"text": "x"},
                    "datasource": {"key": "cashflow_by_category", "dimensions": [], "metrics": []},
                }
            )
        )

    with pytest.raises(ReportTemplateValidationError, match="longer than"):
        validate_template_config(
            config({"id": "n1", "type": "note", "style": {"text": "x" * (NOTE_MAX_LENGTH + 1)}})
        )

    # One paragraph: her section 22 says a second one does not exist.
    with pytest.raises(ReportTemplateValidationError, match="single paragraph"):
        validate_template_config(
            config({"id": "n1", "type": "note", "style": {"text": "first\nsecond"}})
        )

    # And exactly at the bound it is still accepted — a limit nobody can reach is not a limit.
    validate_template_config(
        config({"id": "n1", "type": "note", "style": {"text": "x" * NOTE_MAX_LENGTH}})
    )


def test_a_page_assignment_is_accepted_and_a_block_lives_on_one_sheet() -> None:
    """Her section 21, at the wire.

    An assignment appears the moment a reader manages the pages, and the one thing it may not say is
    that a block is on two sheets: the page count, the footer's `n / total` and every block's place
    would then depend on which loop read it first.
    """
    from app.services.report_templates import (
        ReportTemplateValidationError,
        validate_template_config,
    )

    widgets = [
        {
            "id": f"w{n}",
            "type": "table",
            "datasource": {"key": "cashflow_by_category", "dimensions": [], "metrics": ["amount"]},
        }
        for n in (1, 2)
    ]
    layout = [{"widgetId": w["id"], "x": 0, "y": i * 5, "w": 12, "h": 5} for i, w in enumerate(widgets)]

    ok = validate_template_config(
        {"layout": layout, "widgets": widgets, "pages": [["w1"], [], ["w2"]]}
    )
    # The empty sheet survives the wire — it is the only thing a flow cannot express.
    assert ok["pages"] == [["w1"], [], ["w2"]]

    # No assignment at all is still the ordinary case, and it stays absent rather than invented.
    assert "pages" not in validate_template_config({"layout": layout, "widgets": widgets})

    with pytest.raises(ReportTemplateValidationError, match="more than one page"):
        validate_template_config({"layout": layout, "widgets": widgets, "pages": [["w1"], ["w1"]]})

    with pytest.raises(ReportTemplateValidationError, match="unknown widget"):
        validate_template_config({"layout": layout, "widgets": widgets, "pages": [["w9"]]})


@pytest.mark.asyncio
async def test_a_note_never_reaches_the_planner_as_a_question() -> None:
    """It reads nothing, so it is absent from `resolved_widgets` rather than answered emptily."""
    import inspect

    from app.services import report_planner

    source = inspect.getsource(report_planner.build_report_render_payload)
    assert 'widget.get("type") == "note"' in source
    assert "continue" in source


@pytest.mark.asyncio
async def test_a_version_is_a_resting_point_and_not_a_keystroke(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)

    user = AuthUser(username="report_templates_owner_v2", password_hash="dummy_hash")
    db_session.add(user)
    await db_session.commit()

    create_resp = await client.post(
        "/api/v1/reports/templates",
        json={
            "name": "Versioned template",
            "description": "v1",
            "config_json": _VALID_CONFIG,
        },
    )
    assert create_resp.status_code == 201
    template_id = create_resp.json()["id"]

    updated_config = copy.deepcopy(_VALID_CONFIG)
    updated_config["widgets"][0]["datasource"]["metrics"] = ["income", "expense", "net"]

    patch_resp = await client.patch(
        f"/api/v1/reports/templates/{template_id}",
        json={
            "description": "v2",
            "config_json": updated_config,
        },
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["description"] == "v2"

    # SAVING IS NOT VERSIONING (her section 19). Autosave PATCHes on every change, so a snapshot
    # per PATCH would make a version per keystroke. The stored config still moved -- that is what
    # makes the count below an assertion about versioning rather than about saving.
    versions_resp = await client.get(f"/api/v1/reports/templates/{template_id}/versions")
    assert versions_resp.status_code == 200
    assert [item["version_no"] for item in versions_resp.json()] == [1]

    stored = await client.get(f"/api/v1/reports/templates/{template_id}")
    assert stored.json()["config_json"]["widgets"][0]["datasource"]["metrics"] == [
        "income",
        "expense",
        "net",
    ]

    # The session closes: THEN there is a version.
    #
    # WHAT THIS CANNOT ASSERT, and it is worth writing down rather than leaving as a silence:
    # `ReportTemplateVersionRead` carries no `config_json`, so nothing outside the database can
    # read what a version holds. That is fine while a version is only a marker and becomes a hole
    # the moment "Terugzetten" exists -- restoring needs the config the snapshot took.
    close_resp = await client.post(f"/api/v1/reports/templates/{template_id}/versions")
    assert close_resp.status_code == 201
    assert close_resp.json()["version_no"] == 2

    # And closing again with nothing changed does not stack a duplicate.
    again_resp = await client.post(f"/api/v1/reports/templates/{template_id}/versions")
    assert again_resp.status_code == 201
    assert again_resp.json()["version_no"] == 2

    versions_after = await client.get(f"/api/v1/reports/templates/{template_id}/versions")
    assert [item["version_no"] for item in versions_after.json()] == [2, 1]


@pytest.mark.asyncio
@pytest.mark.asyncio
async def test_every_resolved_widget_states_whether_its_figures_can_be_clicked(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The two definitions of "drillable" must be one definition.

    It was decided twice and the two disagreed: the backend gates the drilldown endpoint on the
    DATASOURCE, the renderer offered the click per WIDGET TYPE. So five shipped preset widgets
    invited a click the server answers with a 422, and other figures the server would happily
    explain were never offered one. This is the comparison the pair was missing — measured through
    the endpoints, over every datasource the template validator admits, so neither side can be
    read from the other's source.
    """

    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)

    from app.services.report_templates import _ALLOWED_DATASOURCES

    for datasource_key in sorted(_ALLOWED_DATASOURCES):
        preview = await client.post(
            "/api/v1/reports/preview",
            json={
                "from_date": "2026-01-01",
                "to_date": "2026-01-31",
                "config_json": {
                    "layout": [{"widgetId": "w1", "x": 0, "y": 0, "w": 6, "h": 4}],
                    "widgets": [
                        {
                            "id": "w1",
                            # #1668: the Insights table's source is read by its own block only.
                            "type": "years_table" if datasource_key == "insights_years" else "table",
                            "datasource": {"key": datasource_key, "dimensions": [], "metrics": []},
                        }
                    ],
                },
            },
        )
        assert preview.status_code == 200, f"{datasource_key}: {preview.text}"
        stamped = preview.json()["resolved_widgets"][0]["drilldown_supported"]

        # What the drilldown endpoint ACTUALLY does with that key. The unsupported-datasource
        # refusal fires before any row matching, so a minimal body is enough to read the gate.
        drill = await client.post(
            "/api/v1/reports/drilldown",
            json={
                "datasource_key": datasource_key,
                "widget_id": "w1",
                "dimensions": [],
                "from_date": "2026-01-01",
                "to_date": "2026-01-31",
                "runtime_filters": {},
                "datasource_filters": {},
                "selected_row": {},
                "limit": 1,
            },
        )
        refused = drill.status_code == 422 and "does not support transaction drilldown" in drill.text
        assert stamped is not refused, (
            f"{datasource_key}: the payload says drilldown_supported={stamped}, "
            f"the endpoint answers {drill.status_code}"
        )

    # THE INSTRUMENT. If every datasource landed on the same side, the loop above would pass
    # while comparing nothing — which is how the two definitions drifted apart unnoticed.
    stamps = {
        key: (
            await client.post(
                "/api/v1/reports/preview",
                json={
                    "from_date": "2026-01-01",
                    "to_date": "2026-01-31",
                    "config_json": {
                        "layout": [{"widgetId": "w1", "x": 0, "y": 0, "w": 6, "h": 4}],
                        "widgets": [
                            {
                                "id": "w1",
                                "type": "table",
                                "datasource": {"key": key, "dimensions": [], "metrics": []},
                            }
                        ],
                    },
                },
            )
        ).json()["resolved_widgets"][0]["drilldown_supported"]
        for key in ("cashflow_by_category", "net_worth_history")
    }
    assert stamps == {"cashflow_by_category": True, "net_worth_history": False}


async def test_report_drilldown_returns_transactions_for_clicked_point(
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
            _txn(
                txn_id="txn_drill_1",
                account_id=account.id,
                booking_date=date(2026, 1, 10),
                amount=-45.0,
                category_id="cat_groceries",
                counterparty_name="Albert Heijn",
            ),
            _txn(
                txn_id="txn_drill_2",
                account_id=account.id,
                booking_date=date(2026, 1, 12),
                amount=-35.0,
                category_id="cat_groceries",
                counterparty_name="Lidl",
            ),
            _txn(
                txn_id="txn_drill_3",
                account_id=account.id,
                booking_date=date(2026, 1, 15),
                amount=-28.0,
                category_id="cat_transport",
                counterparty_name="NS",
            ),
        ]
    )
    await db_session.commit()

    drill_resp = await client.post(
        "/api/v1/reports/drilldown",
        json={
            "datasource_key": "cashflow_by_category",
            "widget_id": "w1",
            "dimensions": ["month", "category"],
            "from_date": date(2026, 1, 1).isoformat(),
            "to_date": date(2026, 1, 31).isoformat(),
            "runtime_filters": {"exclude_internal": True},
            "datasource_filters": {},
            "selected_row": {
                "month": "2026-01",
                "category": "Boodschappen",
            },
            "limit": 50,
        },
    )

    assert drill_resp.status_code == 200
    payload = drill_resp.json()
    assert payload["datasource_key"] == "cashflow_by_category"
    assert payload["total_rows"] == 2
    assert len(payload["rows"]) == 2
    row_ids = {row["id"] for row in payload["rows"]}
    assert row_ids == {"txn_drill_1", "txn_drill_2"}


@pytest.mark.asyncio
async def test_export_report_xlsx_returns_workbook_with_widget_sheets(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """POST /reports/export.xlsx resolves the template and returns a styled workbook
    with an Overview sheet plus one data sheet per widget (named by widget title)."""
    account = await _seed_account(db_session)
    db_session.add_all(
        [
            _txn(
                txn_id="txn_xlsx_1",
                account_id=account.id,
                booking_date=date(2026, 1, 10),
                amount=2500.0,
                category_id="cat_salary",
                counterparty_name="Employer",
            ),
            _txn(
                txn_id="txn_xlsx_2",
                account_id=account.id,
                booking_date=date(2026, 1, 11),
                amount=-120.0,
                category_id="cat_groceries",
                counterparty_name="Albert Heijn",
            ),
        ]
    )
    await db_session.commit()

    resp = await client.post(
        "/api/v1/reports/export.xlsx",
        json={
            "from_date": date(2026, 1, 1).isoformat(),
            "to_date": date(2026, 1, 31).isoformat(),
            "locale": "en",
            "runtime_filters": {"exclude_internal": True},
            "file_name": "balance-report",
            "report_title": "Monthly cashflow",
            "config_json": {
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
            },
        },
    )

    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    assert resp.headers["content-disposition"].endswith('filename="balance-report.xlsx"')

    workbook = load_workbook(io.BytesIO(resp.content))
    assert "Overview" in workbook.sheetnames
    # The widget sheet is named after its title, not its id.
    assert "Spend by category" in workbook.sheetnames

    sheet = workbook["Spend by category"]
    header = [sheet.cell(row=3, column=col).value for col in range(1, 5)]
    assert header[0] == "Category"
    assert "Income" in header and "Expense" in header and "Net" in header
    # At least one data row below the header.
    assert sheet.cell(row=4, column=1).value is not None


@pytest.mark.asyncio
async def test_budget_vs_actual_envelope_sums_budget_across_months(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#650: without a month dimension the group spans months, so the budget has to be SUMMED
    over that axis while still being carried by MAX over the currency axis.

    Three months inside a EUR 400/month budget is 75% used and EUR 300 to spare. Carrying MAX
    across the month axis reported 225% and a EUR 500 overrun - a household inside every budget
    reading as far over it."""
    from app.models.budget_envelope import BudgetEnvelope

    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)

    account = await _seed_account(db_session)
    for idx in (1, 2, 3):
        db_session.add(
            BudgetEnvelope(
                id=f"env_650_{idx}",
                month_key=f"2026-0{idx}",
                category_id="cat_groceries",
                opening_balance=0.0,
                budgeted_amount=400.0,
                spent_amount=0.0,
                status="open",
            )
        )
        db_session.add(
            _txn(
                txn_id=f"txn_650_{idx}",
                account_id=account.id,
                booking_date=date(2026, idx, 5),
                amount=-300.0,
                category_id="cat_groceries",
                counterparty_name="Albert Heijn",
            )
        )
    await db_session.commit()

    async def _preview(dimensions: list[str]) -> list[dict[str, object]]:
        resp = await client.post(
            "/api/v1/reports/preview",
            json={
                "from_date": date(2026, 1, 1).isoformat(),
                "to_date": date(2026, 3, 31).isoformat(),
                "locale": "nl",
                "runtime_filters": {"exclude_internal": True},
                "config_json": {
                    "layout": [{"widgetId": "w1", "x": 0, "y": 0, "w": 6, "h": 4}],
                    "widgets": [
                        {
                            "id": "w1",
                            "type": "bar",
                            "datasource": {
                                "key": "budget_vs_actual_envelope",
                                "dimensions": dimensions,
                                "metrics": ["budget", "actual", "variance", "utilization_pct"],
                                "filters": {},
                            },
                        }
                    ],
                },
            },
        )
        assert resp.status_code == 200
        return resp.json()["resolved_widgets"][0]["dataset"]

    rows = await _preview(["category"])
    row = next(item for item in rows if item["category"] == "Boodschappen")
    assert row["actual"] == 900.0
    assert row["budget"] == 1200.0, "three months of a 400 budget is 1200, not one month of it"
    assert row["variance"] == 300.0
    assert row["utilization_pct"] < 100.0

    per_month = await _preview(["month", "category"])
    january = next(
        item
        for item in per_month
        if item["month"] == "2026-01" and item["category"] == "Boodschappen"
    )
    assert january["budget"] == 400.0
    assert january["actual"] == 300.0
    assert january["utilization_pct"] == 75.0


@pytest.mark.asyncio
async def test_net_worth_history_withdrawn_metrics_degrade_instead_of_failing(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#643: a saved template that still names `assets`/`liabilities` must keep working.

    Those two were never computed - `assets` was a copy of `net_worth`, `liabilities` a literal
    zero - and seven shipped templates drew a debt line on them. Withdrawing them may not turn a
    saved template into a 422, because that error blanks EVERY widget in the report, not just the
    one naming a retired metric. A genuinely unknown metric is still an error: that is a typo.
    """

    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)
    await _seed_account(db_session)
    db_session.add(
        NetWorthSnapshot(snapshot_date=date(2026, 1, 31), total_balance=10250.0)
    )
    await db_session.commit()

    async def _preview(metrics: list[str]):
        return await client.post(
            "/api/v1/reports/preview",
            json={
                "from_date": date(2026, 1, 1).isoformat(),
                "to_date": date(2026, 1, 31).isoformat(),
                "locale": "nl",
                "runtime_filters": {},
                "config_json": {
                    "layout": [{"widgetId": "w1", "x": 0, "y": 0, "w": 6, "h": 4}],
                    "widgets": [
                        {
                            "id": "w1",
                            "type": "area",
                            "datasource": {
                                "key": "net_worth_history",
                                "dimensions": ["month"],
                                "metrics": metrics,
                                "filters": {},
                            },
                        }
                    ],
                },
            },
        )

    retired = await _preview(["net_worth", "assets", "liabilities"])
    assert retired.status_code == 200, "a withdrawn metric may not take the report down"
    row = retired.json()["resolved_widgets"][0]["dataset"][0]
    assert row["net_worth"] == 10250.0
    assert "assets" not in row and "liabilities" not in row

    only_retired = await _preview(["assets"])
    assert only_retired.status_code == 200
    assert "net_worth" in only_retired.json()["resolved_widgets"][0]["dataset"][0]

    # AN UNKNOWN METRIC IS STILL A MISTAKE WORTH REPORTING — and since 2026-08-29 (#731) it is
    # reported WITHOUT taking the rest of the report down with it.
    #
    # This assertion read `== 422` from #653 until the owner ruled on the two questions it had
    # merged into one. Reporting a mistake and blanking the page are different decisions: the
    # withdrawn-vs-unknown line above is about REPORTING and stands exactly as it was, while the
    # status code was about how much a single bad block drags with it. A 422 emptied every other
    # widget on the page, and left the reader with no report and no way to tell which block did it —
    # reachable not by typing (the panel offers only supported names) but by opening a saved
    # template whose datasource has since changed shape.
    #
    # So: 200, the bad widget draws nothing, and the reason names the metric and the widget. The
    # mistake is still reported; it is reported in the one place it belongs.
    typo = await _preview(["net_wroth"])
    assert typo.status_code == 200, "one bad metric may not blank the widgets beside it (#731)"
    body = typo.json()
    assert body["resolved_widgets"][0]["dataset"] == [], "the widget that asked wrongly draws nothing"
    assert any(
        "net_wroth" in warning for warning in body["warnings"]
    ), f"the mistake must still be reported, by name: {body['warnings']}"


@pytest.mark.asyncio
async def test_resolved_widget_states_the_question_it_answers(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Every resolved dataset carries what it was asked, so a client never has to guess.

    THE CLIENT JOINS ON `widget_id` ALONE. Without this stamp a dataset resolved for one set of
    metrics is drawn under whatever the widget asks for now, and the renderer falls back to "any
    numeric column row zero happens to have" — so a widget switched from [income, expense] to
    [net] keeps drawing income and expense beneath a heading that says Net.

    ASSERTED THROUGH THE ENDPOINT, over the response the browser actually receives, because the
    stamp has to survive Pydantic and `json.dumps` — a `date` object does neither, and the run
    store is where that showed up.
    """

    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)

    config = {
        "layout": [{"widgetId": "w1", "x": 0, "y": 0, "w": 6, "h": 4}],
        "widgets": [
            {
                "id": "w1",
                "type": "line",
                "datasource": {
                    "key": "income_vs_expense_trend",
                    "dimensions": ["month"],
                    "metrics": ["income", "expense"],
                    "filters": {"exclude_internal": True},
                },
                "style": {"title": "Income and expenses"},
            }
        ],
    }

    resp = await client.post(
        "/api/v1/reports/preview",
        json={
            "from_date": date(2026, 1, 1).isoformat(),
            "to_date": date(2026, 1, 31).isoformat(),
            "locale": "nl",
            "runtime_filters": {},
            "config_json": config,
        },
    )
    assert resp.status_code == 200

    question = resp.json()["resolved_widgets"][0]["question"]
    assert question["datasource_key"] == "income_vs_expense_trend"
    assert question["dimensions"] == ["month"]
    assert question["metrics"] == ["income", "expense"]
    assert question["filters"] == {"exclude_internal": True}
    assert question["from_date"] == "2026-01-01"
    assert question["to_date"] == "2026-01-31"


def test_the_stamped_question_covers_every_field_the_resolver_reads() -> None:
    """The stamp and the resolver must not drift apart.

    `resolution-scope.ts` refuses to draw when a widget's settings disagree with this stamp, and
    that refusal is only sound while the stamp names EVERY field the resolver reads. If the
    planner ever starts reading a fifth field, a client comparing four would carry a stale dataset
    across a change that DID move a number — the failure this mechanism exists to prevent,
    inverted.

    PARSED, NOT SPLIT. The first version of this test recovered the field names by cutting the
    source lines apart on quotes and brackets, and reported `'filters", {})),'` as a field —
    the assertion was the string surgery, and it was wrong. `ast` answers the actual question:
    which keys are read off the name `datasource` inside the resolver's widget loop.
    """
    source = Path(__file__).resolve().parents[1] / "app/services/report_planner.py"
    tree = ast.parse(source.read_text(encoding="utf-8"))

    resolver = next(
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "build_report_render_payload"
    )

    reads: set[str] = set()
    for node in ast.walk(resolver):
        # A subscript read, as in datasource["key"].
        if (
            isinstance(node, ast.Subscript)
            and isinstance(node.value, ast.Name)
            and node.value.id == "datasource"
            and isinstance(node.slice, ast.Constant)
            and isinstance(node.slice.value, str)
        ):
            reads.add(node.slice.value)
        # A .get() read, as in datasource.get("dimensions", []).
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "get"
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "datasource"
            and node.args
            and isinstance(node.args[0], ast.Constant)
            and isinstance(node.args[0].value, str)
        ):
            reads.add(node.args[0].value)

    assert reads, "the resolver reads nothing off `datasource` — this test is measuring the wrong function"
    stamped = {"key", "dimensions", "metrics", "filters"}
    assert reads <= stamped, (
        f"the resolver reads {sorted(reads - stamped)} but the question does not stamp it — "
        "a client comparing the stamp would carry a dataset across a change that moved a number"
    )


@pytest.mark.asyncio
async def test_a_limited_dataset_says_how_many_rows_it_started_with(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The row limit stops being silent.

    `_apply_row_limit` cut every dataset to its limit and discarded the pre-slice length on the
    spot, so a table printing "the categories you overspent on" could drop forty of them with
    nothing on the page — or on the wire — to say a limit had been applied at all.

    AND THE REACH OF THAT CLAIM, pinned in the same test rather than left to be discovered. One
    datasource still cuts its own list BEFORE the resolver sees it — `money_flow` (top 8), a flow
    map whose top N is the drawing itself. `top_merchants` used to be the other (top 25), and
    that one was measured 13 September 2026 as the reason the collect line under a merchants table
    never printed: a top-25 counted as a population of 25. Its cut now happens in
    `_apply_row_limit` beside the count (`_DEFAULT_ROW_LIMITS`), so the second half of this test
    holds it to the same honesty as every other list.
    """

    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)

    account = await _seed_account(db_session)
    db_session.add_all(
        [
            _txn(
                txn_id=f"txn_limit_{i}",
                account_id=account.id,
                booking_date=date(2026, 1, 1 + i),
                amount=-10.0 * (i + 1),
                category_id="cat_groceries" if i % 2 else "cat_salary",
                counterparty_name=f"Shop {i}",
            )
            for i in range(5)
        ]
    )
    await db_session.commit()

    async def _preview(key: str, dimensions: list[str], limit: int) -> dict[str, Any]:
        resp = await client.post(
            "/api/v1/reports/preview",
            json={
                "from_date": "2026-01-01",
                "to_date": "2026-01-31",
                "config_json": {
                    "layout": [{"widgetId": "w1", "x": 0, "y": 0, "w": 6, "h": 4}],
                    "widgets": [
                        {
                            "id": "w1",
                            "type": "table",
                            "datasource": {
                                "key": key,
                                "dimensions": dimensions,
                                "metrics": ["expense"],
                                "filters": {"limit": limit},
                            },
                        }
                    ],
                },
            },
        )
        assert resp.status_code == 200, resp.text
        widget: dict[str, Any] = resp.json()["resolved_widgets"][0]
        return widget

    # A datasource that does NOT cut its own list: the resolver's limit is the only one.
    unlimited = await _preview("top_categories_by_spend", ["category"], 500)
    produced = len(unlimited["dataset"])
    # THE INSTRUMENT. With fewer rows than the limit a cut cannot happen, and the assertion
    # below would hold for a reason that has nothing to do with the repair.
    assert produced >= 2, f"the fixture produced {produced} rows; it cannot demonstrate a cut"

    limited = await _preview("top_categories_by_spend", ["category"], 1)
    assert len(limited["dataset"]) == 1
    assert limited["total_rows"] == produced, "the rows the limit removed are not named"
    assert unlimited["total_rows"] == produced

    # THE FORMER GAP, closed: the merchants datasource hands over every merchant in its order and
    # the resolver takes the top N, so the population is the five shops and the page is one.
    top_merchants = await _preview("top_merchants", ["merchant"], 1)
    assert len(top_merchants["dataset"]) == 1
    assert top_merchants["total_rows"] == 5, "the merchants the limit removed are not named"

    # ONE POPULATION, COUNTED AND SUMMED IN THE SAME BREATH.
    #
    # `total_rows` and `question.totals` describe the SAME rows or they describe nothing: a page
    # that says "the other 47 — € 30.017,82" is making one statement, not two. The two are
    # produced three lines apart in `build_report_render_payload`, `total_rows` from `len(dataset)`
    # and `totals` from `full_dataset`, both BEFORE `_apply_row_limit`. Move the totals call one
    # line down, past the slice, and every remainder line in every report prints
    # "the other 47 — € 0,00" — a measured-looking zero where the money actually was. That is the
    # defect class of #726 findings A, C and F, which cost four blocking wrong numbers on paper.
    #
    # Nothing could see it: the unit test for `_metric_totals` feeds it a hand-built list, so it
    # cannot see WHERE it is called, and every frontend fixture hand-feeds `totals` in.
    whole_total = unlimited["question"]["totals"]["expense"]
    assert whole_total is not None, "the whole population's expense did not sum"
    shown_total = sum(float(row["expense"]) for row in limited["dataset"])
    assert limited["question"]["totals"]["expense"] == pytest.approx(whole_total), (
        "the totals stamp was measured over the SLICE, so the page can only name a remainder "
        "of what it was already shown"
    )
    # THE INSTRUMENT, again: if the cut removed no money the assertion above holds for a reason
    # that has nothing to do with where the totals are measured.
    assert shown_total < whole_total, (
        f"the fixture's cut removed no money ({shown_total} of {whole_total}); it cannot "
        "demonstrate the difference between the whole and the slice"
    )


# January is the month we are in, so its plan stands without a row: a recorded past month without its
# envelope row assigns 0 (#2260).
@time_machine.travel("2026-01-31 12:00:00", tick=False)
@pytest.mark.asyncio
async def test_budget_vs_actual_reports_no_budget_rather_than_a_budget_of_zero(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Her paper answer, point 6: "geen budget is niet nul".

    A category nobody has ever set a budget on used to arrive as ``budget: 0.0`` — a float, not a
    null — so the page could not tell it apart from a budget of nothing, and ``variance`` read as
    ``0 - actual``. On a printed report that is the sentence "188 over budget" about a household
    that is not over anything, because there is nothing to be over.

    ``monthly_budget`` is NOT NULL with default 0.0 and this app already reads that zero as
    "unbudgeted" (``models/category.py``; ``monthly_budget > 0`` is the envelope-existence gate),
    so the meaning was there and only the wire dropped it.
    """

    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)

    account = await _seed_account(db_session, account_id="acc_no_budget")
    db_session.add(
        Category(id="cat_no_budget", name="Onvoorzien", monthly_budget=0.0)
    )
    await db_session.flush()
    db_session.add_all(
        [
            _txn(
                txn_id="txn_no_budget_1",
                account_id=account.id,
                booking_date=date(2026, 1, 9),
                amount=-188.0,
                category_id="cat_no_budget",
                counterparty_name="Loodgieter",
            ),
            # The twin's spend, so both categories are in one dataset over one window.
            _txn(
                txn_id="txn_no_budget_2",
                account_id=account.id,
                booking_date=date(2026, 1, 11),
                amount=-150.0,
                category_id="cat_groceries",
                counterparty_name="Albert Heijn",
            ),
        ]
    )
    await db_session.commit()

    resp = await client.post(
        "/api/v1/reports/preview",
        json={
            "from_date": date(2026, 1, 1).isoformat(),
            "to_date": date(2026, 1, 31).isoformat(),
            "locale": "nl",
            "runtime_filters": {"exclude_internal": True},
            "config_json": {
                "layout": [{"widgetId": "w1", "x": 0, "y": 0, "w": 6, "h": 4}],
                "widgets": [
                    {
                        "id": "w1",
                        "type": "table",
                        "datasource": {
                            "key": "budget_vs_actual_envelope",
                            "dimensions": ["month", "category"],
                            "metrics": ["budget", "actual", "variance", "utilization_pct"],
                            "filters": {},
                        },
                    }
                ],
            },
        },
    )

    assert resp.status_code == 200
    dataset = resp.json()["resolved_widgets"][0]["dataset"]

    row = next(item for item in dataset if item["category"] == "Onvoorzien")
    # The spend is real and is stated. Everything the budget would have to be measured against
    # is not, and says so — three refusals, not three zeroes.
    assert row["actual"] == 188.0
    assert row["budget"] is None
    assert row["variance"] is None, "0 - actual is not a variance when there is no budget"
    assert row["utilization_pct"] is None

    # THE TWIN, in the same request and the same window: a category that HAS a budget is
    # unchanged, so the refusal above is about this category and not about the datasource.
    budgeted = next(item for item in dataset if item["category"] == "Boodschappen")
    assert budgeted["budget"] == 400.0
    assert budgeted["variance"] == 400.0 - budgeted["actual"]


@pytest.mark.asyncio
async def test_one_widget_with_an_unknown_metric_does_not_blank_the_others(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The twin of the assertion above, and the reason the ruling was needed.

    That one proves the bad widget reports its mistake. This one proves the GOOD widget beside it
    still has its figures — which is the half a 422 could never satisfy, because a 422 has no
    payload at all. Neither test is worth much alone: the first would pass on a route that returned
    an empty document with a warning, and the second on a route that swallowed the mistake."""

    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)

    account = await _seed_account(db_session, account_id="acc_one_bad_widget")
    db_session.add(
        _txn(
            txn_id="txn_one_bad_widget",
            account_id=account.id,
            booking_date=date(2026, 1, 12),
            amount=-75.0,
            category_id="cat_groceries",
            counterparty_name="Albert Heijn",
        )
    )
    await db_session.commit()

    def _widget(widget_id: str, metric: str) -> dict:
        return {
            "id": widget_id,
            "type": "table",
            "datasource": {
                "key": "top_categories_by_spend",
                "dimensions": ["category"],
                "metrics": [metric],
                "filters": {},
            },
        }

    resp = await client.post(
        "/api/v1/reports/preview",
        json={
            "from_date": date(2026, 1, 1).isoformat(),
            "to_date": date(2026, 1, 31).isoformat(),
            "locale": "nl",
            "runtime_filters": {"exclude_internal": True},
            "config_json": {
                "layout": [
                    {"widgetId": "good", "x": 0, "y": 0, "w": 6, "h": 4},
                    {"widgetId": "bad", "x": 6, "y": 0, "w": 6, "h": 4},
                ],
                "widgets": [_widget("good", "expense"), _widget("bad", "expensse")],
            },
        },
    )

    assert resp.status_code == 200
    payload = resp.json()
    resolved = {w["widget_id"]: w for w in payload["resolved_widgets"]}

    assert len(resolved["good"]["dataset"]) > 0, "the widget beside the bad one lost its figures"
    assert resolved["bad"]["dataset"] == []
    assert any(
        "expensse" in warning and "bad" in warning for warning in payload["warnings"]
    ), f"the reason must name the metric and the widget: {payload['warnings']}"
