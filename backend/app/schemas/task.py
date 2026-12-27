"""What a long job looks like on the wire.

A READ MODEL NARROWER THAN THE WRITER IS A 500 ON THE WHOLE LIST (#631), so every field here is
as wide as the registry can actually make it: `total` is null until a phase has counted its work,
`phase` is null before the first one starts, and `result` is an open map because each kind
produces a different pair of numbers and a closed shape would refuse the next kind.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

TaskKindRead = Literal["recategorize", "reset_learning", "reset_all", "import"]
TaskStatusRead = Literal["running", "done", "error"]


class TaskRead(BaseModel):
    """One run of one job kind, as a screen reads it."""

    kind: TaskKindRead = Field(..., description="Which long job this is.")
    status: TaskStatusRead = Field(..., description="Running, finished, or stopped badly.")
    phase: str | None = Field(
        default=None,
        description=(
            "Which part of a multi-step job is running, as a key the frontend translates — "
            "`transfers`, `memory`, `retrain`, `categories`; for an import `read`, `save`, `link`, "
            "`sort`. Null before the first phase starts."
        ),
    )
    done: int = Field(default=0, description="Rows processed in the current counted phase.")
    total: int | None = Field(
        default=None,
        description=(
            "Rows the current phase will process, or null when the phase cannot be counted — a "
            "retrain is one opaque call, and a denominator invented for it would claim a "
            "precision the job does not have."
        ),
    )
    started_at: str = Field(..., description="When this run started (ISO 8601, UTC).")
    finished_at: str | None = Field(
        default=None, description="When it finished, or null while it is still going."
    )
    result: dict[str, int] = Field(
        default_factory=dict,
        description="What the finished run produced — the pair of numbers its sentence needs.",
    )
    error: str | None = Field(
        default=None,
        description="Why it stopped, when it stopped badly. Never a traceback; the log has that.",
    )
    file: str | None = Field(
        default=None,
        description="The file an import is working on, by its uploaded name. Null for every other kind.",
    )
    runs: list[str] = Field(
        default_factory=list,
        description=(
            "The import runs a finished import stamped, one per file that wrote rows — the handles "
            "for undoing it. Empty for every other kind."
        ),
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "kind": "recategorize",
                "status": "running",
                "phase": "categories",
                "done": 1240,
                "total": 26000,
                "started_at": "2026-09-18T19:02:11.412000+00:00",
                "finished_at": None,
                "result": {},
                "error": None,
            }
        }
    )


class TaskListRead(BaseModel):
    """Every job kind this process has something to say about."""

    tasks: list[TaskRead] = Field(default_factory=list, description="One entry per job kind.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "tasks": [
                    {
                        "kind": "recategorize",
                        "status": "running",
                        "phase": "categories",
                        "done": 1240,
                        "total": 26000,
                        "started_at": "2026-09-18T19:02:11.412000+00:00",
                        "finished_at": None,
                        "result": {},
                        "error": None,
                    }
                ]
            }
        }
    )
