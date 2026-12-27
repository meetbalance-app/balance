"""Scenario planning left the app (#1392), and nothing answers for a scenario any more.

The owner's decision of 2 October 2026: the feature goes — the screen, the routes and the logic.
Its tables stayed one release so a rollback found them, and went with migration `975cf049d1bf`
(#1911, `test_migration_drop_scenario_tables.py`). These cases hold that no route, field or tool
answers for a scenario, and that a scenario named in an old bookmark changes no figure.
"""
from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient

from app.main import app
from app.services.assistant_agent import _system_prompt

# Every name the feature put on the wire: its routes' parameter and the fields the dashboard and
# the report archive carried for it.
_SCENARIO_WIRE_NAMES = {
    "scenario_id",
    "scenario_name",
    "is_scenario",
    "baseline_spent",
    "simulated_extra",
    "baseline_value",
    "simulated_value",
}


@pytest.mark.asyncio
async def test_the_scenario_routes_are_gone(client: AsyncClient) -> None:
    assert (await client.get("/api/v1/scenarios")).status_code == 404
    created = await client.post("/api/v1/scenarios", json={"name": "Lower rent"})
    assert created.status_code in (404, 405), created.text


def test_no_route_parameter_or_field_names_a_scenario() -> None:
    spec = app.openapi()
    assert not [path for path in spec["paths"] if "scenario" in path]
    assert "scenarios" not in {tag["name"] for tag in spec.get("tags", [])}
    parameters = {
        parameter["name"]
        for operations in spec["paths"].values()
        for operation in operations.values()
        if isinstance(operation, dict)
        for parameter in operation.get("parameters", [])
    }
    assert not parameters & _SCENARIO_WIRE_NAMES
    fields = {
        (schema_name, field)
        for schema_name, schema in spec["components"]["schemas"].items()
        for field in schema.get("properties", {})
        if field in _SCENARIO_WIRE_NAMES
    }
    assert not fields
    assert not [name for name in spec["components"]["schemas"] if name.startswith("Scenario")]


@pytest.mark.asyncio
async def test_a_scenario_in_an_old_bookmark_changes_no_figure(client: AsyncClient) -> None:
    """A dashboard URL saved while the sandbox existed carries `scenario_id`; it is ignored now,
    where an unknown one answered 404 and a known one replaced the headline figures."""
    plain = await client.get("/api/v1/dashboard/summary")
    stale = await client.get("/api/v1/dashboard/summary", params={"scenario_id": "scn_gone"})
    assert plain.status_code == 200, plain.text
    assert stale.status_code == 200, stale.text
    for figure in ("net_worth", "total_income_month", "total_expenses_month", "cashflow_month"):
        assert stale.json()[figure] == plain.json()[figure]


def test_the_copilot_offers_no_scenarios_tool() -> None:
    prompt = _system_prompt("en", date(2026, 10, 2), [], [], share_transactions=False)
    assert "`scenarios`" not in prompt
    assert '"tool":"scenarios"' not in prompt
