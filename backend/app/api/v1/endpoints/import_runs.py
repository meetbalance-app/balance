"""The statement imports that ran, newest first (#1041).

Read-only, and in its own file for that reason: `endpoints/transactions.py` holds the writers the
guard watches, and a list of runs writes nothing. Undoing a run — hiding its untouched rows the
way a merged duplicate is hidden — is `POST /transactions/import/runs/{id}/undo` in that file.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_overlay_db as get_db
from app.models.import_run import ImportRun
from app.schemas.transaction import ImportRunRead
from app.services.import_runs import hidden_counts

router = APIRouter()


@router.get(
    "/import/runs",
    response_model=list[ImportRunRead],
    summary="Statement imports that ran",
    description=(
        "Every import stamped since the stamp exists (#1041), newest first: when, which file, "
        "which account, how many rows, how many of those are hidden today, and how many of the "
        "hidden sit behind another row as its duplicate (#1546). Rows imported "
        "before the stamp carry no run and are not listed. Undoing one is "
        "`POST /transactions/import/runs/{id}/undo`."
    ),
)
async def list_import_runs(
    limit: int = Query(default=50, ge=1, le=200, description="How many runs, newest first."),
    db: AsyncSession = Depends(get_db),
) -> list[ImportRunRead]:
    runs = (
        await db.execute(select(ImportRun).order_by(ImportRun.created_at.desc(), ImportRun.id).limit(limit))
    ).scalars().all()
    # Both counts for every run in one statement, not two per run (#1597).
    counts = await hidden_counts(db, [run.id for run in runs])
    return [
        ImportRunRead(
            id=run.id,
            created_at=run.created_at,
            filename=run.filename,
            account_id=run.account_id,
            source_format=run.source_format,
            imported=run.imported,
            hidden=counts.get(run.id, (0, 0))[0],
            marked_duplicate=counts.get(run.id, (0, 0))[1],
            undone_at=run.undone_at,
        )
        for run in runs
    ]
