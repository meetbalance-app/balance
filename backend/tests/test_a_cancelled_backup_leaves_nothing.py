"""A backup download cancelled while its snapshot is made leaves no copy of the database (#2171, item 7).

`/system/backup` takes its `VACUUM INTO` snapshot into a `balance-backup-*` folder in the system's
temporary directory and removed it on `except Exception`. A client that goes away, or a service
that stops, cancels the request with `asyncio.CancelledError`, which is not an `Exception`: the
folder stayed, a plain copy of the whole ledger in it. The online backup removes its folder in a
`finally` already; both are held to the same rule here.
"""

from __future__ import annotations

import asyncio
import tempfile
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request

from app.api.v1.endpoints import system as system_endpoint
from tests.test_system_endpoints import _make_balance_db

pytestmark = pytest.mark.asyncio

ROUTES = [("/api/v1/system/backup", "_vacuum_into"), ("/api/v1/system/backup/online", "_online_backup_into")]


@pytest.fixture
def temp_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The system's temporary directory, which the route no longer writes in, so it can be listed."""
    root = tmp_path / "tmp"
    root.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(root))
    return root


@pytest.fixture
def live_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    live = tmp_path / "live" / "balance.db"
    live.parent.mkdir()
    _make_balance_db(live, "014", account_rows=3)
    monkeypatch.setattr(system_endpoint, "_db_path", lambda: live)
    return live


@pytest.mark.parametrize(("path", "step"), ROUTES)
async def test_a_snapshot_cancelled_halfway_leaves_no_copy_behind(
    live_db: Path, temp_root: Path, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, path: str, step: str
) -> None:
    async def cancelled(_db: Path, target: Path) -> None:
        target.write_bytes(b"SQLite format 3\x00 half a snapshot")
        raise asyncio.CancelledError

    monkeypatch.setattr(system_endpoint, step, cancelled)
    route = system_endpoint.download_backup if step == "_vacuum_into" else system_endpoint.download_online_backup
    request = Request({"type": "http", "method": "POST", "path": path, "headers": []})

    with pytest.raises(asyncio.CancelledError):
        await route(request, None, None, db_session)  # before setup: no step-up is asked (#1959)

    assert list(temp_root.iterdir()) == []
    assert list((live_db.parent / "backups").iterdir()) == []  # where the work is built
