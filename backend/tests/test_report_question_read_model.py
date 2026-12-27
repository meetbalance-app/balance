"""A stored question stamp the planner would not write today must still read back (rules 10 + 68).

`ReportWidgetScope`, `ReportWidgetQuestion` and `ReportResolvedWidget` are READ models built from
a plain dict — the shape `report_runs.output_json` holds — in `_to_render_response`, for every
widget of a response at once. `scripts/check_read_model_constraints.py` cannot see them: they have
no ORM twin and no `from_attributes`. A bound on any of the three does not fail the widget that
violates it; it fails `resolved_widgets` as a whole — the #631 shape, one row 500ing a list.
"""
from __future__ import annotations

import typing
from collections.abc import Iterator
from typing import Any

import pytest
from httpx import AsyncClient
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.auth import AuthUser
from app.models.report_template import ReportRun, ReportTemplate
from app.schemas.report_template import (
    ReportResolvedWidget,
    ReportWidgetQuestion,
    ReportWidgetScope,
)

TEMPLATE_ID = "rpt_q_stamp"
RUN_ID = "rrun_q_stamp"

# Values no planner in this tree writes and the write schemas nearby refuse: a fourth scope name
# outside `ReportScopeName`; an empty datasource key and a 300-character metric, both outside
# `ReportDrilldownRequest.datasource_key`'s `min_length=1, max_length=120`; an account name past
# `AccountBase.name`'s `max_length=255` (storable — SQLite does not enforce VARCHAR(n), and the
# cashflow scope copies the column by name); and a nested filter value the config validator only
# ever checked with `isinstance(dict)`.
_FOURTH_SCOPE = "household"
_OVER_255 = "Household account " + "X" * 300
_OVER_120 = "m" * 300
_ODD_FILTERS: dict[str, Any] = {
    "exclude_internal": True,
    "limit": "ten",
    "note": {"deep": [1, None, "x"]},
}


def _scope(name: str, **overrides: Any) -> dict[str, Any]:
    """`ReportScope.as_dict()`'s eleven keys, as the planner stamps them."""
    stamped: dict[str, Any] = {
        "name": name,
        "excludes_internal_transfers": True,
        "excludes_duplicates": True,
        "excludes_own_counterparties": True,
        "excludes_cashflow_excluded_categories": True,
        "restricts_accounts": True,
        "account_ids": ["acc_current"],
        "account_names": ["Current account"],
        "unscoped_fields": [],
        "excluded_account_ids": [],
        "excluded_category_ids": [],
    }
    stamped.update(overrides)
    return stamped


def _question(key: str, metrics: list[str], scope: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {
        "datasource_key": key,
        "dimensions": ["month"],
        "metrics": metrics,
        "filters": {"exclude_internal": True},
        # ISO strings, as the planner writes them: a `date` does not survive `json.dumps`.
        "from_date": "2026-01-01",
        "to_date": "2026-01-31",
        "read_from_date": None,
        "read_to_date": None,
        "scope": scope,
        "data_from": None,
        "totals": {},
        "extremes": {},
        **extra,
    }


# The shape `build_report_render_payload` returns and `render_template` stores verbatim in
# `report_runs.output_json`: one ordinary widget; one whose stamp today's planner cannot write,
# carrying a key no field has any more; and one of the FIRST shape (#655: a six-key question, no
# `total_rows`, no `empty_reason`) — every field added since must default, or an archive that
# predates it never opens again.
_STORED_OUTPUT: dict[str, Any] = {
    "resolved_widgets": [
        {
            "widget_id": "w_ok",
            "widget_type": "table",
            "datasource_key": "income_vs_expense_trend",
            "dataset": [{"month": "2026-01", "income": 1.0, "expense": 2.0}],
            "total_rows": 1,
            "empty_reason": None,
            "question": _question(
                "income_vs_expense_trend", ["income", "expense"], _scope("cashflow")
            ),
        },
        {
            "widget_id": "w_odd",
            "widget_type": "table",
            "datasource_key": "",
            "dataset": [],
            "total_rows": 0,
            "empty_reason": "no_rows",
            "question": _question(
                "",
                [_OVER_120],
                _scope(_FOURTH_SCOPE, account_names=[_OVER_255], excluded_account_ids=[_OVER_255]),
                filters=_ODD_FILTERS,
                retired_field="a key the model no longer carries",
            ),
        },
        {
            "widget_id": "w_first",
            "widget_type": "table",
            "datasource_key": "income_vs_expense_trend",
            "dataset": [],
            "question": {
                "datasource_key": "income_vs_expense_trend",
                "dimensions": ["month"],
                "metrics": ["income"],
                "filters": {},
                "from_date": "2026-01-01",
                "to_date": "2026-01-31",
            },
        },
    ],
    "warnings": [],
    "fx_estimate_currencies": [],
}

# Only has to pass `validate_template_config`: nothing in `_to_render_response` joins the request's
# widgets to the payload, and the payload under test comes from the archive, not from this config.
_CONFIG: dict[str, Any] = {
    "layout": [{"widgetId": "w_ok", "x": 0, "y": 0, "w": 6, "h": 4}],
    "widgets": [
        {
            "id": "w_ok",
            "type": "table",
            "datasource": {
                "key": "income_vs_expense_trend",
                "dimensions": ["month"],
                "metrics": ["income", "expense"],
                "filters": {"exclude_internal": True},
            },
        }
    ],
}

_PERIOD: dict[str, Any] = {
    "from_date": "2026-01-01",
    "to_date": "2026-01-31",
    "locale": "en",
    "runtime_filters": {},
}


async def _seed_archived_run(db: AsyncSession) -> None:
    """One archived run in `report_runs`, the rows `render_template` writes, seeded by hand."""
    user = AuthUser(username="q_stamp", password_hash="dummy_hash")
    db.add(user)
    await db.flush()
    db.add(
        ReportTemplate(
            id=TEMPLATE_ID,
            user_id=user.id,
            name="Q",
            description="",
            category="cashflow",
            config_json=_CONFIG,
        )
    )
    await db.flush()
    db.add(
        ReportRun(id=RUN_ID, template_id=TEMPLATE_ID, params_json=_PERIOD, output_json=_STORED_OUTPUT)
    )
    await db.commit()


async def _the_archive_reader(*, db: AsyncSession, **_asked: Any) -> dict[str, Any]:
    """Stands where the planner stands and hands `_to_render_response` the STORED row.

    No route reads `report_runs.output_json` back today — `render_template` and the demo seed write
    it, nothing reads it — so this does what the first reader will do. The COLUMN is selected, not
    the ORM object, so the dict is what SQLite gives back and not the one this file built.
    """
    row = await db.execute(select(ReportRun.output_json).where(ReportRun.id == RUN_ID))
    return row.scalar_one()


@pytest.mark.asyncio
async def test_an_archived_stamp_the_planner_would_not_write_today_still_reads_back(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """THE ACCEPTANCE, as a LIST through the endpoint, beside an ordinary widget.

    A check on the model proves the stamp can be built and nothing about the way out. Under a bound
    `_to_render_response` raises on the odd widget, the catch-all handler answers 500 for the WHOLE
    render, and the test client re-raises the error — either way the status line is not reached.
    """

    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)
    monkeypatch.setattr(
        "app.api.v1.endpoints.reports.build_report_render_payload", _the_archive_reader
    )
    await _seed_archived_run(db_session)

    response = await client.post(
        "/api/v1/reports/preview", json={**_PERIOD, "config_json": _CONFIG}
    )

    assert response.status_code == 200, response.text
    widgets = {w["widget_id"]: w for w in response.json()["resolved_widgets"]}
    assert set(widgets) == {"w_ok", "w_odd", "w_first"}, (
        "one odd stamp did not take the widgets beside it down"
    )

    odd = widgets["w_odd"]["question"]
    assert odd["scope"]["name"] == _FOURTH_SCOPE, "reported as stored: a fourth name, not refused"
    assert odd["scope"]["account_names"] == [_OVER_255], "the full stored name, not a truncation"
    assert odd["scope"]["excluded_account_ids"] == [_OVER_255]
    assert odd["datasource_key"] == "" and odd["metrics"] == [_OVER_120]
    assert odd["filters"] == _ODD_FILTERS, "what was ASKED, verbatim, the nested value included"

    ok = widgets["w_ok"]
    assert ok["question"]["scope"]["name"] == "cashflow"
    assert [row["month"] for row in ok["dataset"]] == ["2026-01"], "the ordinary widget arrives whole"

    first = widgets["w_first"]
    assert first["question"]["scope"] is None, "a stamp that predates the scope opens without one"
    assert first["total_rows"] is None and first["empty_reason"] is None

    # INSTRUMENT. The stored dict carries no `drilldown_supported`; the served one does, stamped by
    # `_to_render_response` — so the payload went through the read model and was not echoed.
    assert ok["drilldown_supported"] is True
    assert widgets["w_odd"]["drilldown_supported"] is False


_BOUND_KINDS = (
    "ge", "gt", "le", "lt", "min_length", "max_length", "pattern", "allow_inf_nan", "strict"
)


def _nodes(annotation: Any) -> Iterator[Any]:
    """The annotation and everything under it. `list[X] | None` yields itself, `list[X]`, `X` and
    `NoneType`; `Annotated[str, MaxLen(255)]` yields the marker too — where a nested bound lives."""
    yield annotation
    for arg in typing.get_args(annotation):
        yield from _nodes(arg)


@pytest.mark.parametrize("model", [ReportWidgetScope, ReportWidgetQuestion, ReportResolvedWidget])
def test_the_stamp_models_carry_no_bound_no_literal_and_no_validator(model: type[BaseModel]) -> None:
    """Fails the DAY a bound is written, not the day an archived row trips it — on every kind of
    bound, including the ones the fixture above did not think of, and on the tidy-up the schema
    warns against: `name` typed as a Literal of the three scopes the planner writes today."""
    decorators = model.__pydantic_decorators__
    assert not decorators.field_validators and not decorators.model_validators, (
        f"{model.__name__} validates; a read model only reports"
    )
    for name, field in model.model_fields.items():
        nodes = [*field.metadata, *_nodes(field.annotation)]
        bounds = {
            kind: getattr(node, kind)
            for node in nodes
            for kind in _BOUND_KINDS
            if getattr(node, kind, None) is not None
        }
        assert not bounds, (
            f"{model.__name__}.{name} carries {bounds} — one archived stamp outside it 500s every widget"
        )
        literals = [node for node in nodes if typing.get_origin(node) is typing.Literal]
        assert not literals, (
            f"{model.__name__}.{name} is a Literal — an archived stamp with another value 500s the list"
        )
