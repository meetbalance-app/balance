"""The long jobs, and where they say how far they are.

WHY THIS EXISTS. Three actions in settings walk the whole transaction table, which on a large ledger
takes minutes: re-deriving transfers and categories, re-filing everything after a retrain, and the
retrain itself. A synchronous request with a shimmer says *that* something is happening and never
*how far*.

IN MEMORY, NOT IN A TABLE, and that is a decision rather than a shortcut, the shape
`system_merchants.py` keeps its seed and enrich jobs in. This app is single-user and single-process
by construction — one uvicorn, one SQLite file, a `balance` unit that owns both — so a dict is the
whole truth about what is running, and a table would only be a slower copy of it that also has to be
pruned.

WHAT A RESTART DOES, said out loud because it is the one thing an in-memory registry decides for
you: the registry goes with the process, so after a restart nothing is running and nothing claims to
be. That is correct rather than convenient — the work itself died with the process, and a row in a
table would have outlived it and gone on saying `running` about a job with nobody behind it. The
screen's poll then finds no job and stops, which is exactly what happened.

ONE OF A KIND AT A TIME. Two runs of the same job would fight over the same rows; `recategorize_all`
serialises its own callers (#1456), so a second start would only queue a second full pass behind the
first. Here the refusal is explicit and has a name, so the screen can say "it is already going".
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal

logger = logging.getLogger(__name__)

#: The kinds a screen starts by name at `POST /tasks/{kind}`.
StartableKind = Literal["recategorize", "reset_learning", "reset_all"]
#: Every kind this registry runs. An import (#1541) carries files, so it is started at its own
#: route (`POST /transactions/import/bank/start`) and never by name.
TaskKind = Literal[StartableKind, "import"]
TaskStatus = Literal["running", "done", "error"]

#: Every kind the task route can start. A kind not on it cannot be started there, which is what
#: keeps the endpoint's path parameter from being an open door into the service layer.
TASK_KINDS: tuple[StartableKind, ...] = ("recategorize", "reset_learning", "reset_all")


@dataclass
class Task:
    """One run of one kind, and everything a screen needs to draw it.

    `done` and `total` are the pair the reader asked for — "1,240 of 26,000" rather than a
    shimmer. `total` is None while the job has not counted its work yet, and a phase that cannot
    be counted (a retrain is one opaque call into scikit-learn) leaves it None for its whole run:
    a bar that invents a denominator is worse than no bar, because it claims a precision the job
    does not have.
    """

    kind: TaskKind
    status: TaskStatus = "running"
    #: Which part of a multi-step job is running, as a key the frontend translates.
    phase: str | None = None
    done: int = 0
    total: int | None = None
    started_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())
    finished_at: str | None = None
    #: What the job produced, for the sentence that replaces the progress line when it is over.
    result: dict[str, int] = field(default_factory=dict)
    #: The reason it stopped, when it stopped badly. Never a traceback: the log has that.
    error: str | None = None
    #: The file an import is working on, by the name it was uploaded under; None for other kinds.
    file: str | None = None
    #: The import runs a finished import stamped, one per file that wrote rows — the handles its
    #: done panel undoes it by (#1041). Empty for other kinds.
    runs: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, object]:
        return {
            "kind": self.kind,
            "status": self.status,
            "phase": self.phase,
            "done": self.done,
            "total": self.total,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "result": dict(self.result),
            "error": self.error,
            "file": self.file,
            "runs": list(self.runs),
        }


def _one_line(exc: BaseException) -> str:
    """The failure in a sentence a reader can hold, never the whole of it.

    THE FIRST LINE AND 200 CHARACTERS, measured rather than guessed: a SQLAlchemy `IntegrityError`
    carries the statement and every bound parameter in its own `str()`, and the first draft of this
    put 15,000 characters of `INSERT INTO … VALUES (?, ?, …)` on the settings screen. The detail is
    not lost — `logger.exception` above writes the whole thing, traceback included, which is where
    a person goes who needs it.
    """
    first = str(exc).splitlines()[0].strip() if str(exc).strip() else ""
    said = f"{type(exc).__name__}: {first}" if first else type(exc).__name__
    return said if len(said) <= 200 else said[:199] + "\u2026"


class TaskAlreadyRunning(RuntimeError):
    """A second start for a kind that is already going."""

    def __init__(self, kind: TaskKind) -> None:
        super().__init__(f"{kind} is already running")
        self.kind = kind


#: The whole registry. One entry per kind: a finished task stays until the same kind is started
#: again, because "what did the last run do" is the question the screen asks after the progress
#: line goes away.
_tasks: dict[TaskKind, Task] = {}


def current(kind: TaskKind) -> Task | None:
    """The task of that kind, running or last finished — None when it has never run."""
    return _tasks.get(kind)


def snapshot() -> list[dict[str, object]]:
    """Every kind that has something to say, newest state first."""
    return [task.as_dict() for task in _tasks.values()]


def is_running(kind: TaskKind) -> bool:
    task = _tasks.get(kind)
    return task is not None and task.status == "running"


async def run(
    kind: TaskKind,
    body: Callable[[Task], Awaitable[dict[str, int]]],
) -> Task:
    """Start one run of `kind`, with `body` reporting into the task it is handed.

    The body receives its own `Task` and is expected to move `phase`, `total` and `done` as it
    goes; whatever it returns becomes `result`. An exception is recorded on the task and logged —
    it never escapes into the request that started the job, because by then that request is long
    gone.
    """
    if is_running(kind):
        raise TaskAlreadyRunning(kind)

    task = Task(kind=kind)
    _tasks[kind] = task

    async def _go() -> None:
        try:
            task.result = await body(task)
            task.status = "done"
        except asyncio.CancelledError:
            # A shutdown mid-job. Say so rather than leaving `running` behind for a poll that
            # will never be answered — though in practice the registry dies with the process.
            task.status = "error"
            task.error = "cancelled"
            raise
        except Exception as exc:  # noqa: BLE001 — the job's own failure is the task's result
            logger.exception("Background task %s failed.", kind)
            task.status = "error"
            task.error = _one_line(exc)
        finally:
            task.finished_at = datetime.now(UTC).isoformat()

    # A reference is kept so the loop cannot collect the task mid-flight (asyncio's own warning).
    background = asyncio.create_task(_go())
    _running_handles.add(background)
    background.add_done_callback(_running_handles.discard)
    return task


#: Strong references to the asyncio tasks in flight. Without these the event loop is free to
#: garbage-collect a running task, which is a documented way to lose work silently.
_running_handles: set[asyncio.Task[None]] = set()


def reset_for_tests() -> None:
    """Empty the registry. Tests only — nothing in the app has a reason to forget a run."""
    _tasks.clear()
