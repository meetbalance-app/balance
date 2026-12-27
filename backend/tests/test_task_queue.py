"""The long jobs answer at once, and say how far they are while they run.

Three slow actions in settings used to hold an open request until they were done — minutes on a
real ledger — and the screen could only shimmer. These tests hold the two properties that make the
difference: the POST comes back before the work does, and the counters MOVE.
"""

from __future__ import annotations

import asyncio

import pytest
from httpx import AsyncClient

from app.services import task_queue


@pytest.fixture(autouse=True)
def _empty_registry() -> None:
    """The registry is module state, so a test that leaves a run behind poisons the next one."""
    task_queue.reset_for_tests()
    yield
    task_queue.reset_for_tests()


@pytest.mark.asyncio
async def test_a_start_answers_before_the_work_is_done() -> None:
    """The whole point: 202 while it is still going, not 200 when it has finished.

    The body is held open on an event this test controls, so "the POST returned while the work was
    still running" is asserted rather than raced for.
    """
    gate = asyncio.Event()
    entered = asyncio.Event()

    async def slow(task: task_queue.Task) -> dict[str, int]:
        entered.set()
        await gate.wait()
        return {"rows": 7}

    task = await task_queue.run("recategorize", slow)
    await asyncio.wait_for(entered.wait(), timeout=2)

    # It answered, and the work has not finished.
    assert task.status == "running"
    assert task_queue.is_running("recategorize")
    assert task.finished_at is None

    gate.set()
    for _ in range(200):
        if task.status != "running":
            break
        await asyncio.sleep(0.01)
    assert task.status == "done"
    assert task.result == {"rows": 7}
    assert task.finished_at is not None


@pytest.mark.asyncio
async def test_the_counters_move_while_it_runs() -> None:
    """`done` and `total` are what the screen draws instead of a shimmer."""
    step = asyncio.Event()
    # HELD MID-RUN ON PURPOSE. `await asyncio.sleep(0)` yields but does not wait, so the body ran
    # to its end before this test looked and the first draft measured the FINAL counters while
    # believing it had caught them halfway.
    resume = asyncio.Event()

    async def counting(task: task_queue.Task) -> dict[str, int]:
        task.phase = "categories"
        task.total = 26_000
        task.done = 1_240
        step.set()
        await resume.wait()
        task.done = 26_000
        return {"recategorized": 3}

    task = await task_queue.run("recategorize", counting)
    await asyncio.wait_for(step.wait(), timeout=2)
    assert (task.phase, task.done, task.total) == ("categories", 1_240, 26_000)
    resume.set()

    for _ in range(200):
        if task.status != "running":
            break
        await asyncio.sleep(0.01)
    assert task.done == 26_000


@pytest.mark.asyncio
async def test_a_second_start_is_refused_rather_than_run_twice() -> None:
    """Two runs of one kind would fight over the same rows."""
    gate = asyncio.Event()

    async def held(task: task_queue.Task) -> dict[str, int]:
        await gate.wait()
        return {}

    await task_queue.run("reset_learning", held)
    with pytest.raises(task_queue.TaskAlreadyRunning):
        await task_queue.run("reset_learning", held)
    gate.set()


@pytest.mark.asyncio
async def test_a_failure_is_recorded_on_the_task_and_not_raised_at_the_caller() -> None:
    """By the time a background job fails, the request that started it is long gone."""

    async def boom(task: task_queue.Task) -> dict[str, int]:
        raise ValueError("the ledger disagreed")

    task = await task_queue.run("reset_all", boom)
    for _ in range(200):
        if task.status != "running":
            break
        await asyncio.sleep(0.01)
    assert task.status == "error"
    assert task.error is not None and "the ledger disagreed" in task.error
    assert task.finished_at is not None


@pytest.mark.asyncio
async def test_a_failure_is_one_readable_line_and_not_the_whole_statement() -> None:
    """A SQLAlchemy error carries its statement and every bound parameter in its own `str()`.

    The first draft of this registry put 15,000 characters of `INSERT INTO … VALUES (?, ?, …)` on
    the settings screen — measured on the review instance. The screen gets the first line; the log
    keeps the rest.
    """

    async def wordy(task: task_queue.Task) -> dict[str, int]:
        raise RuntimeError("FOREIGN KEY constraint failed\n[SQL: INSERT INTO x VALUES " + "(?), " * 400)

    task = await task_queue.run("recategorize", wordy)
    for _ in range(200):
        if task.status != "running":
            break
        await asyncio.sleep(0.01)
    assert task.error is not None
    assert len(task.error) <= 200, len(task.error)
    assert "FOREIGN KEY constraint failed" in task.error
    assert "INSERT INTO" not in task.error


@pytest.mark.asyncio
async def test_the_endpoints_start_and_report(client: AsyncClient) -> None:
    """The two routes a screen uses, end to end — and an unknown kind is a 404, not a start."""
    empty = await client.get("/api/v1/tasks")
    assert empty.status_code == 200
    assert empty.json() == {"tasks": []}

    started = await client.post("/api/v1/tasks/recategorize")
    assert started.status_code == 202
    body = started.json()
    assert body["kind"] == "recategorize"
    assert body["status"] in ("running", "done", "error")

    listed = await client.get("/api/v1/tasks")
    assert listed.status_code == 200
    kinds = [t["kind"] for t in listed.json()["tasks"]]
    assert kinds == ["recategorize"]

    # A path parameter is not an open door into the service layer.
    nonsense = await client.post("/api/v1/tasks/drop_everything")
    assert nonsense.status_code in (404, 422)


@pytest.mark.asyncio
async def test_a_kind_already_running_is_a_409(client: AsyncClient) -> None:
    """The screen can tell "already going" from "did nothing", which it could not before."""
    gate = asyncio.Event()

    async def held(task: task_queue.Task) -> dict[str, int]:
        await gate.wait()
        return {}

    await task_queue.run("reset_all", held)
    try:
        refused = await client.post("/api/v1/tasks/reset_all")
        assert refused.status_code == 409
    finally:
        gate.set()
