from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db
from app.core.best_effort_commit import commit_best_effort
from app.schemas.categorization import CategorizationMetricsResponse
from app.services.categorization_governance import (
    summarize_metrics,
)

router = APIRouter()


@router.get(
    "/metrics",
    response_model=CategorizationMetricsResponse,
    summary="Categorization quality metrics",
)
async def get_categorization_metrics(
    days: int = Query(default=30, ge=1, le=365),
    db: AsyncSession = Depends(get_db),
) -> CategorizationMetricsResponse:
    """Return categorization quality metrics over the last ``days`` days."""
    payload = await summarize_metrics(db, window_days=days)
    # A WRITE ON A GET: `summarize_metrics` creates the default policy row on a first call. The
    # answer is built from the payload, never from that row, so a commit that meets a held lock
    # rolls back without touching the response (the class `test_write_on_get_survives_a_lock`
    # pins; this read took the policy GET's place there on 21 September 2026).
    await commit_best_effort(db, what="categorization metrics")
    return CategorizationMetricsResponse(**payload)
