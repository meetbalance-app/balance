"""The three backup warnings, and the conditions under which they must stay silent.

An alert that cries wolf gets dismissed, and a dismissed alert is no better than the silence
it replaced — so each of these pins both directions: it fires when the safety net is
genuinely missing, and it does NOT fire on a healthy install or on one that is simply too
new to have a backup yet.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.core.config import get_settings
from app.services import backup_health
from app.services.alerts import _backup_health_alerts


@pytest.fixture
def install(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    data = tmp_path / "data"
    (data / "backups" / "auto").mkdir(parents=True)
    logs = tmp_path / "logs"
    logs.mkdir()
    monkeypatch.setattr(backup_health, "database_path", lambda: data / "balance.db")
    monkeypatch.setattr(backup_health, "cli_drill_report_dir", lambda: logs)
    get_settings.cache_clear()
    return tmp_path


def _snapshot(install: Path, *, days_ago: int) -> Path:
    day = (datetime.now(tz=UTC) - timedelta(days=days_ago)).strftime("%Y%m%d")
    path = install / "data" / "backups" / "auto" / f"balance_{day}.db"
    path.write_bytes(b"x")
    return path


def _drill(install: Path, *, days_ago: int, status: str) -> None:
    directory = backup_health.drill_report_dir()
    directory.mkdir(parents=True, exist_ok=True)
    started = datetime.now(tz=UTC) - timedelta(days=days_ago)
    (directory / f"restore_drill_{started.strftime('%Y%m%d_%H%M%S')}.json").write_text(
        json.dumps({"started_at": started.isoformat(), "status": status})
    )


def _offsite(install: Path, *, days_ago: int, status: str) -> None:
    (install / "data" / "backups" / backup_health.OFFSITE_STAMP_NAME).write_text(
        json.dumps(
            {
                "at": (datetime.now(tz=UTC) - timedelta(days=days_ago)).isoformat(),
                "status": status,
            }
        )
    )


def _kinds(alerts: list) -> set[str]:
    return {a.kind for a in alerts}


class TestHealthyInstallStaysQuiet:
    def test_backup_today_drilled_yesterday_copied_yesterday(self, install: Path) -> None:
        _snapshot(install, days_ago=0)
        _drill(install, days_ago=1, status="ok")
        _offsite(install, days_ago=1, status="ok")
        assert _backup_health_alerts() == []

    def test_a_brand_new_install_is_not_nagged(self, install: Path) -> None:
        """No snapshot yet because the first one runs tonight. Nothing to say."""
        alerts = _backup_health_alerts()

        assert "backup_stale" not in _kinds(alerts), "warned about staleness with no backup"
        assert "backup_offsite_missing" not in _kinds(alerts), (
            "told a fresh install to set up off-host copying for a backup that does not exist"
        )


class TestStaleBackup:
    def test_a_backup_older_than_the_threshold_warns(self, install: Path) -> None:
        _snapshot(install, days_ago=4)
        _drill(install, days_ago=1, status="ok")
        _offsite(install, days_ago=1, status="ok")

        alerts = [a for a in _backup_health_alerts() if a.kind == "backup_stale"]

        assert len(alerts) == 1
        assert alerts[0].severity == "warning"
        assert alerts[0].amount == 4.0

    def test_older_than_the_whole_retention_window_is_critical(self, install: Path) -> None:
        """Past this point every snapshot that should have replaced it is missing too."""
        _snapshot(install, days_ago=10)
        _drill(install, days_ago=1, status="ok")
        _offsite(install, days_ago=1, status="ok")

        alerts = [a for a in _backup_health_alerts() if a.kind == "backup_stale"]
        assert alerts[0].severity == "critical"

    def test_disabling_the_alert_silences_it(self, install: Path, monkeypatch) -> None:
        monkeypatch.setenv("BACKUP_STALE_ALERT_DAYS", "0")
        get_settings.cache_clear()
        _snapshot(install, days_ago=30)
        try:
            assert "backup_stale" not in _kinds(_backup_health_alerts())
        finally:
            get_settings.cache_clear()


class TestUnverifiedBackup:
    def test_a_failed_drill_is_critical(self, install: Path) -> None:
        _snapshot(install, days_ago=0)
        _drill(install, days_ago=0, status="failed")
        _offsite(install, days_ago=0, status="ok")

        alerts = [a for a in _backup_health_alerts() if a.kind == "backup_unverified"]
        assert alerts[0].severity == "critical"

    def test_no_backup_to_verify_is_critical(self, install: Path) -> None:
        """The canary for a backup that has silently never worked."""
        _drill(install, days_ago=0, status="no_backup")

        alerts = [a for a in _backup_health_alerts() if a.kind == "backup_unverified"]
        assert alerts[0].severity == "critical"

    def test_a_backup_that_exists_but_was_never_drilled_warns(self, install: Path) -> None:
        _snapshot(install, days_ago=0)
        _offsite(install, days_ago=0, status="ok")

        alerts = [a for a in _backup_health_alerts() if a.kind == "backup_unverified"]
        assert len(alerts) == 1
        assert alerts[0].severity == "warning"

    def test_a_drill_older_than_the_threshold_warns(self, install: Path) -> None:
        _snapshot(install, days_ago=0)
        _drill(install, days_ago=45, status="ok")
        _offsite(install, days_ago=0, status="ok")

        alerts = [a for a in _backup_health_alerts() if a.kind == "backup_unverified"]
        assert alerts[0].severity == "warning"
        assert alerts[0].amount == 45.0

    def test_a_drill_that_errors_every_night_does_not_reset_the_clock(self, install: Path) -> None:
        """#1364: a drill ending in `error` is re-run nightly with a new `started_at`, so the age of
        the LATEST drill never reached the limit and this alert stayed silent while no drill had
        passed for weeks. The age is the last PASSING drill's."""
        _snapshot(install, days_ago=0)
        _drill(install, days_ago=45, status="ok")
        for days_ago in range(0, 4):
            _drill(install, days_ago=days_ago, status="error")
        _offsite(install, days_ago=0, status="ok")

        alerts = [a for a in _backup_health_alerts() if a.kind == "backup_unverified"]
        assert len(alerts) == 1
        assert alerts[0].amount == 45.0

    def test_only_erroring_drills_count_as_never_verified(self, install: Path) -> None:
        _snapshot(install, days_ago=0)
        for days_ago in range(0, 40, 7):
            _drill(install, days_ago=days_ago, status="error")
        _offsite(install, days_ago=0, status="ok")

        alerts = [a for a in _backup_health_alerts() if a.kind == "backup_unverified"]
        assert len(alerts) == 1
        assert alerts[0].label == "Backup never verified"
        assert "'error'" in (alerts[0].message or "")

    def test_only_one_unverified_alert_ever_fires(self, install: Path) -> None:
        """The states are mutually exclusive; two would be double-reporting one problem."""
        _drill(install, days_ago=60, status="failed")
        alerts = [a for a in _backup_health_alerts() if a.kind == "backup_unverified"]
        assert len(alerts) == 1


class TestOffsiteMissing:
    def test_never_copied_warns_once_a_backup_exists(self, install: Path) -> None:
        _snapshot(install, days_ago=0)
        _drill(install, days_ago=0, status="ok")

        alerts = [a for a in _backup_health_alerts() if a.kind == "backup_offsite_missing"]
        assert len(alerts) == 1
        assert alerts[0].severity == "warning", "off-host is opt-in; never escalate it"

    def test_configured_but_stale_warns(self, install: Path) -> None:
        _snapshot(install, days_ago=0)
        _drill(install, days_ago=0, status="ok")
        _offsite(install, days_ago=20, status="ok")

        alerts = [a for a in _backup_health_alerts() if a.kind == "backup_offsite_missing"]
        assert alerts[0].amount == 20.0

    def test_a_run_with_no_destination_counts_as_missing(self, install: Path) -> None:
        """`backup_offsite.sh` exits 0 when unconfigured — a clean exit is not a backup."""
        _snapshot(install, days_ago=0)
        _drill(install, days_ago=0, status="ok")
        _offsite(install, days_ago=0, status="not_configured")

        assert "backup_offsite_missing" in _kinds(_backup_health_alerts())

    def test_a_refused_run_counts_as_missing_and_says_why(self, install: Path) -> None:
        """A refusal writes a FRESH stamp (#1124), so the age check alone would stay silent."""
        _snapshot(install, days_ago=0)
        _drill(install, days_ago=0, status="ok")
        _offsite(install, days_ago=0, status="refused")

        alerts = [a for a in _backup_health_alerts() if a.kind == "backup_offsite_missing"]
        assert len(alerts) == 1
        assert "crypt" in alerts[0].message


class TestBackupsSwitchedOff:
    """#2045: with AUTO_BACKUP_ENABLED off the help promises that the warnings have nothing to
    report on. Only `backup_stale` honoured the flag, so a `no_backup` drill report raised a
    critical 'No backup to verify' for the operator's own choice, and an old snapshot kept the
    off-site warning up. The flag stands the warnings down; it never raises one."""

    @pytest.fixture(autouse=True)
    def _backups_off(self, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
        monkeypatch.setenv("AUTO_BACKUP_ENABLED", "false")
        get_settings.cache_clear()
        try:
            yield
        finally:
            get_settings.cache_clear()

    def test_a_no_backup_drill_report_raises_neither_warning(self, install: Path) -> None:
        _drill(install, days_ago=0, status="no_backup")

        kinds = _kinds(_backup_health_alerts())
        assert "backup_unverified" not in kinds
        assert "backup_offsite_missing" not in kinds

    def test_an_old_failed_never_copied_snapshot_says_nothing(self, install: Path) -> None:
        _snapshot(install, days_ago=10)
        _drill(install, days_ago=0, status="failed")

        assert _backup_health_alerts() == []

    def test_a_never_drilled_snapshot_with_a_refused_copy_says_nothing(self, install: Path) -> None:
        _snapshot(install, days_ago=0)
        _offsite(install, days_ago=0, status="refused")

        assert _backup_health_alerts() == []


class TestSortingContract:
    def test_every_new_kind_is_registered_in_the_sort_order(self) -> None:
        """detect_alerts sorts on _KIND_ORDER[kind] unguarded — a missing key 500s the endpoint.

        Asserted against the schema's Literal rather than a hand-written list, so adding a
        kind without ordering it fails here instead of in production.
        """
        from typing import get_args

        from app.schemas.dashboard import AlertKind
        from app.services.alerts import _KIND_ORDER

        missing = set(get_args(AlertKind)) - set(_KIND_ORDER)
        assert not missing, f"AlertKind(s) absent from _KIND_ORDER, GET /dashboard/alerts would 500: {missing}"
