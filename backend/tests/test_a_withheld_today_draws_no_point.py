"""A net worth that cannot be measured today draws no point for today (#1719).

When today's live figure is withheld (a balance in a currency with no rate), the history chart
took the snapshot stored earlier that day as today's point, so the chart showed a figure where the
headline shows a dash; the dashboard's own series kept a null point on today's date.
"""
from __future__ import annotations

from datetime import timedelta

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from app.models.net_worth_snapshot import NetWorthSnapshot


async def _ledger(db: AsyncSession, *, withheld: bool) -> None:
    today = today_local()
    db.add(Account(id="acc-1719-eur", iban="NL00TEST0001719001", name="Current", balance=1000.0,
                   currency="EUR", is_active=True, is_manual=True, manual_account_kind="checking"))
    if withheld:
        db.add(Account(id="acc-1719-xau", iban="NL00TEST0001719002", name="Gold", balance=5.0,
                       currency="XAU", is_active=True, is_manual=True, manual_account_kind="checking"))
    db.add_all([
        NetWorthSnapshot(snapshot_date=today - timedelta(days=1), total_balance=1200.0),
        NetWorthSnapshot(snapshot_date=today, total_balance=1234.0),
    ])
    await db.commit()


async def _days(client: AsyncClient, path: str) -> list[str]:
    response = await client.get(path)
    assert response.status_code == 200, response.text
    return [str(point["date"]) for point in response.json()]


async def test_the_history_chart_has_no_point_for_a_withheld_today(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _ledger(db_session, withheld=True)
    days = await _days(client, "/api/v1/dashboard/net-worth-history")
    assert today_local().isoformat() not in days
    assert (today_local() - timedelta(days=1)).isoformat() in days


async def test_the_dashboard_series_has_no_point_for_a_withheld_today(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _ledger(db_session, withheld=True)
    start = (today_local() - timedelta(days=7)).isoformat()
    days = await _days(client, f"/api/v1/dashboard/networth?from_date={start}")
    assert today_local().isoformat() not in days


async def test_a_measured_today_is_still_the_live_point(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _ledger(db_session, withheld=False)
    response = await client.get("/api/v1/dashboard/net-worth-history")
    today = [p for p in response.json() if str(p["date"]) == today_local().isoformat()]
    assert len(today) == 1 and today[0]["balance"] is not None
