"""Tests for F7: manual assets & liabilities + net-worth inclusion."""
from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.manual_asset import ManualAsset, ManualAssetValuation
from app.models.net_worth_snapshot import NetWorthSnapshot


@pytest.mark.asyncio
async def test_manual_asset_crud_and_classification(client: AsyncClient) -> None:
    """Create an asset and a liability; is_liability is derived from kind."""
    resp = await client.post(
        "/api/v1/assets",
        json={"name": "House", "kind": "property", "current_value": 400000.0},
    )
    assert resp.status_code == 201, resp.text
    asset = resp.json()
    assert asset["is_liability"] is False
    assert asset["last_valued"] is not None

    resp = await client.post(
        "/api/v1/assets",
        json={"name": "Mortgage", "kind": "mortgage", "current_value": 280000.0},
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["is_liability"] is True

    listed = (await client.get("/api/v1/assets")).json()
    assert {a["name"] for a in listed} == {"House", "Mortgage"}


@pytest.mark.asyncio
async def test_manual_asset_summary(client: AsyncClient) -> None:
    """Summary nets assets against liabilities."""
    await client.post("/api/v1/assets", json={"name": "Car", "kind": "vehicle", "current_value": 20000.0})
    await client.post("/api/v1/assets", json={"name": "Loan", "kind": "loan", "current_value": 5000.0})

    summary = (await client.get("/api/v1/assets/summary")).json()
    assert summary["total_assets"] == pytest.approx(20000.0)
    assert summary["total_liabilities"] == pytest.approx(5000.0)
    assert summary["net"] == pytest.approx(15000.0)
    assert summary["asset_count"] == 1
    assert summary["liability_count"] == 1
    assert summary["unconvertible_currencies"] == []


@pytest.mark.asyncio
async def test_manual_asset_summary_withholds_a_total_it_cannot_convert(
    client: AsyncClient,
) -> None:
    """It used to answer 100000 for a flat priced in AUD, with a flag beside it — the finding
    behind #166 read "valued 1:1 as EUR … the summary must self-declare that". A flag next to a
    confident number is what the reader ends up believing, and this one was wrong by whatever the
    AUD rate would have been.

    The COUNTS survive: how many assets there are is a fact this endpoint can still answer, and
    withholding it would hide what the reader came for. Only the money is absent, with the
    currency named beside it."""
    await client.post(
        "/api/v1/assets",
        json={"name": "Overseas flat", "kind": "property", "current_value": 100000.0, "currency": "AUD"},
    )

    summary = (await client.get("/api/v1/assets/summary")).json()
    assert summary["total_assets"] is None
    assert summary["net"] is None
    assert summary["asset_count"] == 1, "the count is still answerable"
    assert summary["unconvertible_currencies"] == ["AUD"]


@pytest.mark.asyncio
async def test_manual_asset_valuation_history(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Creating seeds a valuation; a newer valuation updates current_value."""
    created = (
        await client.post(
            "/api/v1/assets",
            json={"name": "Art", "kind": "valuable", "current_value": 1000.0},
        )
    ).json()
    asset_id = created["id"]

    # Creation seeds one valuation.
    history = (await client.get(f"/api/v1/assets/{asset_id}/valuations")).json()
    assert len(history) == 1

    # A newer observation (distinct future date) updates the current value.
    resp = await client.post(
        f"/api/v1/assets/{asset_id}/valuations",
        json={"as_of": "2030-01-01", "value": 1500.0},
    )
    assert resp.status_code == 201, resp.text

    refreshed = (await client.get("/api/v1/assets")).json()
    art = next(a for a in refreshed if a["id"] == asset_id)
    assert art["current_value"] == pytest.approx(1500.0)

    rows = (
        await db_session.execute(
            select(ManualAssetValuation).where(ManualAssetValuation.asset_id == asset_id)
        )
    ).scalars().all()
    assert len(rows) == 2


@pytest.mark.asyncio
async def test_manual_assets_counted_in_net_worth(db_session: AsyncSession) -> None:
    """Assets add to and liabilities subtract from the net-worth snapshot."""
    from app.services.sync_service import record_net_worth_snapshot

    db_session.add_all(
        [
            ManualAsset(id="ast_house", name="House", kind="property", current_value=400000.0, currency="EUR", is_active=True),
            ManualAsset(id="ast_mort", name="Mortgage", kind="mortgage", current_value=280000.0, currency="EUR", is_active=True),
        ]
    )
    await db_session.flush()

    await record_net_worth_snapshot(db_session)
    await db_session.commit()

    snapshots = list((await db_session.execute(select(NetWorthSnapshot))).scalars().all())
    assert len(snapshots) == 1
    # 400000 asset - 280000 liability = 120000 net contribution.
    assert snapshots[0].total_balance == pytest.approx(120000.0)


@pytest.mark.asyncio
async def test_the_list_carries_the_newest_observation_date(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Each row says WHEN its value applies to, not when somebody last typed one.

    `last_valued` is stamped with today on every write, whatever date the observation carries, so
    it cannot answer how old a figure is — and that is the question her panel 35d asks of the whole
    list at once. The newest `as_of` can, and one index lookup per row is what it costs.
    """
    made = await client.post(
        "/api/v1/assets",
        json={"name": "Family home", "kind": "property", "current_value": 385000.0},
    )
    assert made.status_code == 201
    asset_id = made.json()["id"]

    # Creating one with a value records an observation dated TODAY, so a fresh row already has an
    # answer — measured rather than assumed: the first draft of this test expected null here.
    fresh = next(a for a in (await client.get("/api/v1/assets")).json() if a["id"] == asset_id)
    assert fresh["latest_as_of"] == today_local().isoformat()

    # THE NEWEST, NOT THE LAST WRITTEN, which is the whole property. Two older observations go in
    # after the creation's, in reverse order, and neither may drag the answer backwards.
    for as_of, value in (("2026-01-15", 385000.0), ("2024-03-01", 360000.0)):
        added = await client.post(
            f"/api/v1/assets/{asset_id}/valuations", json={"as_of": as_of, "value": value}
        )
        assert added.status_code in (200, 201)

    row = next(a for a in (await client.get("/api/v1/assets")).json() if a["id"] == asset_id)
    assert row["latest_as_of"] == today_local().isoformat()

    # An asset with no dated observation at all says null rather than guessing one.
    bare = ManualAsset(id="ast_bare", name="Nothing dated", kind="other_asset", current_value=0.0)
    db_session.add(bare)
    await db_session.commit()
    empty = next(a for a in (await client.get("/api/v1/assets")).json() if a["id"] == "ast_bare")
    assert empty["latest_as_of"] is None
