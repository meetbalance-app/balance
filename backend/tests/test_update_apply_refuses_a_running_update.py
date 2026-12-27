"""#2237 item 3 — POST /system/update/apply refuses while an update runs, by the update status's own verdict.

The route checked only that the script exists and its five-minute in-process limit, so a second
tab, a direct API call or a press after five minutes started a second apply_update.sh beside a run
still in flight (one started from a terminal, or before a restart reset the limit). It now reads
GET /system/update/status's verdict: `in-progress` is a 409 with a code the screen translates; a
run that verdict calls dead (its beat stopped, or no outcome within the hour) no longer holds it.
"""

from __future__ import annotations

import ast
import json
import os
import time
from pathlib import Path

import pytest
from httpx import AsyncClient

from app.api.v1.endpoints import system as system_endpoint

pytestmark = pytest.mark.asyncio


@pytest.fixture
def launches(own_session: None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """A script that exists, the rate limit long past, a `_run_update` that only notes it ran, and the
    activity log the press writes on the test database."""
    script = tmp_path / "apply_update.sh"
    script.write_text("#!/bin/bash\n", encoding="utf-8")
    monkeypatch.setattr(system_endpoint, "_UPDATE_SCRIPT", script)
    monkeypatch.setattr(system_endpoint, "_UPDATE_STATUS_FILE", tmp_path / "update_status.json")
    monkeypatch.setattr(system_endpoint, "_last_update_request", float("-inf"))
    ran: list[str] = []

    async def _run_update() -> None:
        ran.append("launched")

    monkeypatch.setattr(system_endpoint, "_run_update", _run_update)
    return ran


def _status(tmp_path: Path, *, heartbeat: bool, silent_for: float, started_at: str = "20261011T100000Z") -> None:
    path = tmp_path / "update_status.json"
    run = {"stage": "frontend_build", "status": "in-progress", "started_at": started_at, "heartbeat": heartbeat}
    path.write_text(json.dumps(run), encoding="utf-8")
    moved = time.time() - silent_for
    os.utime(path, (moved, moved))


async def test_a_second_update_is_refused_while_one_beats(client: AsyncClient, tmp_path: Path, launches: list[str]) -> None:
    _status(tmp_path, heartbeat=True, silent_for=10)

    response = await client.post("/api/v1/system/update/apply")

    assert response.status_code == 409, response.text
    assert response.json()["detail"]["code"] == "update.in_progress"
    assert launches == [], "no second apply_update.sh beside the running one"
    assert system_endpoint._last_update_request == float("-inf"), "a refusal does not start the five-minute limit"


async def test_a_run_whose_beat_stopped_does_not_hold_the_next_update(
    client: AsyncClient, tmp_path: Path, launches: list[str]
) -> None:
    _status(tmp_path, heartbeat=True, silent_for=10 * 60)

    response = await client.post("/api/v1/system/update/apply")

    assert response.status_code == 202, response.text
    assert launches == ["launched"]


async def test_a_run_with_an_unreadable_start_does_not_hold_it_after_the_bound(
    client: AsyncClient, tmp_path: Path, launches: list[str]
) -> None:
    """#2263 item 2: an in-progress status without a heartbeat and without a readable stamp is judged by
    the file's age."""
    _status(
        tmp_path,
        heartbeat=False,
        silent_for=system_endpoint._UPDATE_STALE_AFTER.total_seconds() + 60,
        started_at="yesterday",
    )

    response = await client.post("/api/v1/system/update/apply")

    assert response.status_code == 202, response.text
    assert launches == ["launched"]


# (heartbeat, seconds since the file moved, started_at, in flight?); "now" is the clock at the test
_ONE_ANSWER_CASES = [
    (True, 10, "now", True),
    (True, 10 * 60, "now", False),
    (False, 10, "now", True),
    (False, 10, "20200101T000000Z", True),
    (False, 2 * 3600, "20200101T000000Z", False),
    (False, 2 * 3600, "now", True),
    (False, 10, "yesterday", True),
    (False, 2 * 3600, "yesterday", False),
    (False, 2 * 3600, "29991231T000000Z", False),
]


@pytest.mark.parametrize(("heartbeat", "silent_for", "started_at", "in_flight"), _ONE_ANSWER_CASES)
async def test_one_status_file_gives_one_answer_in_all_three_readers(
    client: AsyncClient,
    tmp_path: Path,
    launches: list[str],
    monkeypatch: pytest.MonkeyPatch,
    heartbeat: bool,
    silent_for: float,
    started_at: str,
    in_flight: bool,
) -> None:
    """#2263 item 3: main._update_in_flight, GET /update/status and POST /update/apply judge "an update
    is running" by one helper, so the same file gets the same answer from each."""
    from app import main

    monkeypatch.setattr(main, "data_dir", lambda: tmp_path)
    if started_at == "now":
        started_at = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    _status(tmp_path, heartbeat=heartbeat, silent_for=silent_for, started_at=started_at)

    status = (await client.get("/api/v1/system/update/status")).json()["status"]
    startup = main._update_in_flight()
    applied = await client.post("/api/v1/system/update/apply")

    assert (status == "in-progress") is in_flight
    assert startup is in_flight
    assert (applied.status_code == 409) is in_flight, applied.text
    assert launches == ([] if in_flight else ["launched"])


async def test_a_run_without_a_beat_and_no_outcome_within_the_hour_does_not_hold_it(
    client: AsyncClient, tmp_path: Path, launches: list[str]
) -> None:
    """Quiet for two hours as well: since #2263 a run without a beat is aged from the later of its start
    and its file's last move, so a file that moved lately still holds it (the three-readers test)."""
    _status(tmp_path, heartbeat=False, silent_for=2 * 3600, started_at="20200101T000000Z")

    response = await client.post("/api/v1/system/update/apply")

    assert response.status_code == 202, response.text
    assert launches == ["launched"]


async def test_with_no_run_in_flight_the_update_starts_as_before(
    client: AsyncClient, tmp_path: Path, launches: list[str]
) -> None:
    (tmp_path / "update_status.json").write_text(json.dumps({"stage": "done", "status": "ok"}), encoding="utf-8")

    response = await client.post("/api/v1/system/update/apply")

    assert response.status_code == 202, response.text
    assert launches == ["launched"]


def test_a_box_up_less_than_five_minutes_is_not_held_by_the_limit() -> None:
    """The limit starts at minus infinity, not 0.0: `time.monotonic()` counts from boot, so 0.0 held
    the first press of a box (or a CI runner) up less than five minutes as "requested recently"."""
    fresh = system_endpoint.time.monotonic() - 1.0
    assert fresh - float("-inf") >= system_endpoint._UPDATE_MIN_INTERVAL_S
    default = next(
        node.value
        for node in ast.parse(Path(system_endpoint.__file__).read_text(encoding="utf-8")).body
        if isinstance(node, ast.Assign)
        and any(getattr(t, "id", None) == "_last_update_request" for t in node.targets)
    )
    assert ast.unparse(default) == "float('-inf')"
