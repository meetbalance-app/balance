"""The limits ADR-0038 names, pinned as limits and not as properties (#1634).

A stored snapshot is one number: it does not say which parts it held. The late entry of
`net_worth_history.resolve` adds every part created after a stored day whose value on that day was
already known, and deleting a part is final and leaves no row behind. So a part deleted and entered
again with a value dated before a stored day is added on top of a snapshot that measured it once
already. The probes of #1634 on a copy of production found no such case, and ADR-0038 names it as
a limit rather than guarding against it.

The day a deletion leaves a dated record, or an entry can say which part it replaces, this test
goes red on purpose: change the limit in ADR-0038 in the same commit.

Money stays Float (ADR-0003): every comparison of a figure is within `MONEY_EPSILON`.
"""
from __future__ import annotations

from datetime import date, datetime

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints._dashboard_helpers import _net_worth_as_of_in_base
from app.core.constants import MONEY_EPSILON
from app.core.timezone import today_local
from app.models.investment import Investment
from app.models.manual_asset import ManualAsset
from app.models.net_worth_snapshot import NetWorthSnapshot

#: The stored day both parts were measured on.
_STORED_DAY = date(2026, 5, 31)
#: When the first pension and house were entered, well before that day.
_ENTERED = datetime(2026, 1, 15, 12)
#: The pension statement, read in for the first pension and again for the second: one row, dated
#: before the stored day. The column names are the file format's own (`investments.upo_import`).
_UPO_FILE = b"datum,opgebouwd_kapitaal\n2026-01-01,40000.00\n"


@pytest.mark.asyncio
async def test_a_part_deleted_and_entered_again_counts_twice_on_a_stored_day(
    db_session: AsyncSession, client: AsyncClient
) -> None:
    """A pension of 40,000 and a house of 200,000, both in the snapshot of 31 May 2026. Each is
    deleted and entered again the way the Investments and Assets tabs enter one: created today,
    then given the value it had before 31 May, the pension by reading the same UPO file in again.
    Today counts each once; 31 May counts each twice."""
    db_session.add_all(
        [
            Investment(id="inv_1634_pension", name="Pension", kind="pension",
                       current_value=40_000.0, currency="EUR", is_active=True,
                       created_at=_ENTERED),
            ManualAsset(id="ast_1634_house", name="House", kind="property",
                        current_value=200_000.0, currency="EUR", is_active=True,
                        created_at=_ENTERED),
            NetWorthSnapshot(snapshot_date=_STORED_DAY, total_balance=240_000.0),
        ]
    )
    await db_session.commit()

    async def read_the_upo_file(investment_id: str) -> None:
        response = await client.post(
            f"/api/v1/investments/{investment_id}/upo-import",
            files={"file": ("upo.csv", _UPO_FILE, "text/csv")},
        )
        assert response.status_code == 201, response.text

    async def value_the_house(asset_id: str) -> None:
        response = await client.post(
            f"/api/v1/assets/{asset_id}/valuations",
            json={"as_of": "2020-06-01", "value": 200_000.0},
        )
        assert response.status_code == 201, response.text

    async def stored_day() -> float | None:
        value, as_of = await _net_worth_as_of_in_base(db_session, _STORED_DAY)
        assert as_of == _STORED_DAY, "a stored day answers with its own date"
        return None if value is None else float(value.amount)

    await read_the_upo_file("inv_1634_pension")
    await value_the_house("ast_1634_house")
    # Both were there when 31 May was measured: no late entry, the snapshot alone.
    assert await stored_day() == pytest.approx(240_000.0, abs=MONEY_EPSILON)

    assert (await client.delete("/api/v1/investments/inv_1634_pension")).status_code == 200
    pension = await client.post(
        "/api/v1/investments",
        json={"name": "Pension", "kind": "pension", "current_value": 40_000.0},
    )
    assert pension.status_code == 201, pension.text
    await read_the_upo_file(pension.json()["id"])
    # The new pension is a late entry, and nothing says the snapshot held the old one.
    assert await stored_day() == pytest.approx(280_000.0, abs=MONEY_EPSILON)

    assert (await client.delete("/api/v1/assets/ast_1634_house")).status_code == 200
    house = await client.post(
        "/api/v1/assets", json={"name": "House", "kind": "property", "current_value": 200_000.0}
    )
    assert house.status_code == 201, house.text
    await value_the_house(house.json()["id"])
    assert await stored_day() == pytest.approx(480_000.0, abs=MONEY_EPSILON)

    # Today holds each once: the second count is the stored day's alone.
    live, _as_of = await _net_worth_as_of_in_base(db_session, today_local())
    assert live is not None and float(live.amount) == pytest.approx(240_000.0, abs=MONEY_EPSILON)
