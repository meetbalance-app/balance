"""A backup that stops silently is worse than none — these assert we would notice.

The daily backup catches its own failure with ``logger.exception`` and leaves the service
healthy, so no unit fails and the UI does not change; since #2453 no alert channel outside
the app exists to catch it. Nothing else noticed either: the restore drill and the off-host copy both shipped as systemd units that
no installer ever installed, so on a normal install no backup had ever been verified and no
copy had ever left the disk.

``backup_health`` answers three questions from evidence on disk rather than from
configuration, because configuration only records intent. These tests pin the evidence rules
and — importantly — the two production-only constraints that a naive implementation gets
wrong while passing every dev-machine check:

* the in-process drill must write inside ``backend/data``, the ONLY writable path under the
  service's ``ProtectSystem=strict`` sandbox;
* reports must be ordered by the timestamp inside them, because the two producers stamp
  their filenames differently and those sort by punctuation, not by clock.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.services import backup_health


@pytest.fixture
def fake_install(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A data directory laid out like a real one, with both drill-report locations."""
    data = tmp_path / "data"
    (data / "backups" / "auto").mkdir(parents=True)
    (data / "restore_drills").mkdir(parents=True)
    logs = tmp_path / "logs"
    logs.mkdir()

    monkeypatch.setattr(backup_health, "database_path", lambda: data / "balance.db")
    monkeypatch.setattr(backup_health, "cli_drill_report_dir", lambda: logs)
    return tmp_path


def _write_report(directory: Path, name: str, *, started: datetime, status: str) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / name).write_text(
        json.dumps({"started_at": started.isoformat(), "status": status})
    )


class TestTheSandboxConstraint:
    def test_the_in_process_drill_writes_under_the_data_directory(
        self, fake_install: Path
    ) -> None:
        """balance.service can write ``backend/data`` and nothing else.

        ``ProtectSystem=strict`` with ``ReadWritePaths=/opt/balance/backend/data`` makes the
        rest of the tree — including ``backend/logs``, the CLI drill's own default — a
        read-only mount. A report written there would let the drill do both full database
        copies and the integrity check and then die on the last statement, nightly, while
        the service kept reporting healthy.
        """
        report_dir = backup_health.drill_report_dir()
        data_dir = fake_install / "data"

        assert data_dir in report_dir.parents or report_dir == data_dir, (
            f"the drill would write to {report_dir}, outside the sandbox's only writable "
            f"path ({data_dir}) — every run would fail after doing all the work"
        )

    def test_the_cli_location_is_still_read(self, fake_install: Path) -> None:
        """The systemd timer runs outside the sandbox and writes elsewhere; both count."""
        _write_report(
            fake_install / "logs",
            "restore_drill_20260720-041500.json",
            started=datetime(2026, 7, 20, 4, 15, tzinfo=UTC),
            status="ok",
        )
        when, status = backup_health.latest_drill_report()
        assert status == "ok"
        assert when == datetime(2026, 7, 20, 4, 15, tzinfo=UTC)


class TestReportOrdering:
    def test_the_newest_report_wins_across_both_producers(self, fake_install: Path) -> None:
        """Ordered by the timestamp INSIDE the report, never by filename.

        The CLI stamps ``restore_drill_20260720-041500.json`` and the in-process job stamps
        ``restore_drill_20260720_050000.json``. Sorted as text, ``-`` (0x2D) precedes ``_``
        (0x5F), so the OLDER CLI report would win any same-day comparison.
        """
        _write_report(
            fake_install / "logs",
            "restore_drill_20260720-041500.json",
            started=datetime(2026, 7, 20, 4, 15, tzinfo=UTC),
            status="failed",
        )
        _write_report(
            backup_health.drill_report_dir(),
            "restore_drill_20260720_050000.json",
            started=datetime(2026, 7, 20, 5, 0, tzinfo=UTC),
            status="ok",
        )

        when, status = backup_health.latest_drill_report()

        assert status == "ok", "an older report won because filenames sorted by punctuation"
        assert when == datetime(2026, 7, 20, 5, 0, tzinfo=UTC)

    def test_a_corrupt_report_is_skipped_not_trusted(self, fake_install: Path) -> None:
        (backup_health.drill_report_dir() / "restore_drill_20260721_050000.json").write_text(
            "{ truncated"
        )
        _write_report(
            backup_health.drill_report_dir(),
            "restore_drill_20260720_050000.json",
            started=datetime(2026, 7, 20, 5, 0, tzinfo=UTC),
            status="ok",
        )
        _, status = backup_health.latest_drill_report()
        assert status == "ok"

    def test_no_reports_at_all_is_not_an_error(self, fake_install: Path) -> None:
        assert backup_health.latest_drill_report() == (None, None)


class TestDrillPreconditions:
    @pytest.mark.wall_clock("the file system stamps the snapshot's mtime with the real clock")
    def test_a_snapshot_still_being_written_is_not_settled(self, fake_install: Path) -> None:
        """The daily backup VACUUMs straight onto the final filename — no temp, no rename.

        Drilling a half-written file would report a healthy backup as corrupt, which is the
        worst false alarm this feature could raise.
        """
        snapshot = fake_install / "data" / "backups" / "auto" / "balance_20260726.db"
        snapshot.write_bytes(b"partial")
        assert backup_health.snapshot_is_settled(snapshot) is False

    def test_a_snapshot_untouched_for_ten_minutes_is_settled(self, fake_install: Path) -> None:
        import os

        snapshot = fake_install / "data" / "backups" / "auto" / "balance_20260726.db"
        snapshot.write_bytes(b"done")
        old = datetime.now(tz=UTC).timestamp() - 3600
        os.utime(snapshot, (old, old))
        assert backup_health.snapshot_is_settled(snapshot) is True

    def test_a_missing_snapshot_is_never_settled(self, fake_install: Path) -> None:
        assert backup_health.snapshot_is_settled(fake_install / "nope.db") is False


class TestDueGate:
    def test_a_failed_drill_is_due_again_immediately(self, fake_install: Path) -> None:
        """The next run's whole purpose is to learn whether the failure was transient."""
        _write_report(
            backup_health.drill_report_dir(),
            "restore_drill_20260726_050000.json",
            started=datetime.now(tz=UTC),
            status="failed",
        )
        assert backup_health.drill_is_due() is True

    def test_a_recent_pass_is_not_due(self, fake_install: Path) -> None:
        _write_report(
            backup_health.drill_report_dir(),
            "restore_drill_20260726_050000.json",
            started=datetime.now(tz=UTC) - timedelta(days=1),
            status="ok",
        )
        assert backup_health.drill_is_due() is False

    def test_an_old_pass_is_due(self, fake_install: Path) -> None:
        _write_report(
            backup_health.drill_report_dir(),
            "restore_drill_20260701_050000.json",
            started=datetime.now(tz=UTC) - timedelta(days=30),
            status="ok",
        )
        assert backup_health.drill_is_due() is True

    def test_never_drilled_is_due(self, fake_install: Path) -> None:
        assert backup_health.drill_is_due() is True


class TestBackupAge:
    def test_the_date_in_the_filename_is_the_backup_date(self, fake_install: Path) -> None:
        """Name over mtime: a restored or rsynced file must not pass itself off as fresh."""
        auto = fake_install / "data" / "backups" / "auto"
        (auto / "balance_20260720.db").write_bytes(b"x")
        (auto / "balance_20260726.db").write_bytes(b"x")

        health = backup_health.collect(now=datetime(2026, 7, 28, 12, 0, tzinfo=UTC))

        assert health.latest_backup is not None
        assert health.latest_backup.name == "balance_20260726.db"
        assert health.latest_backup_age_days == 2

    def test_no_backups_reports_no_age_rather_than_zero(self, fake_install: Path) -> None:
        health = backup_health.collect()
        assert health.latest_backup is None
        assert health.latest_backup_age_days is None


class TestOffsiteEvidence:
    def test_a_completed_copy_is_recorded(self, fake_install: Path) -> None:
        stamp = fake_install / "data" / "backups" / backup_health.OFFSITE_STAMP_NAME
        stamp.write_text(
            json.dumps(
                {
                    "at": (datetime.now(tz=UTC) - timedelta(days=3)).isoformat(),
                    "status": "ok",
                }
            )
        )
        health = backup_health.collect()
        assert health.latest_offsite_status == "ok"
        assert health.latest_offsite_age_days == 3

    def test_never_run_is_indistinguishable_from_never_configured_and_that_is_correct(
        self, fake_install: Path
    ) -> None:
        """Both mean the same thing to the user: no copy of this data exists elsewhere."""
        health = backup_health.collect()
        assert health.latest_offsite_at is None
        assert health.latest_offsite_age_days is None

    def test_a_run_with_no_destination_records_that_it_ran(self, fake_install: Path) -> None:
        """`backup_offsite.sh` exits 0 when unconfigured — the stamp is what makes it visible."""
        stamp = fake_install / "data" / "backups" / backup_health.OFFSITE_STAMP_NAME
        stamp.write_text(
            json.dumps({"at": datetime.now(tz=UTC).isoformat(), "status": "not_configured"})
        )
        health = backup_health.collect()
        assert health.latest_offsite_status == "not_configured"
