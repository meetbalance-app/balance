"""The net-worth percentage points the way net worth moved, whatever the sign of the start (#1623).

`get_summary` divided the change by the starting net worth itself. Below zero -- debts that
outweigh what is owned -- that turned the sign round: from -10,000 to -8,000 is 2,000 better and
came out as -20%. The phone's pill takes its arrow and its tone from that sign and the health
score's month branch scores it, so a recovery read as a fall on both. The desktop card was right
only because its arrow reads the amount.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from app.models.net_worth_snapshot import NetWorthSnapshot


async def _two_readings(db_session: AsyncSession, *, start: float, end: float) -> tuple[date, date]:
    """Last month, closed on every calendar day, with a stored reading on each side of it.

    The day before it began is the start the change is measured from; its last day is the end.
    """
    period_to = today_local().replace(day=1) - timedelta(days=1)
    period_from = period_to.replace(day=1)
    db_session.add_all(
        [
            NetWorthSnapshot(snapshot_date=period_from - timedelta(days=1), total_balance=start),
            NetWorthSnapshot(snapshot_date=period_to, total_balance=end),
        ]
    )
    await db_session.flush()
    return period_from, period_to


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("start", "end", "pct"),
    [
        pytest.param(-10_000.0, -8_000.0, 20.0, id="below-zero-and-better"),
        pytest.param(-10_000.0, -12_000.0, -20.0, id="below-zero-and-worse"),
        # Across zero the figure stays, as the statement rows and the health trend keep theirs.
        pytest.param(-1_000.0, 1_000.0, 200.0, id="across-zero"),
        pytest.param(10_000.0, 8_000.0, -20.0, id="above-zero-as-before"),
    ],
)
async def test_the_percentage_points_the_way_net_worth_moved(
    client: AsyncClient, db_session: AsyncSession, start: float, end: float, pct: float
) -> None:
    period_from, period_to = await _two_readings(db_session, start=start, end=end)

    resp = await client.get(
        "/api/v1/dashboard/summary",
        params={"from_date": period_from.isoformat(), "to_date": period_to.isoformat()},
    )

    assert resp.status_code == 200
    payload = resp.json()
    assert payload["net_worth_delta_month"] == pytest.approx(end - start)
    assert payload["net_worth_delta_pct"] == pytest.approx(pct)


@pytest.mark.asyncio
async def test_a_young_ledger_recovering_below_zero_scores_as_growth(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The health score's month branch reads the same field, and on a ledger younger than a month
    it is the branch that answers: the trend needs a whole month under it. At -20% a recovery
    scored 2 of 25, the worst band; at +20% it scores the full 25."""
    opened = today_local().replace(day=1) - timedelta(days=1)
    db_session.add_all(
        [
            # The first reading, taken the day the account was linked, so it already holds the
            # account: no late entry to add, and no day before it to calculate.
            NetWorthSnapshot(snapshot_date=opened, total_balance=-10_000.0),
            Account(
                id="acc_nw_pct_sign",
                iban="NL00NWPCT0000000001",
                name="Below zero",
                balance=-8_000.0,
                currency="EUR",
                is_active=True,
                is_manual=False,
                created_at=datetime.combine(opened, time(12)),
            ),
        ]
    )
    await db_session.flush()

    resp = await client.get("/api/v1/dashboard/financial-health")

    assert resp.status_code == 200
    networth = next(c for c in resp.json()["components"] if c["key"] == "networth")
    assert networth["measured_kind"] == "delta_pct", "the month branch did not answer"
    assert networth["measured"] == pytest.approx(20.0)
    assert networth["score"] == pytest.approx(25.0)
