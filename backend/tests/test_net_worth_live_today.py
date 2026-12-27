"""S4: "net worth today" must be LIVE everywhere, not a stale morning snapshot.

get_net_worth_history (the history chart) and report_planner's net-worth series read
NetWorthSnapshot.total_balance raw; when a today-dated snapshot exists but net-worth state
changed intra-day (before the next sync), that stored figure is stale while the dashboard
headline is live — so a same-day chart / report PDF contradicted the headline. All three
"net worth today" figures must agree. The chart's points are `Money` in the base (#1849), with
EUR and with USD as the base; the report's rows are floats until its own conversion.
"""
from datetime import timedelta

import pytest

from app.api.v1.endpoints.dashboard_trends import get_net_worth_history
from app.core.constants import MONEY_EPSILON
from app.core.timezone import today_local
from app.models.account import Account
from app.models.exchange_rate import ExchangeRate
from app.models.net_worth_snapshot import NetWorthSnapshot
from app.services import report_planner
from app.services.sync_service import compute_net_worth_eur
from tests.conftest import USD_QUOTE, USD_RATE, BaseCurrency


@pytest.mark.asyncio
async def test_net_worth_today_is_live_in_history_and_report(db_session, base_currency: BaseCurrency):
    today = today_local()
    db_session.add(ExchangeRate(currency="USD", rate=USD_RATE, quote=str(USD_QUOTE), source="ecb"))
    # Live net worth = one active EUR account of 95,000 (no other components).
    db_session.add(
        Account(
            id="acc_live", iban="NL00LIVE000000001", name="Main", balance=95000.0,
            currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    # A STALE today-dated snapshot (a sync ran earlier today at 100,000; net-worth state has
    # since changed) plus a genuine prior-day snapshot that must stay untouched.
    db_session.add_all(
        [
            NetWorthSnapshot(snapshot_date=today, total_balance=100000.0),
            NetWorthSnapshot(snapshot_date=today - timedelta(days=30), total_balance=90000.0),
        ]
    )
    await db_session.commit()

    live = await compute_net_worth_eur(db_session)
    # oracle: live, not the 100k snapshot
    assert live == pytest.approx(base_currency.of(95000.0), abs=MONEY_EPSILON)

    # (1) History chart: today's point is the LIVE figure; the prior snapshot is untouched.
    points = await get_net_worth_history(db=db_session)
    today_point = next(p for p in points if p.date == today)
    prior_point = next(p for p in points if p.date == today - timedelta(days=30))
    assert today_point.balance is not None and prior_point.balance is not None
    assert float(today_point.balance.amount) == base_currency.of(95000.0)  # not 100000
    assert float(prior_point.balance.amount) == 90000.0  # historical, in the base, unchanged

    # (2) Report-builder net-worth series: today's row matches the live headline.
    rows = await report_planner._dataset_net_worth_history(
        db=db_session,
        from_date=today - timedelta(days=60),
        to_date=today,
        dimensions=["date"],
        metrics=["net_worth"],
    )
    today_row = next(r for r in rows if r["date"] == today.isoformat())
    assert today_row["net_worth"] == pytest.approx(live, abs=MONEY_EPSILON)   # 95000, not 100000


@pytest.mark.asyncio
async def test_the_report_series_ends_on_today_before_the_days_snapshot_exists(
    db_session, base_currency: BaseCurrency
):
    """#1338: the live value only REPLACED a snapshot dated today, so before the day's sync the
    report's series ended a day early — and a month without a snapshot yet was missing — while the
    dashboard's history adds today's point in exactly that case. It is not a snapshot, so it counts
    as none."""
    today = today_local()
    db_session.add(
        Account(
            id="acc_live2", iban="NL00LIVE000000002", name="Main", balance=95000.0,
            currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    db_session.add(NetWorthSnapshot(snapshot_date=today - timedelta(days=30), total_balance=90000.0))
    db_session.add(ExchangeRate(currency="USD", rate=USD_RATE, quote=str(USD_QUOTE), source="ecb"))
    await db_session.commit()
    live = await compute_net_worth_eur(db_session)

    rows = await report_planner._dataset_net_worth_history(
        db=db_session,
        from_date=today - timedelta(days=60),
        to_date=today,
        dimensions=["date"],
        metrics=["net_worth", "snapshot_count"],
    )
    today_row = next(r for r in rows if r["date"] == today.isoformat())
    assert today_row["net_worth"] == pytest.approx(live, abs=MONEY_EPSILON)
    assert today_row["snapshot_count"] == 0

    # And the dashboard's own history agrees on the last point.
    points = await get_net_worth_history(db=db_session)
    assert points[-1].date == today and points[-1].balance is not None
    assert float(points[-1].balance.amount) == pytest.approx(today_row["net_worth"], abs=MONEY_EPSILON)
