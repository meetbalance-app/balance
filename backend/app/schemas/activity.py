"""The activity log on the wire — what a reader would ask about, one row per thing that happened."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

ActivityKindRead = Literal[
    "access", "sync", "import", "rule", "category", "receipt", "backup", "update", "setting", "waitlist", "journal"
]


class ActivityEventRead(BaseModel):
    """One thing that happened. `event` is a key the frontend translates; `detail` holds the
    facts that sentence needs — counts, a file name, a pattern — and never an amount."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": 412,
                "occurred_at": "2026-09-19T08:12:03",
                "kind": "rule",
                "event": "rule.created",
                "detail": {"pattern": "(?i)netflix", "field": "counterparty_name", "moved": 14},
                "failed": False,
            }
        }
    )

    id: int = Field(..., description="Row id; access rows carry their `login_audit` id, negated, so the two tables cannot collide.")
    occurred_at: datetime = Field(..., description="When it happened, naive UTC like every audit column.")
    kind: ActivityKindRead = Field(..., description="One of the ten kinds the screen filters on — or `journal`, the backend's own log lines, read only when asked for by name.")
    event: str = Field(..., description="`<kind>.<what>` — a key the frontend renders as a sentence.")
    detail: dict[str, Any] = Field(default_factory=dict, description="The facts that sentence needs. Never an amount, never a counterparty.")
    failed: bool = Field(default=False, description="The one flag the screen shouts about: a failed sync, an aborted import, a refused login.")


class ActivityPage(BaseModel):
    """A page of the log, newest first, plus what the screen prints in its foot."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "items": [
                    {
                        "id": 412,
                        "occurred_at": "2026-09-19T08:12:03Z",
                        "kind": "rule",
                        "event": "rule.created",
                        "detail": {"pattern": "(?i)netflix", "field": "counterparty_name", "moved": 14},
                        "failed": False,
                    }
                ],
                "total": 73,
                "retention_days": 30,
                "span_from": "2026-08-21",
                "span_to": "2026-09-19",
            }
        }
    )

    items: list[ActivityEventRead] = Field(
        default_factory=list, description="This page of rows, newest first — at most `limit` of them."
    )
    total: int = Field(..., description="How many rows match the filters in total, within the retention window.")
    retention_days: int = Field(..., description="Rows older than this many days are pruned nightly; the screen says so in its foot.")
    span_from: date | None = Field(
        default=None,
        description="The local day of the oldest row the window holds, over ALL rows and not the filter — the earliest day the date range can reach. Null on an empty log.",
    )
    span_to: date | None = Field(
        default=None,
        description="The local day of the newest row the window holds, over all rows and not the filter. Null on an empty log.",
    )


class ActivityRunningRead(BaseModel):
    """A long job running now, in the one shape the account menu's activity row reads (#1454)."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {"kind": "recategorize", "phase": "categories", "done": 1240, "total": 26000}
        }
    )

    kind: str = Field(
        ...,
        description="`sync`, `import`, `recategorize`, `reset_learning`, `reset_all` or `retrain`. A string, not a closed list: a read model narrower than the jobs that feed it would fail the whole answer on the next kind.",
    )
    phase: str | None = Field(
        default=None,
        description="Which part of the job is running, as a key the frontend translates; null before the first.",
    )
    done: int | None = Field(
        default=None,
        description="How far the counted part is — the account a sync is on (1-based), the rows a re-sort has filed, the chosen rows of the files an import has saved. Null when the part is not counted.",
    )
    total: int | None = Field(
        default=None,
        description="What the counted part will reach, or null: a retrain is one opaque call, and a denominator invented for it would claim a precision the job does not have.",
    )
    file: str | None = Field(
        default=None,
        description="The file an import is on, by its uploaded name; null for every other job.",
    )


class ActivityOutcomeRead(BaseModel):
    """A long job that finished or failed in the last day: counts and names, never a sentence."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "event:412",
                "kind": "sync",
                "finished_at": "2026-09-25T07:12:03Z",
                "failed": False,
                "detail": {"accounts": 3, "transactions": 14},
            }
        }
    )

    id: str = Field(
        ...,
        description="Stable for as long as the outcome is listed — `event:<id>`, `retrain:<run id>`, `task:<kind>:<when>` — so a screen can tell a new outcome from one it has shown.",
    )
    kind: str = Field(
        ..., description="`sync`, `import`, `recategorize`, `reset_learning`, `reset_all` or `retrain`."
    )
    finished_at: datetime = Field(..., description="When it ended, marked as UTC.")
    failed: bool = Field(default=False, description="True when it stopped badly.")
    detail: dict[str, Any] = Field(
        default_factory=dict,
        description="The facts its one line needs — the accounts and transactions of a sync, the file and rows of an import, the rows a re-sort moved, the examples a retrain learned from, the error of a failed sync or import. Never an amount.",
    )


class ActivityRecent(BaseModel):
    """What the account menu's activity row shows: what runs now, and what ended in the last day."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "running": [{"kind": "sync", "phase": "transactions", "done": 3, "total": 7}],
                "finished": [
                    {
                        "id": "event:412",
                        "kind": "import",
                        "finished_at": "2026-09-25T07:12:03Z",
                        "failed": False,
                        "detail": {"filename": "ing-2026.csv", "imported": 3000},
                    }
                ],
            }
        }
    )

    running: list[ActivityRunningRead] = Field(
        default_factory=list, description="The long jobs running now."
    )
    finished: list[ActivityOutcomeRead] = Field(
        default_factory=list,
        description="What finished or failed in the last 24 hours, newest first.",
    )
