"""An asset holds one valuation per day (#1978).

`update_asset` wrote a valuation dated today for every new value, beside the one today already
held: creating an item seeds one, so a value typed the same day made two. The two endpoints that
read "the one on that date" then answered 500 (`MultipleResultsFound`): adding a valuation for that
day, and moving another valuation onto it. A new value now replaces what its day holds, and a day
an earlier version doubled heals on its next write. Net worth on that day counted the newest of the
two and counts the one that is left: the value typed last, either way.
"""
from __future__ import annotations

from datetime import timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import MONEY_EPSILON
from app.core.timezone import now_utc, today_local
from app.models.manual_asset import ManualAssetValuation
from app.services import net_worth_history

pytestmark = pytest.mark.asyncio


async def _asset(client: AsyncClient) -> str:
    """A house worth 1000; creating it seeds a valuation dated today."""
    created = await client.post(
        "/api/v1/assets", json={"name": "House", "kind": "property", "current_value": 1000.0}
    )
    assert created.status_code == 201, created.text
    return str(created.json()["id"])


async def test_a_new_value_and_a_valuation_on_the_same_day_leave_one_row(client: AsyncClient) -> None:
    asset_id = await _asset(client)
    today = today_local().isoformat()

    patched = await client.patch(f"/api/v1/assets/{asset_id}", json={"current_value": 1100.0})
    assert patched.status_code == 200, patched.text
    after_patch = (await client.get(f"/api/v1/assets/{asset_id}/valuations")).json()
    added = await client.post(
        f"/api/v1/assets/{asset_id}/valuations", json={"as_of": today, "value": 1200.0}
    )
    assert added.status_code == 201, added.text
    assert [(row["as_of"], row["value"]) for row in after_patch] == [(today, 1100.0)]

    history = await client.get(f"/api/v1/assets/{asset_id}/valuations")
    assert history.status_code == 200, history.text
    assert [(row["as_of"], row["value"]) for row in history.json()] == [(today, 1200.0)]
    asset = next(a for a in (await client.get("/api/v1/assets")).json() if a["id"] == asset_id)
    assert float(asset["current_value"]) == pytest.approx(1200.0)


async def test_a_new_value_replaces_today_and_leaves_an_earlier_day(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    asset_id = await _asset(client)
    yesterday = (today_local() - timedelta(days=1)).isoformat()
    added = await client.post(
        f"/api/v1/assets/{asset_id}/valuations", json={"as_of": yesterday, "value": 900.0}
    )
    assert added.status_code == 201, added.text

    for value in (1100.0, 1150.0):
        patched = await client.patch(f"/api/v1/assets/{asset_id}", json={"current_value": value})
        assert patched.status_code == 200, patched.text

    history = (await client.get(f"/api/v1/assets/{asset_id}/valuations")).json()
    assert [(row["as_of"], row["value"]) for row in history] == [
        (today_local().isoformat(), 1150.0),
        (yesterday, 900.0),
    ]
    # Net worth on each day: the value typed last that day, and the day before as it was.
    holding = next(h for h in await net_worth_history.load_holdings(db_session) if h.observed)
    assert len(holding.observed) == 2
    for day, value in ((today_local(), 1150.0), (today_local() - timedelta(days=1), 900.0)):
        parts = holding.exact_on(day)
        assert parts is not None and parts[0] is not None
        assert float(parts[0].amount) == pytest.approx(value, abs=MONEY_EPSILON)


async def test_a_day_an_earlier_version_doubled_answers_and_heals(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Two rows on one day, as `update_asset` left them: adding a value for that day replaces
    both, and moving another valuation onto a doubled day is refused like any taken date."""
    asset_id = await _asset(client)
    doubled = today_local() - timedelta(days=3)
    for n, value in enumerate((950.0, 975.0)):
        db_session.add(
            ManualAssetValuation(
                id=f"val_doubled_{n}", asset_id=asset_id, as_of=doubled, value=value,
                source="manual", created_at=now_utc(),
            )
        )
    await db_session.commit()
    moved = await client.post(
        f"/api/v1/assets/{asset_id}/valuations",
        json={"as_of": (doubled - timedelta(days=1)).isoformat(), "value": 940.0},
    )
    assert moved.status_code == 201, moved.text

    clash = await client.patch(
        f"/api/v1/assets/{asset_id}/valuations/{moved.json()['id']}",
        json={"as_of": doubled.isoformat()},
    )
    assert clash.status_code == 409, clash.text

    healed = await client.post(
        f"/api/v1/assets/{asset_id}/valuations", json={"as_of": doubled.isoformat(), "value": 990.0}
    )
    assert healed.status_code == 201, healed.text
    db_session.expire_all()
    on_the_day = (
        await db_session.execute(
            select(ManualAssetValuation.value).where(
                ManualAssetValuation.asset_id == asset_id, ManualAssetValuation.as_of == doubled
            )
        )
    ).scalars().all()
    assert on_the_day == [990.0]
