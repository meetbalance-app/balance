"""CRUD endpoints for net-worth milestone annotations."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db
from app.models.net_worth_milestone import NetWorthMilestone
from app.schemas.milestone import MilestoneCreate, MilestoneRead

router = APIRouter(prefix="/milestones", tags=["milestones"])


@router.get("", response_model=list[MilestoneRead])
async def list_milestones(db: AsyncSession = Depends(get_db)) -> list[NetWorthMilestone]:
    """List all net-worth milestone annotations ordered by date."""
    result = await db.execute(
        select(NetWorthMilestone).order_by(NetWorthMilestone.date)
    )
    return list(result.scalars().all())


@router.post("", response_model=MilestoneRead, status_code=status.HTTP_201_CREATED)
async def create_milestone(
    body: MilestoneCreate,
    db: AsyncSession = Depends(get_db),
) -> NetWorthMilestone:
    """Create a net-worth milestone annotation and return the stored record."""
    milestone = NetWorthMilestone(date=body.date, label=body.label, icon=body.icon)
    db.add(milestone)
    await db.commit()
    await db.refresh(milestone)
    return milestone


@router.delete("/{milestone_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_milestone(
    milestone_id: int,
    db: AsyncSession = Depends(get_db),
) -> None:
    """Delete the net-worth milestone with the given id; returns 404 if absent."""
    result = await db.execute(
        select(NetWorthMilestone).where(NetWorthMilestone.id == milestone_id)
    )
    milestone = result.scalar_one_or_none()
    if milestone is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Milestone not found")
    await db.delete(milestone)
    await db.commit()
