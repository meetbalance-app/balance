"""AUTO_BACKUP_ENABLED / AUTO_BACKUP_RETAIN_DAYS were documented as
configurable but were not real Settings fields (main.py fell back to getattr defaults
regardless of what an operator set). Now real fields — these pin that they actually
take effect."""
from __future__ import annotations

import json
import os
import sqlite3
import time
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.core.config import Settings, get_settings
from app.main import _scheduled_auto_backup, _scheduled_restore_drill

pytestmark = pytest.mark.asyncio


def _fake_settings(tmp_path: Path, *, enabled: bool, retain_days: int) -> Settings:
    db_path = tmp_path / "balance.db"
    con = sqlite3.connect(str(db_path))
    con.execute("CREATE TABLE t (id INTEGER PRIMARY KEY)")
    con.commit()
    con.close()
    return Settings(
        DATABASE_URL=f"sqlite+aiosqlite:///{db_path}",
        AUTO_BACKUP_ENABLED=enabled,
        AUTO_BACKUP_RETAIN_DAYS=retain_days,
    )


async def test_auto_backup_disabled_creates_no_file(tmp_path: Path, monkeypatch) -> None:
    settings = _fake_settings(tmp_path, enabled=False, retain_days=7)
    monkeypatch.setattr("app.core.config.get_settings", lambda: settings)

    await _scheduled_auto_backup()

    assert not (tmp_path / "backups" / "auto").exists()


async def test_auto_backup_enabled_creates_a_snapshot(tmp_path: Path, monkeypatch) -> None:
    settings = _fake_settings(tmp_path, enabled=True, retain_days=7)
    monkeypatch.setattr("app.core.config.get_settings", lambda: settings)

    await _scheduled_auto_backup()

    backups = list((tmp_path / "backups" / "auto").glob("balance_*.db"))
    assert len(backups) == 1


async def test_auto_backup_retain_days_prunes_to_the_configured_count(
    tmp_path: Path, monkeypatch
) -> None:
    settings = _fake_settings(tmp_path, enabled=True, retain_days=2)
    monkeypatch.setattr("app.core.config.get_settings", lambda: settings)

    backup_dir = tmp_path / "backups" / "auto"
    backup_dir.mkdir(parents=True)
    # 4 pre-existing "old" snapshots, sorted-name order matches the code's glob+sort.
    for stamp in ("20260101", "20260102", "20260103", "20260104"):
        (backup_dir / f"balance_{stamp}.db").write_bytes(b"x")

    await _scheduled_auto_backup()

    # Today's real snapshot + retain_days=2 worth of the old ones survive; the rest pruned.
    remaining = sorted(p.name for p in backup_dir.glob("balance_*.db"))
    assert len(remaining) == 2


async def test_two_databases_in_one_data_directory_keep_their_own_snapshot(
    tmp_path: Path, monkeypatch
) -> None:
    """#1113: the snapshot is named after the database, not only after the day — two databases
    beside each other used to write the same `balance_<date>.db` and overwrite each other's."""
    for name in ("balance.db", "balance_demo.db"):
        con = sqlite3.connect(str(tmp_path / name))
        con.execute("CREATE TABLE t (id INTEGER PRIMARY KEY)")
        con.commit()
        con.close()
    for name in ("balance.db", "balance_demo.db"):
        settings = Settings(
            DATABASE_URL=f"sqlite+aiosqlite:///{tmp_path / name}",
            AUTO_BACKUP_ENABLED=True,
            AUTO_BACKUP_RETAIN_DAYS=7,
        )
        monkeypatch.setattr("app.core.config.get_settings", lambda s=settings: s)
        await _scheduled_auto_backup()

    snapshots = sorted(p.name for p in (tmp_path / "backups" / "auto").glob("*.db"))
    assert len(snapshots) == 2
    assert snapshots[0].startswith("balance_") and not snapshots[0].startswith("balance_demo_")
    assert snapshots[1].startswith("balance_demo_")


async def test_pruning_counts_only_this_database_s_snapshots(tmp_path: Path, monkeypatch) -> None:
    """`balance_*.db` also matched `balance_demo_<date>.db`; the glob is `balance_[0-9]*.db` now,
    so the neighbour's snapshots neither count towards nor fall to this database's retention."""
    settings = _fake_settings(tmp_path, enabled=True, retain_days=2)
    monkeypatch.setattr("app.core.config.get_settings", lambda: settings)
    backup_dir = tmp_path / "backups" / "auto"
    backup_dir.mkdir(parents=True)
    for stamp in ("20260101", "20260102"):
        (backup_dir / f"balance_{stamp}.db").write_bytes(b"x")
    for stamp in ("20260101", "20260102", "20260103"):
        (backup_dir / f"balance_demo_{stamp}.db").write_bytes(b"x")

    await _scheduled_auto_backup()

    assert sorted(p.name for p in backup_dir.glob("balance_demo_*.db")) == [
        "balance_demo_20260101.db",
        "balance_demo_20260102.db",
        "balance_demo_20260103.db",
    ]
    assert len(list(backup_dir.glob("balance_[0-9]*.db"))) == 2


# ── #2045: the restore drill stands down with the daily backup ────────────────────────────────


@pytest.fixture
def drill_install(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """A data directory in tmp, pointed at the way `test_backup_health_alerts.install` does."""
    from app.services import backup_health

    data = tmp_path / "data"
    (data / "backups" / "auto").mkdir(parents=True)
    logs = tmp_path / "logs"
    logs.mkdir()
    monkeypatch.setattr(backup_health, "database_path", lambda: data / "balance.db")
    monkeypatch.setattr(backup_health, "cli_drill_report_dir", lambda: logs)
    get_settings.cache_clear()
    try:
        yield data
    finally:
        get_settings.cache_clear()


def _set_backups(monkeypatch: pytest.MonkeyPatch, *, enabled: bool) -> None:
    monkeypatch.setenv("AUTO_BACKUP_ENABLED", "true" if enabled else "false")
    get_settings.cache_clear()


def _drill_reports() -> list[Path]:
    from app.services import backup_health

    return sorted(backup_health.drill_report_dir().glob("restore_drill_*.json"))


async def test_backups_off_the_drill_writes_no_report(drill_install: Path, monkeypatch) -> None:
    """The help promises no drill with backups off; it wrote a `no_backup` report every night,
    which the dashboard showed as a critical 'No backup to verify'."""
    _set_backups(monkeypatch, enabled=False)

    await _scheduled_restore_drill()

    assert _drill_reports() == []


async def test_backups_off_the_drill_leaves_an_old_snapshot_alone(
    drill_install: Path, monkeypatch
) -> None:
    """Snapshots are no longer pruned once the backup is off, so the drill kept drilling the last
    one it found — two full database copies for a backup the operator switched off."""
    _set_backups(monkeypatch, enabled=False)
    snapshot = drill_install / "backups" / "auto" / "balance_20260101.db"
    snapshot.write_bytes(b"x")
    settled = time.time() - 3600
    os.utime(snapshot, (settled, settled))
    calls: list[tuple[object, ...]] = []

    def _fake_drill(*args: object) -> SimpleNamespace:
        calls.append(args)
        return SimpleNamespace(status="ok", integrity_check="ok")

    monkeypatch.setattr("scripts.restore_drill.run_restore_drill", _fake_drill)

    await _scheduled_restore_drill()

    assert calls == []
    assert _drill_reports() == []


async def test_backups_on_without_a_snapshot_the_canary_still_reports(
    drill_install: Path, monkeypatch
) -> None:
    """The counter case: the gate is the flag, not the missing snapshot."""
    _set_backups(monkeypatch, enabled=True)

    await _scheduled_restore_drill()

    reports = _drill_reports()
    assert len(reports) == 1
    assert json.loads(reports[0].read_text())["status"] == "no_backup"
