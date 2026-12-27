"""The answers of `endpoints/cloud.py` (#2208)."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class DueJob(BaseModel):
    """A background job that falls due within the window."""

    job: str = Field(..., description="The scheduler's id of the job.")
    at: datetime = Field(..., description="When it runs next (UTC).")

    model_config = ConfigDict(
        json_schema_extra={"example": {"job": "sync_all_accounts", "at": "2026-10-10T06:01:00Z"}}
    )


class BackgroundStatus(BaseModel):
    """Whether the background work that fell due is finished, for the hosting side's waker."""

    done: bool = Field(
        ...,
        description="True when the scheduler runs, no job is running and none falls due within "
        "`due_within_seconds`: the instance may sleep again.",
    )
    scheduler_running: bool = Field(..., description="False while the app is still starting.")
    running: list[str] = Field(..., description="The ids of the jobs running now.")
    due: list[DueJob] = Field(..., description="The jobs that fall due within the window, soonest first.")
    due_within_seconds: int = Field(..., description="The window a job counts as due in.")
    next_run_at: datetime | None = Field(
        ..., description="The soonest next run of any job that waits on nothing, due or not."
    )
    erase_requested_at: datetime | None = Field(
        ..., description="When the tenant asked for their account to be erased, or null."
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "done": False,
                "scheduler_running": True,
                "running": ["sync_all_accounts"],
                "due": [{"job": "close_past_months", "at": "2026-10-10T06:02:00Z"}],
                "due_within_seconds": 300,
                "next_run_at": "2026-10-10T06:02:00Z",
                "erase_requested_at": None,
            }
        }
    )


class EraseRequest(BaseModel):
    """Whether, and when, the tenant asked for their account to be erased."""

    requested_at: datetime | None = Field(
        ..., description="When the erase was requested (UTC), or null when it was not."
    )

    model_config = ConfigDict(json_schema_extra={"example": {"requested_at": "2026-10-10T14:03:11Z"}})
