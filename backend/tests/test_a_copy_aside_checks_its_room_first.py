"""A copy set aside checks its room first, and the cloud keeps one (#2324).

The steps that copy the database aside before they change it (a categorisation reset, a bank-account
reset, the month catch-up, a restore) wrote the copy without asking whether the disk held it: a copy
that fills the disk makes the live database's own writes fail for as long as it lasts. Each asks now
for twice the database (the `VACUUM INTO` copy and its encrypted copy beside it while it is written)
and a floor, and the step is refused before anything is written.

Under `BALANCE_DEPLOYMENT=cloud` the copies grew without bound (the month catch-up adds one a
month, every restore one more), and the hosting side keeps its own copies off the machine: a new
copy aside removes the older ones of its own kind, so one per kind stays, and a scheduled copy never
takes the way back from a restore or a reset.
"""
from __future__ import annotations

import contextlib
import sqlite3
from pathlib import Path
from typing import NamedTuple
from unittest.mock import patch

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import system as system_endpoint
from app.core.config import get_settings
from app.models.account import Account
from app.models.enable_banking_session import EnableBankingSession, EnableBankingSessionAccount
from app.services import database_backup, sync_service
from app.services.database_backup import NoRoomForCopy, copy_database_aside

MIB = 1_048_576


class _Usage(NamedTuple):
    total: int
    used: int
    free: int


def _ledger(path: Path, marker: str = "live") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE t (x TEXT)")
        db.execute("INSERT INTO t VALUES (?)", (marker,))
    return path


def _free(monkeypatch: pytest.MonkeyPatch, free: int) -> None:
    monkeypatch.setattr(database_backup.shutil, "disk_usage", lambda _where: _Usage(10 * free, 9 * free, free))


def _files(folder: Path) -> list[str]:
    return sorted(str(p.relative_to(folder)) for p in folder.rglob("*") if p.is_file())


def test_a_copy_without_room_is_refused_and_writes_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ledger = _ledger(tmp_path / "ledger.db")
    _free(monkeypatch, 64 * MIB)  # the floor alone: no room for the copy beside it

    with pytest.raises(NoRoomForCopy, match="MiB"):
        copy_database_aside("pre-reset-all", f"sqlite:///{ledger}")

    assert _files(tmp_path) == ["ledger.db"]


def _ledger_of(path: Path, mib: int) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE t (x BLOB)")
        db.execute("INSERT INTO t VALUES (?)", (b"\1" * mib * MIB,))
    return path


def test_the_copy_asks_twice_the_database_and_the_floor(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ledger = _ledger_of(tmp_path / "ledger.db", 2)
    needed = 2 * ledger.stat().st_size + 64 * MIB

    _free(monkeypatch, needed - 1)
    with pytest.raises(NoRoomForCopy):
        copy_database_aside("pre-reset-all", f"sqlite:///{ledger}")

    _free(monkeypatch, needed)
    assert copy_database_aside("pre-reset-all", f"sqlite:///{ledger}") is not None


def test_the_room_counts_the_write_ahead_log(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ledger = _ledger_of(tmp_path / "ledger.db", 2)
    ledger.with_name("ledger.db-wal").write_bytes(b"\0" * (MIB // 4))  # smaller than the database
    _free(monkeypatch, 2 * ledger.stat().st_size + 64 * MIB)  # enough for the file, not its log

    with pytest.raises(NoRoomForCopy):
        copy_database_aside("pre-reset-all", f"sqlite:///{ledger}")


def _older_copies(data: Path) -> list[Path]:
    manual = data / "backups" / "manual"
    manual.mkdir(parents=True, exist_ok=True)
    older = [
        manual / "balance.db.stuckmonths.20260801_090000.bak",
        manual / "balance.db.pre-reset-all.20260901_090000.bak",
        data / "backups" / "pre-restore-20260902-090000.db",
        data / "backups" / "pre-restore-20260903-090000.db",
    ]
    for path in older:
        path.write_bytes(b"older")
    return older


def test_the_cloud_keeps_one_copy_of_each_kind(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "BALANCE_DEPLOYMENT", "cloud")
    ledger = _ledger(tmp_path / "balance.db")
    stuck, reset, *restores = _older_copies(tmp_path)
    older_stuck = stuck.with_name("balance.db.stuckmonths.20260701_090000.bak")
    older_stuck.write_bytes(b"older")
    other_database = tmp_path / "backups" / "manual" / "other.db.stuckmonths.20260801_090000.bak"
    other_database.write_bytes(b"not ours")

    copy = copy_database_aside("stuckmonths", f"sqlite:///{ledger}")

    # The scheduled catch-up's copy takes its own older copies, never a reset's or a restore's way back.
    assert copy is not None and copy.exists()
    assert not stuck.exists() and not older_stuck.exists()
    assert reset.exists() and all(path.exists() for path in restores) and other_database.exists()


def test_a_prune_that_fails_keeps_the_copy_and_the_step(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "BALANCE_DEPLOYMENT", "cloud")
    ledger = _ledger(tmp_path / "balance.db")

    class Unlistable:
        def fullmatch(self, _name: str):
            raise PermissionError("backups cannot be listed")

    monkeypatch.setattr(database_backup, "PRE_RESTORE", Unlistable())

    copy = copy_database_aside("pre-reset-all", f"sqlite:///{ledger}")

    assert copy is not None and copy.exists()


def test_a_self_hosted_installation_keeps_its_pruning(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "BALANCE_DEPLOYMENT", "selfhost")
    ledger = _ledger(tmp_path / "balance.db")
    older = _older_copies(tmp_path)

    copy = copy_database_aside("stuckmonths", f"sqlite:///{ledger}")

    assert copy is not None
    assert all(path.exists() for path in older)


@pytest.fixture
def _restores(monkeypatch: pytest.MonkeyPatch):
    """`_apply_restore` keeps a barrier open until the restart; the test closes it."""
    def _close_all() -> None:
        while system_endpoint._replaced:
            # a barrier another test opened in a worker thread cannot be closed from this one
            with contextlib.suppress(sqlite3.ProgrammingError):
                system_endpoint._replaced.pop().close()

    _close_all()
    yield
    _close_all()


def test_a_restore_without_room_is_refused_before_it_changes_anything(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, _restores: None
) -> None:
    live = _ledger(tmp_path / "balance.db", "live")
    upload = _ledger(tmp_path / ".restore-upload.sqlite", "uploaded")
    _free(monkeypatch, 64 * MIB)

    with pytest.raises(NoRoomForCopy):
        system_endpoint._apply_restore(upload, live)

    with sqlite3.connect(live) as db:
        assert db.execute("SELECT x FROM t").fetchall() == [("live",)]
    assert not (tmp_path / "backups").exists() or _files(tmp_path / "backups") == []
    # The next step on the same database is not held up by a barrier the refusal left.
    with sqlite3.connect(live, timeout=0) as db:
        db.execute("INSERT INTO t VALUES ('after')")


def test_a_cloud_restore_keeps_one_pre_restore_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, _restores: None
) -> None:
    monkeypatch.setattr(get_settings(), "BALANCE_DEPLOYMENT", "cloud")
    live = _ledger(tmp_path / "balance.db", "live")
    upload = _ledger(tmp_path / ".restore-upload.sqlite", "uploaded")
    stuck, reset, *restores = _older_copies(tmp_path)

    pre_restore = system_endpoint._apply_restore(upload, live)

    assert pre_restore.exists() and not any(path.exists() for path in restores)
    assert stuck.exists() and reset.exists()


@pytest.mark.asyncio
async def test_a_restore_without_room_answers_507_and_leaves_no_upload(
    client: AsyncClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    live = tmp_path / "balance.db"
    upload = tmp_path / "upload.db"
    for path, rows in ((live, 1), (upload, 7)):
        with sqlite3.connect(path) as db:
            for table in ("accounts", "categories", "transactions"):
                db.execute(f"CREATE TABLE {table} (id INTEGER PRIMARY KEY)")
            db.execute("CREATE TABLE alembic_version (version_num TEXT NOT NULL)")
            db.execute("INSERT INTO alembic_version VALUES ('014')")
            db.executemany("INSERT INTO accounts (id) VALUES (?)", [(i,) for i in range(1, rows + 1)])
    monkeypatch.setattr(system_endpoint, "_db_path", lambda: live)
    monkeypatch.setattr(system_endpoint.shutil, "which", lambda _: None)
    _free(monkeypatch, 64 * MIB)

    response = await client.post(
        "/api/v1/system/restore", files={"file": ("backup.db", upload.read_bytes(), "application/octet-stream")}
    )

    assert response.status_code == 507, response.text
    assert "Not enough free disk space" in response.json()["detail"]
    with sqlite3.connect(live) as db:
        assert db.execute("SELECT COUNT(*) FROM accounts").fetchone() == (1,)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["balance.db", "upload.db"]


@pytest.mark.asyncio
async def test_a_clearing_reload_without_room_is_refused_before_it_asks_the_bank(
    client: AsyncClient, db_session: AsyncSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_session.add(EnableBankingSession(session_id="s-2324", authorized=True, closed=False))
    db_session.add(
        EnableBankingSessionAccount(
            session_id="s-2324", uid="uid-2324", account_id="acc-2324", iban="NL01BANK0000002324"
        )
    )
    db_session.add(
        Account(
            id="acc-2324", iban="NL01BANK0000002324", name="Open 2324", balance=50.0,
            currency="EUR", is_active=True, is_manual=False,
        )
    )
    await db_session.commit()
    live = _ledger(tmp_path / "balance.db")
    monkeypatch.setattr(sync_service, "database_file", lambda: live)
    _free(monkeypatch, 64 * MIB)

    with patch("app.services.sync_service.EnableBankingClient") as bank:
        response = await client.post(
            "/api/v1/sync/force/s-2324", params={"account_uid": "uid-2324", "clear": True}
        )

    assert response.status_code == 507, response.text
    assert "Not enough free disk space" in response.json()["detail"]
    bank.assert_not_called()
    assert not (tmp_path / "backups").exists()
