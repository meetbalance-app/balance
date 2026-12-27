"""GET /system/update/status reads apply_update.sh's status file so a failure
*before* the post-restart smoke check (previously invisible past the /update/apply 202) is
something the UI can poll and show -- see docs/decisions.md ADR-0014 for the launch mechanism
this status file complements, and docs/self-hosting/updating.md for the recovery behavior."""
from __future__ import annotations

import json
import os
import time
from datetime import UTC, datetime
from pathlib import Path

import pytest
import time_machine
from httpx import AsyncClient

from app.api.v1.endpoints import system as system_endpoint

pytestmark = pytest.mark.asyncio


async def test_update_status_missing_file_reads_as_idle(
    client: AsyncClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(system_endpoint, "_UPDATE_STATUS_FILE", tmp_path / "update_status.json")

    response = await client.get("/api/v1/system/update/status")

    assert response.status_code == 200
    data = response.json()
    assert data["stage"] == "none"
    assert data["status"] == "idle"
    assert data["previous_commit"] is None


async def test_update_status_reflects_a_failed_run(
    client: AsyncClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    status_file = tmp_path / "update_status.json"
    status_file.write_text(
        json.dumps(
            {
                "stage": "rolled-back",
                "status": "failed",
                "previous_commit": "abc123",
                "started_at": "20260724T120000Z",
                "detail": "failed during migrate (line 256, exit 1)",
            }
        )
    )
    monkeypatch.setattr(system_endpoint, "_UPDATE_STATUS_FILE", status_file)

    response = await client.get("/api/v1/system/update/status")

    assert response.status_code == 200
    data = response.json()
    assert data["stage"] == "rolled-back"
    assert data["status"] == "failed"
    assert data["previous_commit"] == "abc123"
    assert data["detail"] == "failed during migrate (line 256, exit 1)"


async def test_update_status_corrupt_file_reads_as_idle_not_an_error(
    client: AsyncClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    status_file = tmp_path / "update_status.json"
    status_file.write_text("{not valid json")
    monkeypatch.setattr(system_endpoint, "_UPDATE_STATUS_FILE", status_file)

    response = await client.get("/api/v1/system/update/status")

    assert response.status_code == 200
    data = response.json()
    assert data["stage"] == "none"
    assert data["status"] == "idle"


async def test_an_update_still_in_progress_an_hour_after_it_started_reads_as_failed(
    client: AsyncClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#1569: a run that ends without reaching its recovery (killed, out of memory, the box
    restarted) leaves `in-progress` behind for good, and nothing else would ever say it stopped."""
    status_file = tmp_path / "update_status.json"
    status_file.write_text(
        json.dumps(
            {
                "stage": "restart",
                "status": "in-progress",
                "previous_commit": "abc123",
                "started_at": "20260926T100000Z",
                "detail": None,
            }
        )
    )
    monkeypatch.setattr(system_endpoint, "_UPDATE_STATUS_FILE", status_file)
    _moved_at(status_file, datetime(2026, 9, 26, 10, 0, tzinfo=UTC))  # nothing written since the start

    with time_machine.travel(datetime(2026, 9, 26, 10, 59, tzinfo=UTC), tick=False):
        running = (await client.get("/api/v1/system/update/status")).json()
    with time_machine.travel(datetime(2026, 9, 26, 11, 1, tzinfo=UTC), tick=False):
        stuck = (await client.get("/api/v1/system/update/status")).json()

    assert running["status"] == "in-progress"
    assert running["detail"] is None
    assert stuck["status"] == "failed"
    assert stuck["stage"] == "restart", "the stage it stopped in stays"
    assert stuck["previous_commit"] == "abc123"
    assert "within an hour" in stuck["detail"]


async def test_an_in_progress_run_with_an_unreadable_start_stops_blocking_after_the_bound(
    client: AsyncClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#2263 item 2: an in-progress status without a heartbeat and without a readable stamp is judged by
    the file's age, so a hand-broken status file stops blocking after the bound."""
    status_file = tmp_path / "update_status.json"
    status_file.write_text(json.dumps({"stage": "migrate", "status": "in-progress", "started_at": "yesterday"}))
    monkeypatch.setattr(system_endpoint, "_UPDATE_STATUS_FILE", status_file)
    moved = time.time() - (system_endpoint._UPDATE_STALE_AFTER.total_seconds() + 60)
    os.utime(status_file, (moved, moved))

    response = await client.get("/api/v1/system/update/status")

    assert response.status_code == 200
    assert response.json()["status"] == "failed"
    assert "within an hour" in response.json()["detail"]


async def test_an_in_progress_run_with_an_unreadable_start_that_moved_lately_stays_in_progress(
    client: AsyncClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#2263 item 2: inside the bound the same broken stamp still reads as running."""
    status_file = tmp_path / "update_status.json"
    status_file.write_text(json.dumps({"stage": "migrate", "status": "in-progress", "started_at": "yesterday"}))
    monkeypatch.setattr(system_endpoint, "_UPDATE_STATUS_FILE", status_file)
    # Moved just now by the clock the app reads, which `--travel-to` moves and the filesystem's stamp does not.
    os.utime(status_file, (time.time(), time.time()))

    response = await client.get("/api/v1/system/update/status")

    assert response.status_code == 200
    assert response.json()["status"] == "in-progress"


async def test_a_running_stage_reports_how_long_it_has_run_by_the_servers_clock(
    client: AsyncClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#2084: the update card shows the running step with its time. The server counts it, so a phone
    whose clock is off still shows the right one; a run that is over, or a status written by an
    updater from before #2084, has none."""
    status_file = tmp_path / "update_status.json"
    monkeypatch.setattr(system_endpoint, "_UPDATE_STATUS_FILE", status_file)
    running = {
        "stage": "frontend_build",
        "status": "in-progress",
        "previous_commit": "abc123",
        "started_at": "20261006T100000Z",
        "stage_started_at": "20261006T100500Z",
        "detail": None,
    }

    status_file.write_text(json.dumps(running))
    with time_machine.travel(datetime(2026, 10, 6, 10, 7, 10, tzinfo=UTC), tick=False):
        data = (await client.get("/api/v1/system/update/status")).json()
    status_file.write_text(json.dumps({**running, "status": "ok", "stage": "done"}))
    with time_machine.travel(datetime(2026, 10, 6, 10, 7, 10, tzinfo=UTC), tick=False):
        over = (await client.get("/api/v1/system/update/status")).json()
    status_file.write_text(json.dumps({k: v for k, v in running.items() if k != "stage_started_at"}))
    with time_machine.travel(datetime(2026, 10, 6, 10, 7, 10, tzinfo=UTC), tick=False):
        older = (await client.get("/api/v1/system/update/status")).json()

    assert data["stage"] == "frontend_build" and data["status"] == "in-progress"
    assert data["stage_elapsed_seconds"] == 130
    assert over["stage_elapsed_seconds"] is None
    assert older["status"] == "in-progress" and older["stage_elapsed_seconds"] is None


@pytest.mark.parametrize("text", ["[]", '"idle"', "42", "null", '{"stage": ["migrate"], "status": "failed"}'])
async def test_a_status_file_that_is_json_but_no_status_reads_as_idle(
    client: AsyncClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, text: str
) -> None:
    """#2170 item 2: JSON that is not an object (or an object the response cannot carry) answered
    500, where the reader promises that a corrupt file reads as idle."""
    status_file = tmp_path / "update_status.json"
    status_file.write_text(text)
    monkeypatch.setattr(system_endpoint, "_UPDATE_STATUS_FILE", status_file)

    response = await client.get("/api/v1/system/update/status")

    assert response.status_code == 200
    assert response.json()["stage"] == "none"
    assert response.json()["status"] == "idle"


def _beating_run(status_file: Path, *, heartbeat: bool | None) -> None:
    """A run started at 10:00 on 9 October 2026, by an updater that beats (or one from before #2170)."""
    run = {"stage": "frontend_build", "status": "in-progress", "previous_commit": "abc123",
           "started_at": "20261009T100000Z", "stage_started_at": "20261009T100000Z", "detail": None}
    if heartbeat is not None:
        run["heartbeat"] = heartbeat
    status_file.write_text(json.dumps(run))


def _moved_at(status_file: Path, when: datetime) -> None:
    os.utime(status_file, (when.timestamp(), when.timestamp()))


async def test_a_run_whose_heartbeat_stopped_minutes_ago_reads_as_failed(
    client: AsyncClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#2170 item 4: a run killed by the out-of-memory killer or a reboot left `in-progress`, and the
    card showed "Updating" with no button for an hour. An updater that beats moves its status file's
    time every half minute; one that has not moved for minutes is dead."""
    status_file = tmp_path / "update_status.json"
    monkeypatch.setattr(system_endpoint, "_UPDATE_STATUS_FILE", status_file)
    _beating_run(status_file, heartbeat=True)
    _moved_at(status_file, datetime(2026, 10, 9, 10, 0, tzinfo=UTC))

    with time_machine.travel(datetime(2026, 10, 9, 10, 5, tzinfo=UTC), tick=False):
        dead = (await client.get("/api/v1/system/update/status")).json()

    assert dead["status"] == "failed"
    assert dead["stage"] == "frontend_build", "the stage it stopped in stays"
    assert "stopped without an outcome" in dead["detail"]
    assert dead["stage_elapsed_seconds"] is None


async def test_a_run_whose_heartbeat_moved_a_moment_ago_still_runs(
    client: AsyncClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A long build of the same run, its file moved forty seconds ago: still in progress."""
    status_file = tmp_path / "update_status.json"
    monkeypatch.setattr(system_endpoint, "_UPDATE_STATUS_FILE", status_file)
    _beating_run(status_file, heartbeat=True)
    _moved_at(status_file, datetime(2026, 10, 9, 10, 24, 20, tzinfo=UTC))

    with time_machine.travel(datetime(2026, 10, 9, 10, 25, tzinfo=UTC), tick=False):
        alive = (await client.get("/api/v1/system/update/status")).json()

    assert alive["status"] == "in-progress"
    assert alive["detail"] is None
    assert alive["stage_elapsed_seconds"] == 25 * 60


@pytest.mark.parametrize("heartbeat", [None, False], ids=["older-updater", "no-progress-block"])
async def test_a_run_that_does_not_beat_keeps_the_hour(
    client: AsyncClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, heartbeat: bool | None
) -> None:
    """An updater from before #2170 (or one whose install.sh had no progress block) never moves the
    file between its steps, so its silence says nothing: the hour from #1569 still decides."""
    status_file = tmp_path / "update_status.json"
    monkeypatch.setattr(system_endpoint, "_UPDATE_STATUS_FILE", status_file)
    _beating_run(status_file, heartbeat=heartbeat)
    _moved_at(status_file, datetime(2026, 10, 9, 10, 0, tzinfo=UTC))

    with time_machine.travel(datetime(2026, 10, 9, 10, 30, tzinfo=UTC), tick=False):
        quiet = (await client.get("/api/v1/system/update/status")).json()

    assert quiet["status"] == "in-progress"


@pytest.mark.parametrize(
    ("heartbeat", "moved", "expected"),
    [
        (True, datetime(2026, 10, 9, 11, 59, 30, tzinfo=UTC), "in-progress"),
        (None, datetime(2026, 10, 9, 10, 0, tzinfo=UTC), "failed"),
        (None, datetime(2026, 10, 9, 11, 59, 30, tzinfo=UTC), "in-progress"),
        (True, datetime(2026, 10, 9, 11, 56, tzinfo=UTC), "failed"),
    ],
    ids=[
        "beating-two-hours-in",
        "not-beating-two-hours-in-quiet-since-the-start",
        "not-beating-two-hours-in-moved-lately",
        "beat-stopped-four-minutes-ago",
    ],
)
async def test_a_beating_run_is_judged_by_its_beat_not_by_the_hour(
    client: AsyncClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    heartbeat: bool | None, moved: datetime, expected: str,
) -> None:
    """#2224 item 1: a run that beats and builds for two hours was called failed by the hour, and a
    run started from a terminal has no unit to stop a second one: the card offered the button again.
    The beat decides for a run that has one; the hour stays for an updater without it, counted since #2263
    from the later of its start and its file's last move."""
    status_file = tmp_path / "update_status.json"
    monkeypatch.setattr(system_endpoint, "_UPDATE_STATUS_FILE", status_file)
    _beating_run(status_file, heartbeat=heartbeat)
    _moved_at(status_file, moved)

    with time_machine.travel(datetime(2026, 10, 9, 12, 0, tzinfo=UTC), tick=False):
        data = (await client.get("/api/v1/system/update/status")).json()

    assert data["status"] == expected, data
    if expected == "in-progress":
        assert data["detail"] is None
        assert data["stage_elapsed_seconds"] == 2 * 60 * 60
