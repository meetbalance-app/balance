"""Every copy of the database this server keeps is encrypted (#2081, acceptance 1, 2, 7 and 8).

Before #2081 each copy beside the database was a plain SQLite file: whoever could read one read
every transaction. The daily copy, the copies before a reset, a repair and a restore are encrypted
now, under a key derived from `SECRET_KEY`, and the server's key gives back a database that passes
the integrity check. The first start after the update encrypts the copies made before it, and what
an interrupted copy left (its plaintext step) is gone after the next start.

The updater's, the installer's and the rotation's copies are measured beside their own scripts:
`test_update_names_its_copy.py`, `test_install_copies_before_it_migrates.py`, `test_rotate_secret_cli.py`.
"""

from __future__ import annotations

import inspect
import json
import os
import sqlite3
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from apscheduler.schedulers.asyncio import AsyncIOScheduler

from app import main
from app.api.v1.endpoints import system as system_endpoint
from app.core.config import Settings, get_settings
from app.services import backup_health
from app.services.database_backup import copy_database_aside
from scripts._repair_backup import take_repair_backup

SQLITE = b"SQLite format 3"
# The data folder too is the test's own: the start's wipe and seal reach it (`backup_folders`).
pytestmark = pytest.mark.usefixtures("backup_folders_in_tmp")


def _ledger(path: Path, state: str = "the ledger") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as con:
        con.execute("CREATE TABLE ledger (state TEXT)")
        con.execute("INSERT INTO ledger VALUES (?)", (state,))
    return path


def _files(folder: Path) -> list[Path]:
    return sorted(path for path in folder.rglob("*") if path.is_file())


def _opens_whole(copy: Path) -> str:
    """The ledger's state in `copy`, opened with the server's key, after the integrity check."""
    from app.services import backup_cipher

    with backup_cipher.opened(copy, secret_key=get_settings().SECRET_KEY) as plain:
        con = sqlite3.connect(plain)
        try:
            assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            return str(con.execute("SELECT state FROM ledger").fetchone()[0])
        finally:
            con.close()


@pytest.fixture
def data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """A data directory with a live database the daily job, the drill and the start all read."""
    folder = tmp_path / "data"
    live = _ledger(folder / "balance.db", "live")
    settings = Settings(DATABASE_URL=f"sqlite+aiosqlite:///{live}", AUTO_BACKUP_ENABLED=True)
    monkeypatch.setattr("app.core.config.get_settings", lambda: settings)
    monkeypatch.setattr(backup_health, "database_path", lambda: live)
    yield folder


@pytest.mark.asyncio
async def test_the_daily_copy_is_not_sqlite_and_opens_whole_under_the_server_key(data: Path) -> None:
    await main._scheduled_auto_backup()

    [copy] = _files(data / "backups")
    assert copy.parent.name == "auto"
    assert not copy.read_bytes().startswith(SQLITE)
    assert copy.stat().st_mode & 0o777 == 0o600
    assert _opens_whole(copy) == "live"


def test_the_copies_before_a_reset_and_a_repair_are_encrypted(data: Path) -> None:
    url = f"sqlite:///{data / 'balance.db'}"

    copies = [copy_database_aside("pre-reset-all", url), take_repair_backup(url, "incomesign")]

    assert all(copy is not None for copy in copies)
    assert _files(data / "backups") == sorted(copy for copy in copies if copy is not None)
    for copy in copies:
        assert copy is not None and not copy.read_bytes().startswith(SQLITE)
        assert _opens_whole(copy) == "live"


def test_the_copy_before_a_restore_is_encrypted(data: Path) -> None:
    upload = _ledger(data / ".restore-upload.sqlite", "uploaded")

    pre_restore = system_endpoint._apply_restore(upload, data / "balance.db")

    assert _files(data / "backups") == [pre_restore]
    assert not pre_restore.read_bytes().startswith(SQLITE)
    assert _opens_whole(pre_restore) == "live"
    assert _opens_whole(data / "balance.db") == "uploaded"


@pytest.mark.asyncio
async def test_the_first_start_leaves_no_plain_copy_under_backups(data: Path) -> None:
    backups = data / "backups"
    made_before = [
        backups / "auto" / "balance_20261001.db",
        backups / "pre-update" / "balance_20261002T000000Z_rev_a.db",
        backups / "pre-upgrade" / "balance_20261003T000000Z.db",
        backups / "pre-rotate" / "balance_20261004T000000Z.db",
        backups / "manual" / "balance.db.pre-reset-all.20261005_000000.bak",
        backups / "pre-restore-20261006-000000.db",
    ]
    for path in made_before:
        _ledger(path, path.name)
    (backups / "manual" / "run.json").write_text("{}")

    await main._scheduled_seal_plain_backups()

    assert not [path.name for path in _files(backups) if path.read_bytes().startswith(SQLITE)]
    for path in made_before:
        assert _opens_whole(path) == path.name
    assert (backups / "manual" / "run.json").read_text() == "{}"


@pytest.mark.asyncio
async def test_a_copy_stays_plain_while_an_update_checks_this_code_and_is_sealed_after(
    data: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first start of this code comes inside an update that may still roll it back, and the
    restore helper of the version it rolls back to copies a copy onto the database as it is: an
    encrypted one would take the app down. The seal waits for the update's verdict."""
    copy = _ledger(data / "backups" / "pre-update" / "balance_20261006T000000Z_rev_a.db", "before the update")
    status = data / "update_status.json"
    status.write_text('{"stage": "smoke", "status": "in-progress"}\n')
    # The file's mtime is the kernel's clock; the app judges it against time.time(), which a year-ahead run moves.
    os.utime(status, (time.time(), time.time()))
    scheduler = AsyncIOScheduler()
    scheduler.start(paused=True)
    monkeypatch.setattr(main, "_active_scheduler", scheduler)
    try:
        await main._scheduled_seal_plain_backups()

        assert copy.read_bytes().startswith(SQLITE)
        again = scheduler.get_job("seal_plain_backups")
        assert again is not None and again.func is main._scheduled_seal_plain_backups

        status.write_text('{"stage": "done", "status": "ok"}\n')
        await main._scheduled_seal_plain_backups()
    finally:
        scheduler.shutdown(wait=False)

    assert not copy.read_bytes().startswith(SQLITE)
    assert _opens_whole(copy) == "before the update"


@pytest.mark.asyncio
async def test_an_update_silent_for_an_hour_holds_the_seal_no_longer(data: Path) -> None:
    """A run that stopped without a verdict leaves in-progress behind for good; each stage writes
    the file again, and the smoke check, the last, takes minutes."""
    copy = _ledger(data / "backups" / "pre-update" / "balance_20261006T000000Z_rev_a.db", "before the update")
    status = data / "update_status.json"
    status.write_text('{"stage": "smoke", "status": "in-progress"}\n')
    os.utime(status, (time.time() - 2 * 3600, time.time() - 2 * 3600))

    await main._scheduled_seal_plain_backups()

    assert _opens_whole(copy) == "before the update" and not copy.read_bytes().startswith(SQLITE)


def test_what_an_interrupted_copy_left_is_gone_after_the_next_start(data: Path) -> None:
    """A crash between `VACUUM INTO` and the encrypted copy leaves the plaintext step beside it; a
    killed drill leaves its working folder."""
    step = _ledger(data / "backups" / "auto" / ".balance_20261006.db.5f3a9c1e.plain")
    half = data / "backups" / "pre-update" / ".balance_20261006T000000Z_rev_a.db.0b1c2d3e.part"
    half.parent.mkdir()
    half.write_bytes(b"half a copy")
    drill = data / "restore_drills" / "work" / ".balance-restore-drill-x1y2.plain"
    _ledger(drill / "backup.db")

    main._wipe_unfinished_backups()

    assert not step.exists() and not half.exists() and not drill.exists()
    assert (data / "balance.db").exists()


def test_the_start_clears_what_was_left_before_the_scheduler_and_encrypts_after_it() -> None:
    source = inspect.getsource(main)
    lifespan = source[source.index("async def lifespan(") :]

    wipe = lifespan.index("_wipe_unfinished_backups()")
    assert wipe < lifespan.index("scheduler.start()")
    assert "if not _is_demo_subprocess():" in lifespan[wipe - 120 : wipe]
    job = lifespan.index('id="seal_plain_backups"')
    assert "_scheduled_seal_plain_backups," in lifespan[job - 200 : job]


@pytest.mark.asyncio
async def test_the_demo_makes_no_copy_and_encrypts_none(data: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The demo's database lies beside the operator's and is seeded again every night, under a key
    new at every start: a copy it made would never open, and one it encrypted would be lost."""
    plain = _ledger(data / "backups" / "auto" / "balance_20261001.db")
    monkeypatch.setattr(main, "_is_demo_subprocess", lambda: True)

    await main._scheduled_auto_backup()
    await main._scheduled_seal_plain_backups()

    assert _files(data / "backups") == [plain]
    assert plain.read_bytes().startswith(SQLITE)


@pytest.mark.asyncio
async def test_the_service_s_own_drill_passes_on_an_encrypted_copy_and_leaves_no_plaintext(
    data: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Acceptance 4 in the service: the nightly drill reads the newest encrypted copy."""
    monkeypatch.setattr(backup_health, "cli_drill_report_dir", lambda: tmp_path / "logs")
    with sqlite3.connect(data / "balance.db") as con:
        for table in ("accounts", "categories", "transactions", "rules", "net_worth_snapshots"):
            con.execute(f"CREATE TABLE {table} (id INTEGER PRIMARY KEY)")
    await main._scheduled_auto_backup()
    [copy] = _files(data / "backups")
    os.utime(copy, (1_700_000_000, 1_700_000_000))

    await main._scheduled_restore_drill()

    [report] = (data / "restore_drills").glob("restore_drill_*.json")
    assert json.loads(report.read_text())["status"] == "ok"
    left = [p for p in _files(data) if p.name != "balance.db" and p.read_bytes().startswith(SQLITE)]
    assert left == []


@pytest.mark.asyncio
async def test_with_the_database_elsewhere_the_scripts_copies_are_sealed_too(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The updater, the installer and the restore helper put their copies in the data folder,
    whatever DATABASE_URL names; the app's own lie beside the database. Both are cleared and sealed,
    and the rotation wraps both again (`backup_folders`)."""
    from app.services import backup_cipher

    data = tmp_path / "install-data"
    live = _ledger(tmp_path / "elsewhere" / "ledger.db", "live")
    settings = Settings(DATABASE_URL=f"sqlite+aiosqlite:///{live}", AUTO_BACKUP_ENABLED=True)
    monkeypatch.setattr("app.core.config.get_settings", lambda: settings)
    monkeypatch.setattr(backup_health, "database_path", lambda: live)
    monkeypatch.setattr(backup_cipher, "data_dir", lambda: data)
    beside = _ledger(live.parent / "backups" / "auto" / "ledger_20261001.db", "beside")
    by_script = _ledger(data / "backups" / "pre-update" / "balance_20261002T000000Z_rev_a.db", "by a script")
    left = _ledger(data / "backups" / "pre-update" / ".balance_20261006T000000Z_rev_a.db.0a0b0c0d.plain")

    main._wipe_unfinished_backups()
    await main._scheduled_seal_plain_backups()

    assert not left.exists()
    assert (_opens_whole(beside), _opens_whole(by_script)) == ("beside", "by a script")
    assert backup_cipher.is_encrypted(beside) and backup_cipher.is_encrypted(by_script)
