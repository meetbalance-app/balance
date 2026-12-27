"""The dashboard asks for a recovery key until there is one; "Mark as seen" does not end it (#2171, item 5).

The alert's id, label and message never change, so its fingerprint never did either: one "Mark as
seen" matched it for good, and the dashboard stopped asking while the copies still opened only with
the server's `.env`. The alert now carries no fingerprint, so the screen offers no "Mark as seen",
and a stored acknowledgement (one made before) does not hide it.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.auth import AuthUser
from app.models.dashboard_alert_acknowledgement import DashboardAlertAcknowledgement
from app.services import alerts as alerts_service
from app.services import backup_health, backup_recovery_key

ALERT = "backup_recovery_key_missing"


@pytest.fixture
def file_database(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A database on disk, which makes copies: the alert is raised only for one."""
    database = tmp_path / "data" / "balance.db"
    monkeypatch.setattr(backup_health, "database_path", lambda: database)
    return database


def _asked(found: list[alerts_service.Alert]) -> list[alerts_service.Alert]:
    return [alert for alert in found if alert.id == ALERT]


async def test_a_stored_acknowledgement_does_not_hide_the_alert_while_there_is_no_key(
    db_session: AsyncSession, file_database: Path
) -> None:
    [alert] = _asked(await alerts_service.detect_alerts(db_session, low_balance_threshold=0))
    seen_once = alerts_service.build_alert_fingerprint(alert)
    alerts = await alerts_service.detect_alerts(db_session, low_balance_threshold=0)
    alerts_service.attach_alert_fingerprints(alerts)

    [shown] = _asked(alerts_service.filter_acknowledged_alerts(alerts, {ALERT: seen_once}))

    assert shown.fingerprint is None


async def test_the_dashboard_offers_no_mark_as_seen_and_keeps_asking_until_a_key_exists(
    client: AsyncClient, db_session: AsyncSession, file_database: Path
) -> None:
    owner = AuthUser(username="owner-2171", password_hash="not a real hash")
    db_session.add(owner)
    await db_session.commit()
    [first] = [alert for alert in (await client.get("/api/v1/dashboard/alerts")).json() if alert["id"] == ALERT]
    assert first["fingerprint"] is None

    # An acknowledgement stored before (the old answer carried a fingerprint), or posted anyway.
    [alert] = _asked(await alerts_service.detect_alerts(db_session, low_balance_threshold=0))
    ack = await client.post(
        f"/api/v1/dashboard/alerts/{ALERT}/ack", json={"fingerprint": alerts_service.build_alert_fingerprint(alert)}
    )
    assert ack.status_code == 204
    assert await db_session.get(DashboardAlertAcknowledgement, (owner.id, ALERT)) is not None

    still = [alert for alert in (await client.get("/api/v1/dashboard/alerts")).json() if alert["id"] == ALERT]
    assert len(still) == 1

    await backup_recovery_key.make(db_session)
    await db_session.commit()
    after = [alert for alert in (await client.get("/api/v1/dashboard/alerts")).json() if alert["id"] == ALERT]
    assert after == []


async def test_any_other_alert_is_still_hidden_by_its_acknowledgement(
    db_session: AsyncSession, file_database: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The non-vacuity half: "Low disk space" (another box alert, with a fixed text here) stays dismissable."""
    disk = alerts_service.Alert(
        id="low_disk", kind="low_disk", severity="warning", label="Low disk space", message="The disk is filling up."
    )
    monkeypatch.setattr(alerts_service, "_low_disk_alerts", lambda: [disk])
    alerts = await alerts_service.detect_alerts(db_session, low_balance_threshold=0)
    alerts_service.attach_alert_fingerprints(alerts)
    [low] = [alert for alert in alerts if alert.id == "low_disk"]
    assert low.fingerprint is not None

    visible = alerts_service.filter_acknowledged_alerts(alerts, {"low_disk": low.fingerprint})

    assert [alert.id for alert in visible if alert.id in ("low_disk", ALERT)] == [ALERT]
