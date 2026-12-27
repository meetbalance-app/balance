"""A quarterly or yearly schedule can be SAVED, not only accepted.

The API has accepted `previous_quarter` and `previous_year` since 31 August (section 24: the window
follows the rhythm), while the table's CHECK still names the retired `month_to_date` and
`year_to_date` — so a quarterly schedule passed validation and died on the INSERT. No test wrote
one: the 409 test is refused before the row, and the rhythm tests never touch the database.
"""

from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.auth import AuthUser
from app.models.report_template import ReportTemplate

_CONFIG = {
    "layout": [{"widgetId": "w1", "x": 0, "y": 0, "w": 12, "h": 4}],
    "widgets": [
        {
            "id": "w1",
            "type": "table",
            "datasource": {"key": "top_merchants", "dimensions": ["merchant"], "metrics": ["amount"]},
        }
    ],
}


async def _open_api_without_auth(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _not_setup)


@pytest.mark.parametrize("rhythm", ["previous_quarter", "previous_year"])
async def test_a_quarterly_or_yearly_schedule_reaches_the_table(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, rhythm: str
) -> None:
    await _open_api_without_auth(monkeypatch)
    db_session.add(AuthUser(username=f"rhythm_{rhythm}", password_hash="dummy_hash"))
    await db_session.flush()
    owner_id = (await db_session.execute(select(AuthUser.id))).scalars().first()
    db_session.add(
        ReportTemplate(
            id=f"tpl_{rhythm}",
            user_id=owner_id,
            name="Cashflow",
            config_json=_CONFIG,
            is_system=False,
            is_favorite=False,
        )
    )
    await db_session.commit()

    created = await client.post(
        "/api/v1/reports/subscriptions",
        json={
            "name": "Every so often",
            "recipient_email": "a@b.com",
            "template_id": f"tpl_{rhythm}",
            "report_format": "pdf",
            "period_strategy": rhythm,
        },
    )
    assert created.status_code == 201, created.text
    assert created.json()["period_strategy"] == rhythm
