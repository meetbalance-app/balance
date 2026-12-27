"""The activity row's list (#1454): what runs now, and what finished or failed in the last day.

The designer's A4 of 25 September 2026 makes the sync row in the account menu the one place for
every long job. What is pinned here is the read that feeds it: one shape for the places the jobs
keep their state, the finished half read from what the jobs wrote down — so it is there again after
a reload — nothing older than a day, and nothing that is not the end of a long job.
"""

from __future__ import annotations

import asyncio
from datetime import timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import activity as activity_endpoint
from app.core.timezone import now_utc
from app.models.categorization_governance import ModelTrainingRun
from app.schemas.dashboard import SyncStatus
from app.services import categorization_ml, task_queue
from app.services.activity_log import record


@pytest.fixture(autouse=True)
def _quiet(monkeypatch: pytest.MonkeyPatch):
    """No sync, no retrain and no queued job unless a test starts one — all three are module state."""
    task_queue.reset_for_tests()
    monkeypatch.setattr(activity_endpoint, "get_sync_status", lambda: SyncStatus(status="ok"))
    monkeypatch.setattr(categorization_ml, "_retrains_running", 0)
    yield
    task_queue.reset_for_tests()


def _training_run(run_id: str, *, status: str, samples: int, ago: timedelta) -> ModelTrainingRun:
    return ModelTrainingRun(
        id=run_id,
        model_name="categorization_tfidf_lr",
        model_version="v1",
        dataset_size=samples,
        metrics_json={},
        status=status,
        finished_at=now_utc() - ago,
    )


async def _settled(task: task_queue.Task) -> None:
    for _ in range(200):
        if task.status != "running":
            return
        await asyncio.sleep(0.01)


@pytest.mark.asyncio
async def test_what_ended_in_the_last_day_is_listed_newest_first(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    now = now_utc()
    record(db_session, kind="sync", event="sync.failed", detail={"error": "Consent expired"}, failed=True, occurred_at=now - timedelta(minutes=30))
    record(db_session, kind="sync", event="sync.ran", detail={"accounts": 3, "transactions": 14}, occurred_at=now - timedelta(hours=2))
    # A round with no bank linked fetched no account: not a sync that happened.
    record(db_session, kind="sync", event="sync.ran", detail={"accounts": 0, "transactions": 0}, occurred_at=now - timedelta(hours=1))
    record(db_session, kind="import", event="import.committed", detail={"filename": "ing-2026.csv", "imported": 3000}, occurred_at=now - timedelta(hours=3))
    record(db_session, kind="category", event="category.resorted", detail={"remembered": 4, "matched": 2, "moved": 212}, occurred_at=now - timedelta(hours=4))
    record(db_session, kind="category", event="category.reset", detail={"level": "all", "moved": 90, "rules": 3}, occurred_at=now - timedelta(hours=5))
    # Not the end of a long job, and older than a day: neither is listed.
    record(db_session, kind="rule", event="rule.created", detail={"pattern": "x"}, occurred_at=now - timedelta(minutes=10))
    record(db_session, kind="import", event="import.committed", detail={"filename": "old.csv", "imported": 5}, occurred_at=now - timedelta(hours=25))
    db_session.add(_training_run("mlrun_ok", status="completed", samples=470, ago=timedelta(minutes=40)))
    # Too few corrections to learn from: a finished run, and no news.
    db_session.add(_training_run("mlrun_idle", status="completed", samples=0, ago=timedelta(minutes=50)))
    db_session.add(_training_run("mlrun_bad", status="failed", samples=0, ago=timedelta(hours=6)))
    await db_session.commit()

    body = (await client.get("/api/v1/activity/recent")).json()
    assert body["running"] == []
    assert [(o["kind"], o["failed"]) for o in body["finished"]] == [
        ("sync", True),
        ("retrain", False),
        ("sync", False),
        ("import", False),
        ("recategorize", False),
        ("reset_all", False),
        ("retrain", True),
    ]
    outcomes = {o["id"]: o for o in body["finished"]}
    assert outcomes["retrain:mlrun_ok"]["detail"] == {"samples": 470}
    imported = next(o for o in body["finished"] if o["kind"] == "import")
    assert imported["detail"]["filename"] == "ing-2026.csv"
    assert imported["detail"]["imported"] == 3000
    # Marked as UTC on the wire, like the log's own rows.
    assert all(o["finished_at"].endswith(("Z", "+00:00")) for o in body["finished"])
    # The ids hold from one read to the next: that is how a screen tells news from what it showed.
    again = (await client.get("/api/v1/activity/recent")).json()
    assert [o["id"] for o in again["finished"]] == [o["id"] for o in body["finished"]]


@pytest.mark.asyncio
async def test_what_runs_now_is_one_shape_with_its_phase_and_counter(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        activity_endpoint,
        "get_sync_status",
        lambda: SyncStatus(status="ok", is_syncing=True, phase="transactions", accounts_total=7, current_account_index=3),
    )
    monkeypatch.setattr(categorization_ml, "_retrains_running", 1)
    gate = asyncio.Event()

    async def resorting(task: task_queue.Task) -> dict[str, int]:
        task.phase = "categories"
        task.done, task.total = 1240, 26000
        await gate.wait()
        return {}

    task = await task_queue.run("recategorize", resorting)
    for _ in range(100):
        if task.phase == "categories":
            break
        await asyncio.sleep(0.01)

    body = (await client.get("/api/v1/activity/recent")).json()
    assert body["running"] == [
        {"kind": "sync", "phase": "transactions", "done": 3, "total": 7, "file": None},
        # The retrain running now is the re-sort's own phase, not a second job.
        {"kind": "recategorize", "phase": "categories", "done": 1240, "total": 26000, "file": None},
    ]

    gate.set()
    await _settled(task)
    body = (await client.get("/api/v1/activity/recent")).json()
    # On its own a retrain says what it is doing, and invents no counter for it.
    assert body["running"] == [
        {"kind": "sync", "phase": "transactions", "done": 3, "total": 7, "file": None},
        {"kind": "retrain", "phase": "retrain", "done": None, "total": None, "file": None},
    ]


@pytest.mark.asyncio
async def test_a_job_that_stopped_badly_is_listed_as_failed(client: AsyncClient) -> None:
    async def broken(task: task_queue.Task) -> dict[str, int]:
        raise RuntimeError("the disk is full")

    await _settled(await task_queue.run("reset_all", broken))
    body = (await client.get("/api/v1/activity/recent")).json()
    assert body["running"] == []
    assert [(o["kind"], o["failed"]) for o in body["finished"]] == [("reset_all", True)]
    assert body["finished"][0]["id"].startswith("task:reset_all:")


@pytest.mark.asyncio
async def test_a_retrain_says_it_runs_until_it_ends_even_when_it_fails(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    gate = asyncio.Event()

    async def slow(session: AsyncSession) -> int:
        await gate.wait()
        return 0

    monkeypatch.setattr(categorization_ml, "_retrain", slow)
    job = asyncio.create_task(categorization_ml.retrain_model(db_session))
    for _ in range(100):
        if categorization_ml.retrain_running():
            break
        await asyncio.sleep(0.01)
    assert categorization_ml.retrain_running()
    gate.set()
    assert await job == 0
    assert not categorization_ml.retrain_running()

    async def broken(session: AsyncSession) -> int:
        raise RuntimeError("no model today")

    monkeypatch.setattr(categorization_ml, "_retrain", broken)
    with pytest.raises(RuntimeError):
        await categorization_ml.retrain_model(db_session)
    assert not categorization_ml.retrain_running()


@pytest.mark.asyncio
async def test_a_failed_retrain_says_why(client: AsyncClient, db_session: AsyncSession) -> None:
    """The reason `retrain_model` keeps travels with the failed row (#1660); it used to be dropped."""
    said = _training_run("mlrun_said", status="failed", samples=0, ago=timedelta(minutes=5))
    said.metrics_json = {"error": "database is locked"}
    db_session.add(said)
    db_session.add(_training_run("mlrun_mute", status="failed", samples=0, ago=timedelta(minutes=9)))
    await db_session.commit()

    outcomes = {o["id"]: o for o in (await client.get("/api/v1/activity/recent")).json()["finished"]}
    assert outcomes["retrain:mlrun_said"]["detail"] == {"error": "database is locked"}
    # A run from before the reason was kept says nothing, rather than an empty reason.
    assert outcomes["retrain:mlrun_mute"]["detail"] == {}
