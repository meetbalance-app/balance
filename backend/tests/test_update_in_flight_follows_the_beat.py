"""#2224 item 2 — the backend's own "is an update in flight" asks the beat, as the status does.

`main._update_in_flight` holds back the plain-backup seal and the month catch-up while the updater may
still roll this code back. It called a status file in flight for an hour after its last write, where
GET /system/update/status calls a beating run dead after three minutes without a move: two rules for
one file, and the jobs waited up to an hour behind a run the card already showed as failed. A run
that beats is now judged by its beat in both; one without it keeps the hour.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest

from app import main


def _status(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, heartbeat: bool | None, silent_for: float,
            status: str = "in-progress") -> None:
    monkeypatch.setattr(main, "data_dir", lambda: tmp_path)
    run: dict[str, object] = {"stage": "frontend_build", "status": status, "started_at": "20261009T100000Z"}
    if heartbeat is not None:
        run["heartbeat"] = heartbeat
    path = tmp_path / "update_status.json"
    path.write_text(json.dumps(run), encoding="utf-8")
    moved = time.time() - silent_for
    os.utime(path, (moved, moved))


def test_a_beating_run_silent_for_ten_minutes_is_no_longer_in_flight(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _status(tmp_path, monkeypatch, heartbeat=True, silent_for=10 * 60)
    assert main._update_in_flight() is False


def test_a_beating_run_that_moved_a_minute_ago_is_in_flight(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _status(tmp_path, monkeypatch, heartbeat=True, silent_for=60)
    assert main._update_in_flight() is True


@pytest.mark.parametrize("heartbeat", [None, False], ids=["older-updater", "no-progress-block"])
def test_a_run_without_the_beat_keeps_the_hour(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, heartbeat: bool | None
) -> None:
    """Its file moves only at a step's begin and end, so half an hour of silence says nothing."""
    _status(tmp_path, monkeypatch, heartbeat=heartbeat, silent_for=30 * 60)
    assert main._update_in_flight() is True
    _status(tmp_path, monkeypatch, heartbeat=heartbeat, silent_for=61 * 60)
    assert main._update_in_flight() is False


def test_a_finished_run_is_never_in_flight(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _status(tmp_path, monkeypatch, heartbeat=True, silent_for=5, status="ok")
    assert main._update_in_flight() is False
