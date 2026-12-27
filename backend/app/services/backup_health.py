"""Is this install's backup actually working? — read-only inspection of the evidence.

A backup that stops silently is worse than none, because you believe you have one: the daily
snapshot's failure is a journal line nobody reads. So this answers three questions from evidence on
disk, never from configuration, which says only what was meant: when did a local snapshot last
succeed, a restore drill last pass, a copy last reach another host? `BALANCE_BACKUP_RCLONE` lives in
the off-site unit's environment, which this process never sees; a stamp written after a transfer
proves the transfer.

Pure filesystem + config reads, no session, no writes. Consumed by `alerts._backup_health_alerts`
(dashboard) and by the scheduled drill, which uses :func:`drill_is_due`.
"""

from __future__ import annotations

import json
import logging
import shutil
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from app.core.config import data_dir, get_settings

logger = logging.getLogger(__name__)

# Written by scripts/backup_offsite.sh after a transfer completes, and by nothing else.
OFFSITE_STAMP_NAME = ".offsite_last_run.json"

# restore_drill.py writes these; the scheduled drill and the systemd timer both land here.
DRILL_REPORT_GLOB = "restore_drill_*.json"


@dataclass(frozen=True)
class BackupHealth:
    """What the evidence on disk says. Every ``*_age_days`` is None when nothing happened."""

    backup_dir: Path
    latest_backup: Path | None
    latest_backup_age_days: int | None
    latest_drill_at: datetime | None
    latest_drill_status: str | None
    latest_drill_age_days: int | None
    latest_offsite_at: datetime | None
    latest_offsite_status: str | None
    latest_offsite_age_days: int | None
    #: Days since the last drill that PASSED (#1364). A drill that ends in `error` is re-run every
    #: night with a new `started_at`, so the latest drill's age never grew and the staleness alert
    #: never fired while no drill passed at all. The alert reads this one.
    latest_passed_drill_age_days: int | None = None


def database_path() -> Path | None:
    """The live SQLite file, or None when there is not one (in-memory tests)."""
    url = get_settings().DATABASE_URL
    if ":memory:" in url:
        return None
    return Path(url.replace("sqlite+aiosqlite:///", ""))


def auto_backup_dir() -> Path | None:
    """``backend/data/backups/auto`` — where the daily snapshot job writes."""
    db_path = database_path()
    return None if db_path is None else db_path.parent / "backups" / "auto"


def snapshot_name(db_path: Path, stamp: str) -> str:
    """``<database stem>_<stamp>.db``: two databases in one folder never share a copy's name
    (#1113). The writer in ``main.py`` and every reader here agree through this one function."""
    return f"{db_path.stem}_{stamp}.db"


def snapshot_glob(db_path: Path) -> str:
    """The glob that finds THIS database's snapshots and no other's: ``balance_[0-9]*.db`` does
    not match ``balance_demo_20260915.db``, which ``balance_*.db`` did."""
    return f"{db_path.stem}_[0-9]*.db"


def latest_auto_backup() -> Path | None:
    """The newest daily snapshot by the date in its name, as the pruning reads it; never by mtime,
    so a restored or rsynced file cannot pass for fresh."""
    db_path = database_path()
    backup_dir = auto_backup_dir()
    if db_path is None or backup_dir is None or not backup_dir.is_dir():
        return None
    snapshots = sorted(backup_dir.glob(snapshot_glob(db_path)))
    return snapshots[-1] if snapshots else None


def snapshot_is_settled(snapshot: Path, *, min_age_seconds: int = 600) -> bool:
    """Has this snapshot finished being written? A file untouched for ten minutes is done.

    Since #2081 the daily copy takes its name only once it is whole, but a copy an older version
    wrote straight onto its name may still be settling, and drilling it would report a healthy
    backup as corrupt: the worst false alarm this can raise.
    """
    try:
        return (datetime.now(tz=UTC).timestamp() - snapshot.stat().st_mtime) >= min_age_seconds
    except OSError:
        return False


def enough_space_for_drill(snapshot: Path) -> bool:
    """The drill holds TWO full copies at once, so require slack for both plus a margin."""
    try:
        needed = snapshot.stat().st_size * 2
        free = shutil.disk_usage(snapshot.parent).free
    except OSError:
        return False
    return free > needed * 1.2


def _age_days(moment: datetime | None, *, now: datetime | None = None) -> int | None:
    if moment is None:
        return None
    reference = now or datetime.now(tz=UTC)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return max(0, (reference - moment).days)


def _backup_taken_at(snapshot: Path | None) -> datetime | None:
    """Read the date out of ``<stem>_YYYYMMDD.db``, falling back to mtime.

    The stamp in the name is what the job intended to write; mtime is only a fallback for a
    file that does not follow the convention.
    """
    if snapshot is None:
        return None
    stem = snapshot.stem.rpartition("_")[2]
    try:
        return datetime.strptime(stem, "%Y%m%d").replace(tzinfo=UTC)
    except ValueError:
        try:
            return datetime.fromtimestamp(snapshot.stat().st_mtime, tz=UTC)
        except OSError:
            return None


def drill_report_dir() -> Path:
    """Where the IN-PROCESS drill writes — under ``backend/data``, the one tree besides ``.env``
    that ``balance.service`` (``ProtectSystem=strict``) may write; ``backend/logs`` is read-only
    there, and a report written to it would die after both copies, every night."""
    db_path = database_path()
    root = db_path.parent if db_path is not None else data_dir()
    return root / "restore_drills"


def cli_drill_report_dir() -> Path:
    """``backend/logs`` — where ``restore_drill.py`` writes when a human or the timer runs it.

    Outside the service's mount namespace that path is writable, so both producers are real
    and :func:`latest_drill_report` has to consider both.
    """
    return Path(__file__).resolve().parents[2] / "logs"


def latest_drill_report(*, passed_only: bool = False) -> tuple[datetime | None, str | None]:
    """(when, status) of the most recent restore drill, whichever producer wrote it.

    Ordered by the ``started_at`` INSIDE each report, never by filename: the two producers
    stamp their names differently (``-`` vs ``_`` between date and time), and those sort
    against each other by punctuation rather than by clock.
    """
    candidates: list[tuple[datetime, str]] = []
    for report_dir in (drill_report_dir(), cli_drill_report_dir()):
        if not report_dir.is_dir():
            continue
        for report in report_dir.glob(DRILL_REPORT_GLOB):
            try:
                payload = json.loads(report.read_text())
                started = datetime.fromisoformat(str(payload["started_at"]))
            except (OSError, ValueError, KeyError, TypeError):
                # A truncated or hand-edited report is not evidence. Skip it.
                continue
            if started.tzinfo is None:
                started = started.replace(tzinfo=UTC)
            status = str(payload.get("status") or "unknown")
            if passed_only and status != "ok":
                continue
            candidates.append((started, status))

    if not candidates:
        return None, None
    return max(candidates, key=lambda pair: pair[0])


def latest_offsite_run() -> tuple[datetime | None, str | None]:
    """(when, status) of the last off-host copy attempt, from the stamp the script writes.

    Status is whatever ``backup_offsite.sh`` recorded: ``ok`` for a completed transfer,
    ``not_configured`` when it ran with no destination set, ``refused`` when the destination does
    not encrypt (#1124) and ``no_recovery_key`` when the copy has no recovery slot to leave with
    (#2081), both sending nothing. No stamp at all means the script
    has never run here — which is the state of any install that did not hand-install the
    systemd timer, i.e. the default.
    """
    backup_dir = auto_backup_dir()
    if backup_dir is None:
        return None, None
    stamp = backup_dir.parent / OFFSITE_STAMP_NAME
    try:
        payload = json.loads(stamp.read_text())
        return datetime.fromisoformat(str(payload["at"])), str(payload.get("status") or "unknown")
    except (OSError, ValueError, KeyError, TypeError):
        return None, None


def collect(*, now: datetime | None = None) -> BackupHealth:
    """One read of all three signals. Never raises — a health check must not break a page."""
    backup_dir = auto_backup_dir()
    latest = latest_auto_backup()
    drill_at, drill_status = latest_drill_report()
    passed_at, _ = latest_drill_report(passed_only=True)
    offsite_at, offsite_status = latest_offsite_run()

    return BackupHealth(
        backup_dir=backup_dir or Path(""),
        latest_backup=latest,
        latest_backup_age_days=_age_days(_backup_taken_at(latest), now=now),
        latest_drill_at=drill_at,
        latest_drill_status=drill_status,
        latest_drill_age_days=_age_days(drill_at, now=now),
        latest_offsite_at=offsite_at,
        latest_offsite_status=offsite_status,
        latest_offsite_age_days=_age_days(offsite_at, now=now),
        latest_passed_drill_age_days=_age_days(passed_at, now=now),
    )


def drill_is_due(*, now: datetime | None = None) -> bool:
    """Has enough time passed since the last passing drill to run another?

    A FAILED drill counts as due again immediately: the point of the next run is to find out
    whether the failure was transient. Interval 0 disables the drill entirely.
    """
    interval = get_settings().BACKUP_DRILL_INTERVAL_DAYS
    if interval <= 0:
        return False
    drill_at, status = latest_drill_report()
    if drill_at is None or status != "ok":
        return True
    age = _age_days(drill_at, now=now)
    return age is None or age >= interval
