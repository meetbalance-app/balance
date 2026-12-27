"""#788, tier 3 — four of its rules measured ON THE WIRE, where the reader gets them (20 September 2026).

Each rule below was already true by reading the code and held by a unit test one layer down; what
was missing was a gate that goes red when the served payload stops saying it. Same seed as
`test_report_scope.py`, same preview route, so the figures are the ones #642 pinned.

- rule 5  · the alias carries the same scope: `top_merchants_by_volume` and `top_merchants` count the
            same rows on preview and on drilldown, and the two alias maps are one map;
- rule 7  · the one loosening is on the record: `exclude_internal=false` changes the figure by exactly
            the flagged transfer, and the stamp says which it was;
- rule 13 · the document declares that it estimated: `fx_estimate_currencies` names a held currency
            with no rate, and is empty once the rate is loaded;
- rule 8  · the named remainder of a scope: in a three-block preview only the formula's stamp names the
            variables the cashflow scope does not cover, its `liabilities` reads the card the scope
            excludes, and that bypass poisons no neighbour's memo (21 September 2026);
- rule 6  · a datasource with no scope assignment refuses ONE block: the preview still answers 200,
            that block comes back empty with a reason that names it, and the block beside it keeps
            its figures (24 September 2026). The canvas half — the reason takes the chart's place —
            is `report-canvas-warning.test.tsx`.
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import reports as reports_endpoint
from app.core.constants import MONEY_EPSILON
from app.models.account import Account
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from app.services import report_planner, report_scope
from tests.test_report_scope import (
    CASHFLOW_INCOME,
    DAY,
    FROM_DATE,
    SALARY,
    TO_DATE,
    _no_setup,
    _preview_body,
    _seed,
)

pytestmark = pytest.mark.asyncio


async def _preview(client: AsyncClient, key: str, dimensions: list[str], metrics: list[str], **filters: Any) -> dict[str, Any]:
    body = _preview_body(key, dimensions, metrics)
    body["config_json"]["widgets"][0]["datasource"]["filters"].update(filters)
    response = await client.post("/api/v1/reports/preview", json=body)
    assert response.status_code == 200, response.text
    return response.json()["resolved_widgets"][0]


async def _drilldown(client: AsyncClient, key: str, selected: dict[str, Any]) -> dict[str, Any]:
    response = await client.post(
        "/api/v1/reports/drilldown",
        json={
            "datasource_key": key,
            "widget_id": "w1",
            "dimensions": list(selected),
            "from_date": FROM_DATE.isoformat(),
            "to_date": TO_DATE.isoformat(),
            "runtime_filters": {"exclude_internal": True},
            "datasource_filters": {},
            "selected_row": selected,
            "limit": 50,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


# ── rule 5 ─────────────────────────────────────────────────────────────────────────────────────


async def test_the_alias_carries_the_same_scope_on_preview_and_on_drilldown(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _no_setup(monkeypatch)
    await _seed(db_session)

    canonical = await _preview(client, "top_merchants", ["merchant"], ["amount", "transaction_count"])
    alias = await _preview(client, "top_merchants_by_volume", ["merchant"], ["amount", "transaction_count"])
    assert alias["dataset"] == canonical["dataset"], "the alias served different rows than the name it stands for"
    assert alias["question"]["scope"] == canonical["question"]["scope"]

    merchant = canonical["dataset"][0]["merchant"]
    canonical_rows = await _drilldown(client, "top_merchants", {"merchant": merchant})
    alias_rows = await _drilldown(client, "top_merchants_by_volume", {"merchant": merchant})
    assert alias_rows["total_rows"] == canonical_rows["total_rows"]
    assert [r["id"] for r in alias_rows["rows"]] == [r["id"] for r in canonical_rows["rows"]]

    # ONE MAP, TWICE. The planner and the drilldown route each hold the alias table; this pins
    # them to each other so an alias added to one cannot go missing from the other.
    assert reports_endpoint._DRILLDOWN_DATASOURCE_ALIASES == report_planner._DATASOURCE_ALIASES


# ── rule 7 ─────────────────────────────────────────────────────────────────────────────────────


async def test_the_one_loosening_is_on_the_record(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two previews over one ledger, strict and loose: income differs by exactly the flagged
    transfer, the stamp says which it was, and everything else is identical."""
    await _no_setup(monkeypatch)
    await _seed(db_session)
    flagged_inflow = 777.0
    db_session.add(
        Transaction(
            id="txn_wire_flagged_transfer",
            account_id="acc_scope_current",
            booking_date=DAY,
            value_date=DAY,
            amount=flagged_inflow,
            currency="EUR",
            counterparty_name="Own savings",
            description="Transfer in",
            category_id="cat_internal",
            is_internal_transfer=True,
            is_manual_override=False,
        )
    )
    await db_session.commit()

    strict = await _preview(client, "income_vs_expense_trend", ["month"], ["income", "expense"], exclude_internal=True)
    loose = await _preview(client, "income_vs_expense_trend", ["month"], ["income", "expense"], exclude_internal=False)

    strict_income = sum(float(r["income"] or 0.0) for r in strict["dataset"])
    loose_income = sum(float(r["income"] or 0.0) for r in loose["dataset"])
    assert abs(strict_income - SALARY) < MONEY_EPSILON
    assert abs(loose_income - strict_income - flagged_inflow) < MONEY_EPSILON, (
        "loosening exclude_internal must change income by exactly the flagged transfer, and nothing else"
    )
    assert strict["question"]["scope"]["excludes_internal_transfers"] is True
    assert loose["question"]["scope"]["excludes_internal_transfers"] is False
    strict_rest = {k: v for k, v in strict["question"]["scope"].items() if k != "excludes_internal_transfers"}
    loose_rest = {k: v for k, v in loose["question"]["scope"].items() if k != "excludes_internal_transfers"}
    assert strict_rest == loose_rest, "the loosening moved more of the stamp than the one flag"
    strict_expense = sum(float(r["expense"] or 0.0) for r in strict["dataset"])
    loose_expense = sum(float(r["expense"] or 0.0) for r in loose["dataset"])
    assert abs(strict_expense - loose_expense) < MONEY_EPSILON


# ── rule 13 ────────────────────────────────────────────────────────────────────────────────────


async def test_the_document_declares_that_it_estimated(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A held USD account with no rate → the preview names USD, and with a rate typed without an
    ECB quote too; load the quote → it names nothing.
    `fx_estimate_currencies: []` hard-coded in the planner is the mutation this goes red on."""
    await _no_setup(monkeypatch)
    await _seed(db_session)
    db_session.add(
        Account(
            id="acc_wire_usd", iban="NL33BANK0000000033", name="Dollar account", balance=250.0,
            currency="USD", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    await db_session.commit()

    body = _preview_body("income_vs_expense_trend", ["month"], ["income", "expense"])
    without = await client.post("/api/v1/reports/preview", json=body)
    assert without.status_code == 200
    assert without.json()["fx_estimate_currencies"] == ["USD"], "a currency valued without a rate must be named on the wire"

    # A rate typed without an ECB quote converts no figure (#1849), so it is named as none.
    typed = ExchangeRate(currency="USD", rate=0.92, source="test")
    db_session.add(typed)
    await db_session.commit()
    typed_only = await client.post("/api/v1/reports/preview", json=body)
    assert typed_only.status_code == 200
    assert typed_only.json()["fx_estimate_currencies"] == ["USD"]

    typed.rate, typed.quote = 0.8, "1.25"
    await db_session.commit()
    with_rate = await client.post("/api/v1/reports/preview", json=body)
    assert with_rate.status_code == 200
    assert with_rate.json()["fx_estimate_currencies"] == []


# ── rule 8 ─────────────────────────────────────────────────────────────────────────────────────


async def test_only_the_formula_names_the_variables_its_scope_does_not_cover(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Three blocks, one render, one scope cache. The formula's `liabilities` is the hand-kept
    card's 500 — an account the cashflow scope EXCLUDES from every transaction figure — and the
    formula's stamp says so by naming the three variables the scope does not cover. The cashflow
    table beside it and the activity trend behind it carry no such names: `build_scope` bypasses
    the memo only for a stamp with `unscoped_fields`, so the formula's stamp never becomes the
    table's. Held one widget at a time in `test_report_scope.py`; here the three share a render."""
    await _no_setup(monkeypatch)
    await _seed(db_session)

    body = _preview_body("cashflow_by_account", ["account"], ["income", "expense"])
    widgets = body["config_json"]["widgets"]
    widgets.append(
        {
            "id": "w2",
            "type": "custom_kpi",
            "datasource": {
                "key": "formula",
                "dimensions": ["line"],
                "metrics": ["value"],
                "filters": {"formula": "liabilities", "label": "Debt", "exclude_internal": True},
            },
        }
    )
    widgets.append(
        {
            "id": "w3",
            "type": "line",
            "datasource": {
                "key": "transaction_volume_trend",
                "dimensions": ["month"],
                "metrics": ["transaction_count"],
                "filters": {"exclude_internal": True},
            },
        }
    )
    body["config_json"]["layout"] = [
        {"widgetId": "w1", "x": 0, "y": 0, "w": 6, "h": 4},
        {"widgetId": "w2", "x": 6, "y": 0, "w": 6, "h": 4},
        {"widgetId": "w3", "x": 0, "y": 4, "w": 12, "h": 4},
    ]
    response = await client.post("/api/v1/reports/preview", json=body)
    assert response.status_code == 200, response.text
    by_id = {w["widget_id"]: w for w in response.json()["resolved_widgets"]}

    formula = by_id["w2"]
    assert formula["question"]["scope"]["unscoped_fields"] == ["assets", "liabilities", "net_worth"]
    # THE CARD IS THE DEBT. `acc_scope_card` holds -500 and the cashflow scope leaves it out of
    # every transaction figure; the formula still reads it, which is exactly what the stamp says.
    assert abs(float(formula["dataset"][0]["value"]) - 500.0) < MONEY_EPSILON
    assert abs(float(formula["dataset"][0]["liabilities"]) - 500.0) < MONEY_EPSILON

    for other in ("w1", "w3"):
        scope = by_id[other]["question"]["scope"]
        assert scope["unscoped_fields"] == [], f"{other} inherited the formula's names: {scope}"
    # And the table's figure is the cashflow one — the memo the formula bypassed still served it.
    table = by_id["w1"]["dataset"]
    assert abs(sum(float(r["income"]) for r in table) - CASHFLOW_INCOME) < MONEY_EPSILON
    assert by_id["w1"]["question"]["scope"]["restricts_accounts"] is True


# ── rule 6 ─────────────────────────────────────────────────────────────────────────────────────


async def test_a_datasource_with_no_scope_refuses_one_block_and_not_the_report(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The `KeyError` branch in `generate_report_preview`: a key the template validator accepts and
    `DATASOURCE_SCOPES` does not know. Before the branch existed the endpoint turned it into a 422
    for the whole request, so one unassigned key blanked every block beside it. Reached here the
    only way it can be — by taking one key out of the map for the length of the test, since the
    suite pins the map to the validator's list (`test_report_scope.py`)."""
    await _no_setup(monkeypatch)
    await _seed(db_session)
    monkeypatch.delitem(report_scope.DATASOURCE_SCOPES, "transaction_volume_trend")

    body = _preview_body("cashflow_by_account", ["account"], ["income", "expense"])
    body["config_json"]["widgets"].append(
        {
            "id": "w2",
            "type": "line",
            "datasource": {
                "key": "transaction_volume_trend",
                "dimensions": ["month"],
                "metrics": ["transaction_count"],
                "filters": {"exclude_internal": True},
            },
        }
    )
    body["config_json"]["layout"] = [
        {"widgetId": "w1", "x": 0, "y": 0, "w": 6, "h": 4},
        {"widgetId": "w2", "x": 6, "y": 0, "w": 6, "h": 4},
    ]
    response = await client.post("/api/v1/reports/preview", json=body)
    assert response.status_code == 200, response.text
    payload = response.json()
    by_id = {w["widget_id"]: w for w in payload["resolved_widgets"]}

    assert by_id["w2"]["dataset"] == []
    refusals = [w for w in payload["warnings"] if w.endswith("(widget_id=w2)")]
    assert len(refusals) == 1 and "no scope assignment" in refusals[0], payload["warnings"]
    assert not [w for w in payload["warnings"] if w.endswith("(widget_id=w1)")]

    # THE NEIGHBOUR IS UNTOUCHED: the cashflow table beside it still carries the seed's income.
    table = by_id["w1"]["dataset"]
    assert abs(sum(float(r["income"]) for r in table) - CASHFLOW_INCOME) < MONEY_EPSILON
