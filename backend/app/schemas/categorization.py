from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.money import Ratio


class DecisionTraceStep(BaseModel):
    """A single stage evaluation step in a categorization decision trace."""

    stage: str = Field(..., description="Name of the categorization stage that was evaluated.")
    matched: bool = Field(..., description="Whether this stage produced a matching category.")
    category_id: str | None = Field(
        default=None,
        description="Category identifier suggested by this stage, or null if no match.",
    )
    source: str | None = Field(
        default=None,
        description="Source or rule reference that produced the match, if any.",
    )
    confidence: float | None = Field(
        default=None,
        description="Confidence score assigned by this stage, or null if not applicable.",
    )
    detail: dict[str, Any] | None = Field(
        default=None,
        description="Optional stage-specific diagnostic detail.",
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "stage": "rule",
                "matched": True,
                "category_id": "cat_groceries",
                "source": "rule_42",
                "confidence": 0.92,
                "detail": {"pattern": "supermarket"},
            }
        }
    )


class DecisionExplainResponse(BaseModel):
    """Explanation of how a single transaction was categorized."""

    transaction_id: str = Field(..., description="Identifier of the explained transaction.")
    selected_stage: str = Field(..., description="Stage that produced the final category.")
    category_id: str | None = Field(
        default=None,
        description="Final category identifier assigned to the transaction, or null.",
    )
    confidence: float | None = Field(
        default=None,
        description="Confidence score of the final decision, or null if not applicable.",
    )
    policy_version_id: str = Field(..., description="Identifier of the policy version that decided.")
    policy_version_label: str | None = Field(
        default=None,
        description="Label of the deciding policy version, if available.",
    )
    decided_at: datetime = Field(..., description="Timestamp when the decision was made.")
    stage_trace: list[DecisionTraceStep] = Field(
        default_factory=list,
        description="Ordered trace of every stage evaluated for this decision.",
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "transaction_id": "txn_123",
                "selected_stage": "rule",
                "category_id": "cat_groceries",
                "confidence": 0.92,
                "policy_version_id": "policy_01",
                "policy_version_label": "Tuned thresholds 2026-06",
                "decided_at": "2026-06-01T08:10:00Z",
                "stage_trace": [
                    {
                        "stage": "rule",
                        "matched": True,
                        "category_id": "cat_groceries",
                        "source": "rule_42",
                        "confidence": 0.92,
                        "detail": {"pattern": "supermarket"},
                    }
                ],
            }
        }
    )


class StageCoverageRow(BaseModel):
    """Coverage statistics for a single categorization stage."""

    stage: str = Field(..., description="Name of the categorization stage.")
    decisions: int = Field(..., description="Number of decisions resolved by this stage.")
    coverage: float = Field(..., description="Fraction of total decisions handled by this stage.")

    model_config = ConfigDict(
        json_schema_extra={"example": {"stage": "rule", "decisions": 120, "coverage": 0.35}}
    )


class StageDriftRow(BaseModel):
    """Coverage drift for a stage between the current and previous window."""

    stage: str = Field(..., description="Name of the categorization stage.")
    current_coverage: float = Field(..., description="Coverage fraction in the current window.")
    previous_coverage: float = Field(..., description="Coverage fraction in the previous window.")
    delta: Ratio = Field(..., description="Difference between current and previous coverage.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "stage": "rule",
                "current_coverage": 0.35,
                "previous_coverage": 0.40,
                "delta": -0.05,
            }
        }
    )


class StageTimingRow(BaseModel):
    """Timing statistics and regression flag for a categorization stage."""

    stage: str = Field(..., description="Name of the categorization stage.")
    samples: int = Field(..., description="Number of timing samples collected for this stage.")
    avg_ms: float = Field(..., description="Average evaluation time in milliseconds.")
    p95_ms: float = Field(..., description="95th percentile evaluation time in milliseconds.")
    max_ms: float = Field(..., description="Maximum evaluation time in milliseconds.")
    previous_avg_ms: float = Field(
        ..., description="Average evaluation time in milliseconds in the previous window."
    )
    delta_avg_ms: float = Field(
        ..., description="Difference in average evaluation time versus the previous window."
    )
    relative_delta_pct: float = Field(
        ..., description="Relative change in average evaluation time as a percentage."
    )
    regression: bool = Field(..., description="Whether this stage's timing is flagged as a regression.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "stage": "ml",
                "samples": 500,
                "avg_ms": 12.4,
                "p95_ms": 28.1,
                "max_ms": 95.0,
                "previous_avg_ms": 10.0,
                "delta_avg_ms": 2.4,
                "relative_delta_pct": 24.0,
                "regression": True,
            }
        }
    )


class RegressionRow(BaseModel):
    """A detected timing regression for a categorization stage."""

    stage: str = Field(..., description="Name of the categorization stage.")
    severity: Literal["low", "medium", "high"] = Field(
        ..., description="Severity classification of the timing regression."
    )
    delta_avg_ms: float = Field(
        ..., description="Increase in average evaluation time in milliseconds."
    )
    current_avg_ms: float = Field(..., description="Current average evaluation time in milliseconds.")
    previous_avg_ms: float = Field(
        ..., description="Previous average evaluation time in milliseconds."
    )
    relative_increase_pct: float = Field(
        ..., description="Relative increase in average evaluation time as a percentage."
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "stage": "ml",
                "severity": "high",
                "delta_avg_ms": 2.4,
                "current_avg_ms": 12.4,
                "previous_avg_ms": 10.0,
                "relative_increase_pct": 24.0,
            }
        }
    )


class CategorizationOverview(BaseModel):
    """The one sentence and the one bar on Settings → Categorization (the designer, 21 Sep 2026)."""

    transactions: int = Field(..., description="Rows Balance was asked to sort: all rows except the ones filed by hand.")
    sorted_by_balance: int = Field(..., description="Of those, the rows Balance filed itself.")
    waiting: int = Field(..., description="Of those, the rows still waiting for the reader (uncategorised).")
    hand_filed: int = Field(..., description="Rows the reader filed by hand — the reader's own work.")
    engine_ran: bool = Field(..., description="Whether the engine has ever recorded a decision; false tells nothing-to-measure from zero.")
    rules: int = Field(..., description="The reader's own active rules; one exactly as Balance ships it is not counted.")
    learned: int = Field(..., description="Names and counterparties learned from the reader's corrections.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "transactions": 1238, "sorted_by_balance": 1164, "waiting": 74, "hand_filed": 470,
                "engine_ran": True, "rules": 12, "learned": 373,
            }
        }
    )


class CategorizationMetricsResponse(BaseModel):
    """Aggregated quality, drift and timing metrics for the categorization engine."""

    window_days: int = Field(..., description="Length of the analysis window in days.")
    total_decisions: int = Field(..., description="Total number of categorization decisions in the window.")
    precision_proxy: float = Field(..., description="Proxy precision metric for the categorization engine.")
    recall_proxy: float = Field(..., description="Proxy recall metric for the categorization engine.")
    active_policy_version: str | None = Field(
        default=None, description="Identifier of the currently active policy version, if any."
    )
    active_policy_label: str | None = Field(
        default=None, description="Label of the currently active policy version, if any."
    )
    last_retrain_at: datetime | None = Field(
        default=None, description="Timestamp of the most recent model retrain, or null."
    )
    overview: CategorizationOverview = Field(..., description="The counts behind the sentence and the bar.")
    stage_coverage: list[StageCoverageRow] = Field(
        default_factory=list, description="Coverage statistics per categorization stage."
    )
    stage_drift: list[StageDriftRow] = Field(
        default_factory=list, description="Coverage drift per categorization stage."
    )
    drift_score: float = Field(default=0.0, description="Overall drift score across stages.")
    stage_timing: list[StageTimingRow] = Field(
        default_factory=list, description="Timing statistics per categorization stage."
    )
    regressions: list[RegressionRow] = Field(
        default_factory=list, description="Detected timing regressions per stage."
    )
    regression_count: int = Field(default=0, description="Number of detected timing regressions.")
    regression_score: float = Field(default=0.0, description="Overall timing regression score.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "window_days": 30,
                "total_decisions": 1500,
                "precision_proxy": 0.91,
                "recall_proxy": 0.88,
                "active_policy_version": "policy_01",
                "active_policy_label": "Tuned thresholds 2026-06",
                "last_retrain_at": "2026-06-01T08:00:00Z",
                "overview": {
                    "transactions": 1238, "sorted_by_balance": 1164, "waiting": 74, "hand_filed": 470,
                    "engine_ran": True, "rules": 12, "learned": 373,
                },
                "stage_coverage": [{"stage": "rule", "decisions": 120, "coverage": 0.35}],
                "stage_drift": [
                    {
                        "stage": "rule",
                        "current_coverage": 0.35,
                        "previous_coverage": 0.40,
                        "delta": -0.05,
                    }
                ],
                "drift_score": 0.12,
                "stage_timing": [
                    {
                        "stage": "ml",
                        "samples": 500,
                        "avg_ms": 12.4,
                        "p95_ms": 28.1,
                        "max_ms": 95.0,
                        "previous_avg_ms": 10.0,
                        "delta_avg_ms": 2.4,
                        "relative_delta_pct": 24.0,
                        "regression": True,
                    }
                ],
                "regressions": [
                    {
                        "stage": "ml",
                        "severity": "high",
                        "delta_avg_ms": 2.4,
                        "current_avg_ms": 12.4,
                        "previous_avg_ms": 10.0,
                        "relative_increase_pct": 24.0,
                    }
                ],
                "regression_count": 1,
                "regression_score": 0.5,
            }
        }
    )
