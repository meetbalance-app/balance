"""The long jobs, started and watched.

THE THREE SLOW ACTIONS IN SETTINGS held an open request until they were finished — minutes, on a
real ledger — and the screen showed a shimmer for the whole of it. The owner reported on
18 September that you see no progress at all, and cannot even tell whether it is doing anything;
his words are quoted in the comment under this docstring.

These routes start the same work and answer at once with where it is. The work itself lives where
it lived: `match_internal_transfers`, `recategorize_all`, the two memory bootstraps,
`retrain_model` — and, since 21 September 2026, `categorization_reset` for starting over. Nothing here decides anything about money or about a category — it
starts, counts, and reports.

THE SYNCHRONOUS ROUTES STAY. `POST /sync/rematch-all` and `POST /sync/bootstrap-category-memory`
answer with a finished result and a script or an API key can still call them; a browser cannot
usefully wait three minutes for one, so the browser uses these instead. Two doors to one room,
and the room is the service layer both of them call.

A SESSION OF ITS OWN, and that is the one thing a background job must not get wrong. The request's
session is closed the moment the request returns — before the job has done anything — so the body
opens `AsyncSessionLocal()` itself and owns it for the run. That is the same shape `main.py` uses
for every scheduled job, for the same reason.
"""


from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, status

from app.api.deps import _is_demo_subprocess
from app.core.database import AsyncSessionLocal
from app.schemas.task import TaskListRead, TaskRead
from app.services import task_queue
from app.services.activity_log import record as record_activity
from app.services.categorization_reset import Level
from app.services.task_queue import TASK_KINDS, StartableKind, Task, TaskAlreadyRunning

logger = logging.getLogger(__name__)

router = APIRouter()


async def _recategorize(task: Task) -> dict[str, int]:
    """The one button (#1291): memory → retrain → transfers → categories.

    One job, in the order that makes each step see the one before it: the memory is read from what
    the reader decided, the model is fitted on that, the transfers are confirmed, and only then is
    everything filed — so a transfer matched here is never filed as spending a moment earlier.
    """
    from app.services.categorization import recategorize_all
    from app.services.categorization_ml import retrain_model
    from app.services.category_memory import (
        bootstrap_from_consistent_history,
        bootstrap_from_overrides,
    )
    from app.services.merchant_lookup import prune_unsupported_user_aliases
    from app.services.transfer_matcher import match_internal_transfers

    async with AsyncSessionLocal() as session:
        task.phase = "memory"
        # What the reader taught stands while a hand-filed row carries it (#1354): the aliases no
        # such row carries go first, and the full walk below files the rows they filed again.
        await prune_unsupported_user_aliases(session)
        overrides = await bootstrap_from_overrides(session)
        history = await bootstrap_from_consistent_history(session)
        # NO COUNT FOR THIS ONE, deliberately. A retrain is a single opaque call into the model;
        # a bar over it would have to invent its denominator, and an invented denominator claims a
        # precision the job does not have. The phase name is the honest answer: this part is
        # running and it does not know how far.
        task.phase = "retrain"
        task.total = None
        await retrain_model(session)
        task.phase = "transfers"
        matched = await match_internal_transfers(session)
        await session.commit()
        task.phase = "categories"
        changed = await recategorize_all(session, on_progress=_reporter(task))
        remembered = overrides["memory_rows_touched"] + history["memory_rows_touched"]
        record_activity(
            session,
            kind="category",
            event="category.resorted",
            detail={"remembered": remembered, "matched": matched, "moved": changed},
        )
        await session.commit()
        return {"memory_rows_touched": remembered, "matched": matched, "recategorized": changed}


def _reset(level: Level):
    """Start over (#1289), one body per level; the service does the work and names the phases."""

    async def body(task: Task) -> dict[str, int]:
        from app.services.categorization_reset import reset_categorisation

        def phase(name: str) -> None:
            task.phase = name
            task.total = None

        async with AsyncSessionLocal() as session:
            out = await reset_categorisation(
                session,
                level=level,
                on_phase=phase,
                on_progress=_reporter(task),
                copy_first=not _is_demo_subprocess(),
            )
            record_activity(
                session,
                kind="category",
                event="category.reset",
                detail={"level": level, "moved": out["recategorized"], "rules": out.get("rules_removed", 0)},
            )
            await session.commit()
            return out

    return body


def _reporter(task: Task):
    """Move the counters on the task the body was handed."""

    def report(done: int, total: int) -> None:
        task.done = done
        task.total = total

    return report


_BODIES = {
    "recategorize": _recategorize,
    "reset_learning": _reset("learning"),
    "reset_all": _reset("all"),
}


@router.post(
    "/{kind}",
    response_model=TaskRead,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Start a long job",
    description=(
        "Starts one of the long jobs and answers at once with its state. Poll `GET /tasks` for "
        "progress. A kind that is already running is refused with 409 rather than started twice."
    ),
)
async def start_task(kind: StartableKind) -> TaskRead:
    """Start `kind` in the background and answer with the task as it stands."""
    if kind not in TASK_KINDS:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No such task: {kind}")
    try:
        task = await task_queue.run(kind, _BODIES[kind])
    except TaskAlreadyRunning as exc:
        # 409, NOT a second start: since #1456 `recategorize_all` makes a concurrent caller wait its
        # turn, so a second start would queue a second full pass behind the first.
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    return TaskRead.model_validate(task.as_dict())


@router.get(
    "",
    response_model=TaskListRead,
    summary="What the long jobs are doing",
    description=(
        "Every job kind that has run since this process started, with its progress. A finished "
        "job stays until the same kind is started again, so the screen can say what the last run "
        "did. Empty after a restart, because nothing survives one."
    ),
)
async def list_tasks() -> TaskListRead:
    """Return the state of every job kind this process knows about."""
    return TaskListRead.model_validate({"tasks": task_queue.snapshot()})
