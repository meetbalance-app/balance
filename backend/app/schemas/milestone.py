"""Pydantic schemas for net-worth milestone annotations."""
from __future__ import annotations

from datetime import date as date_type
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


class MilestoneCreate(BaseModel):
    """Request payload to create a net-worth milestone annotation."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "date": "2026-01-15",
                "label": "Reached 100k net worth",
                "icon": "trophy",
            }
        }
    )

    date: date_type = Field(..., description="Date on which the milestone occurred.")
    label: str = Field(..., description="Short human-readable label for the milestone.")
    icon: str | None = Field(default=None, description="Optional icon identifier shown with the milestone.")

    @field_validator("label")
    @classmethod
    def label_not_empty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("label must not be empty")
        return v.strip()


class MilestoneRead(BaseModel):
    """A stored net-worth milestone annotation returned by the API."""

    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "example": {
                "id": 1,
                "date": "2026-01-15",
                "label": "Reached 100k net worth",
                "icon": "trophy",
                "created_at": "2026-01-15T10:30:00Z",
            }
        },
    )

    id: int = Field(..., description="Unique identifier of the milestone.")
    date: date_type = Field(..., description="Date on which the milestone occurred.")
    label: str = Field(..., description="Short human-readable label for the milestone.")
    icon: str | None = Field(..., description="Optional icon identifier shown with the milestone.")
    created_at: datetime = Field(..., description="Timestamp when the milestone was created.")
