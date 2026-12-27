"""An earlier version of a saved report can be put back.

`restore_template_version` keeps the state it leaves and the state it brings back, two calls to
`_append_version_snapshot` in one request, each numbering its row `max(version_no) + 1` by a query.
The session does not autoflush (`AsyncSessionLocal`, as the suite's), so the second read did not see
the first row: both took the same number, the unique constraint
`uq_report_template_versions_template_version` refused the commit, and Restore in the versions
dialog failed every time (409). No test called the endpoint. Found by the functional audit of
13 November 2026.
"""

from __future__ import annotations

import copy

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.auth import AuthUser

pytestmark = pytest.mark.asyncio

FIRST = {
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
SECOND = copy.deepcopy(FIRST)
SECOND["widgets"][0]["datasource"]["metrics"] = ["income", "expense", "net"]


def _metrics(config: dict) -> list[str]:
    return config["widgets"][0]["datasource"]["metrics"]


async def test_an_earlier_version_is_put_back_and_the_restore_can_be_undone(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def _not_set_up(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _not_set_up)
    db_session.add(AuthUser(username="restore_owner", password_hash="dummy_hash"))
    await db_session.commit()

    created = await client.post(
        "/api/v1/reports/templates",
        json={"name": "Restorable", "description": "v1", "config_json": FIRST},
    )
    assert created.status_code == 201, created.text
    template = f"/api/v1/reports/templates/{created.json()['id']}"
    changed = await client.patch(template, json={"config_json": SECOND})
    assert changed.status_code == 200, changed.text
    closed = await client.post(f"{template}/versions")
    assert closed.status_code == 201 and closed.json()["version_no"] == 2, closed.text

    restored = await client.post(f"{template}/versions/1/restore")

    assert restored.status_code == 200, restored.text
    assert _metrics(restored.json()["config_json"]) == _metrics(FIRST)
    numbers = sorted(v["version_no"] for v in (await client.get(f"{template}/versions")).json())
    # The state left behind and the state brought back each have a resting point of their own.
    assert numbers == [1, 2, 3, 4], numbers

    # And the restore is itself undoable from the same list: version 3 is the state it left...
    undone = await client.post(f"{template}/versions/3/restore")
    assert undone.status_code == 200, undone.text
    assert _metrics(undone.json()["config_json"]) == _metrics(SECOND)
    # ...and version 4 the state it brought back.
    again = await client.post(f"{template}/versions/4/restore")
    assert again.status_code == 200, again.text
    assert _metrics(again.json()["config_json"]) == _metrics(FIRST)
