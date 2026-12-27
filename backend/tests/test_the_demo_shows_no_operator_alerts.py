"""The demo's first alerts were false for the product it shows (#1360).

"No off-site backup" is a line for an operator about a machine the visitor does not run, a full
disk is that same machine, and "history has gaps" is what the demo's monthly snapshots produce by
construction. The demo SUBPROCESS leaves the three out and keeps a month left open, which is the
product's. The operator's own backend carries `DEMO_INSTANCE` too (it is what spawns the demo) and
keeps every one of them, on its dashboard and in its e-mail alerts, which read the same
`detect_alerts`. The first version gated on the flag alone and took them off the real install.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.schemas.dashboard import Alert, AlertKind
from app.services import alerts, demo_data

pytestmark = pytest.mark.asyncio

_OPERATOR = {"low_disk", "backup_offsite_missing", "history_gap"}


def _alert(kind: AlertKind) -> Alert:
    return Alert(id=kind, kind=kind, severity="warning", label=kind)


def _as(monkeypatch: pytest.MonkeyPatch, *, demo_instance: bool, subprocess: bool) -> None:
    real = get_settings()
    monkeypatch.setattr(
        alerts, "get_settings",
        lambda: SimpleNamespace(**{**real.__dict__, "DEMO_INSTANCE": demo_instance}),
    )
    if subprocess:
        monkeypatch.setenv("BALANCE_DEMO_SUBPROCESS", "true")
    else:
        monkeypatch.delenv("BALANCE_DEMO_SUBPROCESS", raising=False)


async def test_the_demo_subprocess_leaves_out_the_operator_alerts_and_keeps_an_open_month(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(alerts, "_low_disk_alerts", lambda: [_alert("low_disk")])
    monkeypatch.setattr(alerts, "_backup_health_alerts", lambda: [_alert("backup_offsite_missing")])

    async def history(_session: object) -> list[Alert]:
        return [_alert("history_gap"), _alert("month_unclosed")]

    monkeypatch.setattr(alerts, "_history_health_alerts", history)

    _as(monkeypatch, demo_instance=True, subprocess=True)
    kinds = {a.kind for a in await alerts.detect_alerts(db_session, low_balance_threshold=0.0)}
    assert kinds & _OPERATOR == set()
    assert "month_unclosed" in kinds

    # The operator's backend that spawned the demo: the flag is on, the marker is not.
    _as(monkeypatch, demo_instance=True, subprocess=False)
    kinds = {a.kind for a in await alerts.detect_alerts(db_session, low_balance_threshold=0.0)}
    assert _OPERATOR | {"month_unclosed"} <= kinds

    _as(monkeypatch, demo_instance=False, subprocess=False)
    kinds = {a.kind for a in await alerts.detect_alerts(db_session, low_balance_threshold=0.0)}
    assert _OPERATOR | {"month_unclosed"} <= kinds


@pytest.mark.parametrize("household", demo_data.DEMO_HOUSEHOLDS)
async def test_a_fresh_demo_database_shows_neither_alert_the_issue_named(
    monkeypatch: pytest.MonkeyPatch, household: str
) -> None:
    """The issue's own sentence, on the seeded database rather than on stubs: the history collector
    runs for real over the demo's monthly snapshots. The backup collector reads the test machine's
    backup directory, not the database, so it is pinned to what a box without an off-host copy
    raises. Both households, each on its own backend since #1822."""
    monkeypatch.setattr(alerts, "_backup_health_alerts", lambda: [_alert("backup_offsite_missing")])
    named = {"backup_offsite_missing", "history_gap"}
    maker = await demo_data.get_demo_sessionmaker(household)

    _as(monkeypatch, demo_instance=True, subprocess=True)
    async with maker() as session:
        demo = {a.kind for a in await alerts.detect_alerts(session, low_balance_threshold=0.0)}
    assert demo & named == set()

    _as(monkeypatch, demo_instance=True, subprocess=False)
    async with maker() as session:
        parent = {a.kind for a in await alerts.detect_alerts(session, low_balance_threshold=0.0)}
    assert named <= parent
