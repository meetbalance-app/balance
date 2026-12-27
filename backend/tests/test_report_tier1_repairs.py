"""#788, tier 1 — the rules that need a repair before a gate can hold them (20 September 2026).

Each test below was red for the reason its rule names until the maintainer's applyscript
`APPLY-788-tier-1-repairs.py` landed the repairs; `until_applyscript_788` was then a STRICT expected
failure and is now the identity, kept so the history of these cases can be found.

- rule 15 · the line it could not measure stays on the page: a balance sheet over a currency with
            no rate keeps its lines and its "Net worth" row (today `_rounded_or_none(None)` raises);
- rule 18 · totals: a missing figure counts as zero — a NaN from `fx.to_eur` is a hole, not a figure,
            so the stamped total is ABSENT rather than null (today it is `nan`, null on the wire);
- rule 49 · `money_flow` reads `limit` as the count per side and is not cut a second time by the
            generic row limit — the hub balances and `total_rows` is the rows delivered;
- rule 65 · the planner's caveats reach the mailed PDF: the renderer payload carries `warnings`
            (this half is free and repaired here; the sheet's half lands with the script);
- rule 67 · `occurrences` is a count: the workbook formats it as one, not as money.
"""

from __future__ import annotations

import math
from typing import Any

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.auth import AuthUser
from app.models.category import Category
from app.services import report_planner
from app.services.report_pdf_renderer import generate_template_pdf_bytes
from app.services.report_planner import (
    _dataset_for_widget,
    _metric_totals,
    build_report_render_payload,
)
from app.services.report_templates import validate_template_config
from app.services.report_workbook import _COUNT, _number_format
from tests.test_report_planner_fx import _FROM, _TO, _seed, _txn

pytestmark = pytest.mark.asyncio


def until_applyscript_788(test):
    """The seven hunks landed (APPLY-788-tier-1-repairs.py); these are ordinary tests now."""
    return test


def _widget(key: str, dimensions: list[str], metrics: list[str], **filters: Any) -> dict[str, Any]:
    return {
        "layout": [{"widgetId": "w1", "x": 0, "y": 0, "w": 6, "h": 4}],
        "widgets": [
            {
                "id": "w1",
                "type": "table",
                "datasource": {
                    "key": key,
                    "dimensions": dimensions,
                    "metrics": metrics,
                    "filters": filters,
                },
                "style": {"title": "Block"},
            }
        ],
    }


async def _served(db: AsyncSession, config: dict[str, Any]) -> dict[str, Any]:
    """The one resolved widget of a one-widget report, as the preview and the mail route get it."""
    output = await build_report_render_payload(
        db=db,
        config_json=validate_template_config(config),
        from_date=_FROM,
        to_date=_TO,
        runtime_filters={},
    )
    return output


def _chf_account(account_id: str = "a_chf", balance: float = 0.0) -> Account:
    # No ExchangeRate row for CHF anywhere in this file: this is the currency nobody can value.
    return Account(
        id=account_id, iban="NL00CHF0000000001", name="Alps", balance=balance,
        currency="CHF", is_active=True, is_manual=False, is_own_account=True,
    )


# ── rule 15 ────────────────────────────────────────────────────────────────────────────────────


@until_applyscript_788
async def test_a_balance_sheet_over_a_currency_nobody_can_value_keeps_its_lines(
    db_session: AsyncSession,
) -> None:
    """`compute_net_worth_eur` answers None when a held currency has no rate, and the balance
    statement handed that None to `_rounded_or_none(amount: float)` — `math.isfinite(None)`, a
    TypeError, and the whole report a 422. The P&L half of this rule was already true (a line
    without a rate stays as a dash); the balance half crashed instead of dashing."""
    await _seed(db_session)
    db_session.add(_chf_account(balance=500.0))
    await db_session.commit()

    rows = await _dataset_for_widget(
        db=db_session, datasource_key="balance_statement",
        from_date=_FROM, to_date=_TO, dimensions=["line"], metrics=["amount"], merged_filters={},
    )

    labels = [row["label"] for row in rows]
    assert "Cash & bank" in labels, "the line that holds the unvalued currency stays on the page"
    net_worth = next(row for row in rows if row["group"] == "result" and row["kind"] == "total")
    assert net_worth["amount"] is None, "a net worth nobody could measure is a dash, not a number"


# ── rule 18 ────────────────────────────────────────────────────────────────────────────────────


@until_applyscript_788
def test_a_nan_in_a_population_is_a_hole_and_the_total_is_withheld() -> None:
    """#738 taught `_metric_totals` that None is a hole. NaN — what `fx.to_eur` returns for a
    currency with no rate — passed `isinstance(value, (int, float))` and was ADDED, so the total
    came out NaN: null on the wire, a key that is present with nothing in it, where the page reads
    an absent key as "no total" and a null one as a figure it cannot print."""
    dataset = [{"category": "Groceries", "expense": 10.0}, {"category": "Skiing", "expense": math.nan}]
    assert _metric_totals(dataset, ["expense"]) == {}


@until_applyscript_788
async def test_the_stamped_total_is_absent_not_null_over_a_currency_without_a_rate(
    db_session: AsyncSession,
) -> None:
    await _seed(db_session)
    db_session.add_all([_chf_account(), Category(id="c_ski", name="Skiing", monthly_budget=0.0)])
    await db_session.flush()
    db_session.add_all(
        [
            _txn("r18a", "a_eur", -1000.0, "EUR", category_id="c_groc"),
            _txn("r18b", "a_chf", -500.0, "CHF", category_id="c_ski"),
        ]
    )
    await db_session.commit()

    output = await _served(db_session, _widget("cashflow_by_category", ["category"], ["expense"]))
    totals = output["resolved_widgets"][0]["question"]["totals"]
    assert "expense" not in totals, f"a population with a hole has no total at all: {totals!r}"


# ── rule 49 ────────────────────────────────────────────────────────────────────────────────────


@until_applyscript_788
async def test_money_flow_with_a_limit_is_cut_once_and_the_hub_still_balances(
    db_session: AsyncSession,
) -> None:
    """`_dataset_money_flow` reads `limit` as the count PER SIDE (2..24, default 8) and rolls the
    tail of each side into "Other income" / "Other spending" — its rows are the flows that balance
    the hub, and nothing is omitted. Then the generic `_apply_row_limit` read the same `limit` as
    a row cap and sliced the flows to eight: ten in, ten out, limit 8 gave nineteen flows and
    delivered eight, the whole expense side gone and the hub leaking. Measured on 20 September."""
    await _seed(db_session)
    categories = [Category(id=f"c_in{i}", name=f"In {i}", monthly_budget=0.0) for i in range(10)]
    categories += [Category(id=f"c_out{i}", name=f"Out {i}", monthly_budget=0.0) for i in range(10)]
    db_session.add_all(categories)
    await db_session.flush()
    db_session.add_all(
        [_txn(f"in{i}", "a_eur", 100.0 * (i + 1), "EUR", category_id=f"c_in{i}") for i in range(10)]
        + [_txn(f"out{i}", "a_eur", -50.0 * (i + 1), "EUR", category_id=f"c_out{i}") for i in range(10)]
    )
    await db_session.commit()

    output = await _served(db_session, _widget("money_flow", ["source", "target"], ["amount"], limit=8))
    widget = output["resolved_widgets"][0]
    flows = widget["dataset"]

    assert widget["total_rows"] == len(flows), "money_flow omits nothing: its rollup IS the remainder"
    assert len(flows) > 8, f"the per-side limit is not a row cap: {len(flows)} flows"
    hub = "Income"
    into_hub = sum(f["amount"] for f in flows if f["target"] == hub)
    out_of_hub = sum(f["amount"] for f in flows if f["source"] == hub)
    assert into_hub == pytest.approx(out_of_hub, abs=0.01), "the hub balances"
    assert sum(1 for f in flows if f["target"] == hub and f["source"].startswith("In ")) == 8
    assert sum(1 for f in flows if f["source"] == hub and f["target"].startswith("Out ")) == 8


# ── rule 65, the free half ─────────────────────────────────────────────────────────────────────


async def test_the_renderer_payload_carries_the_planners_warnings(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A block the planner refused draws its reason on the canvas (`data-canvas-warning`), and the
    mailed PDF of the same report printed "No payments in this period" — the payload the headless
    renderer opens had every key but this one. The sentence travels now; the sheet's half of the
    rule (the print document reading it) lands with the applyscript."""
    captured: dict[str, object] = {}

    def _capture_session(payload: dict[str, object], **_kwargs: object) -> str:
        captured["payload"] = payload
        return "sess_warnings"

    async def _fake_post(_self: object, _url: str, **_kwargs: object) -> httpx.Response:
        return httpx.Response(200, headers={"content-type": "application/pdf"}, content=b"%PDF-1.4 w")

    monkeypatch.setattr("app.services.report_render_session.create_render_session", _capture_session)
    monkeypatch.setattr("httpx.AsyncClient.post", _fake_post)
    db_session.add(AuthUser(username="warnings_owner", password_hash="dummy_hash"))
    await db_session.flush()
    await _seed(db_session)
    await db_session.commit()

    # A metric the datasource never knew: the validator lets it through (a saved template whose
    # datasource changed shape) and the planner refuses the block with a warning naming it.
    config = _widget("cashflow_by_category", ["category"], ["gold"])
    expected = await build_report_render_payload(
        db=db_session, config_json=validate_template_config(config),
        from_date=_FROM, to_date=_TO, runtime_filters={},
    )
    assert expected["warnings"] and "(widget_id=w1)" in expected["warnings"][0], expected["warnings"]

    await generate_template_pdf_bytes(
        db=db_session, config_json=config, from_date=_FROM, to_date=_TO, runtime_filters={},
        title="Board pack", description="", locale="en", generated_at="2026-02-15T00:00:00",
        file_name="board-pack",
    )
    payload = captured["payload"]
    assert isinstance(payload, dict)
    assert payload["warnings"] == expected["warnings"]


# ── rule 67 ────────────────────────────────────────────────────────────────────────────────────


@until_applyscript_788
def test_occurrences_is_a_count_in_the_workbook_as_on_the_page() -> None:
    """`_dataset_recurring` emits `occurrences` — how many times a charge was seen — and it was in
    no count list: the workbook priced it (`€ 14,00`), and the page did the same through
    `BACKEND_INTEGER_METRICS`, which `check_paired_sets.py` holds equal to `_INTEGER_METRICS`."""
    assert "occurrences" in report_planner._INTEGER_METRICS
    assert _number_format("occurrences", "money") == _COUNT
