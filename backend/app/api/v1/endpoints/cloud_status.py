"""`GET /api/cloud/background`: whether the background work that fell due is finished (#2208).

For the hosting side's waker, from `services/background_work`.
It answers `CLOUD_STATUS_TOKEN` alone, and that token opens nothing else: this router is mounted
outside /api/v1 (in `main.py`), so the API's own gate never runs for it and never lets that token
in anywhere. The waker so never holds `API_TOKEN`, which opens every route and every transaction.
A session, a named key or the machine token gets 403 here; no token configured, no route (404).
Absent from the demo.
"""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.api.deps import _is_demo_subprocess
from app.core import security
from app.core.config import get_settings
from app.schemas.cloud import BackgroundStatus, DueJob
from app.services import background_work, erase_request


async def _status_token_only(request: Request) -> None:
    if _is_demo_subprocess():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found.")
    token = get_settings().CLOUD_STATUS_TOKEN
    if not token:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found.")
    if not security.constant_time_equals(request.headers.get("authorization", ""), f"Bearer {token}"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the status token reads this.")


router = APIRouter(dependencies=[Depends(_status_token_only)])


@router.get(
    "/background",
    response_model=BackgroundStatus,
    summary="Whether due background work is finished",
    description=(
        "For the hosting side's waker: whether the scheduler runs, which jobs run now, which fall "
        "due within the window, and whether the tenant asked for an erase. Read-only. Answers only "
        "`CLOUD_STATUS_TOKEN` as bearer, which opens no other route; 404 when none is configured."
    ),
    responses={403: {"description": "Not the status token"}, 404: {"description": "No CLOUD_STATUS_TOKEN configured"}},
    # The operator's route, as `/metrics` is: not in the app's published API, whose client is the
    # dashboard. Its contract is this module and the hosting side's waker.
    include_in_schema=False,
)
async def background_status() -> BackgroundStatus:
    from app.main import _active_scheduler

    work = background_work.snapshot(_active_scheduler, datetime.now(tz=UTC))
    return BackgroundStatus(
        done=work.done,
        scheduler_running=work.scheduler_running,
        running=work.running,
        due=[DueJob(job=job, at=at) for job, at in work.due],
        due_within_seconds=int(background_work.DUE_WITHIN.total_seconds()),
        next_run_at=work.next_run_at,
        erase_requested_at=erase_request.requested_at(),
    )
