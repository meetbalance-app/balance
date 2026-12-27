from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.timezone import now_utc
from app.models.base import Base


class CategorizationPolicyVersion(Base):
    """Versioned categorization policy controlling stage order and thresholds."""

    __tablename__ = "categorization_policy_versions"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    version_label: Mapped[str] = mapped_column(String(120), nullable=False)
    stage_order_json: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    thresholds_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        server_default=func.now(),
    )
    activated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    __table_args__ = (
        CheckConstraint(
            "json_valid(stage_order_json)",
            name="ck_categorization_policy_stage_order_json",
        ),
        CheckConstraint(
            "json_valid(thresholds_json)",
            name="ck_categorization_policy_thresholds_json",
        ),
        Index("ix_categorization_policy_is_active", "is_active"),
        Index("ix_categorization_policy_created_at", "created_at"),
    )


class CategorizationDecision(Base):
    """Per-transaction decision trace emitted by the categorization engine."""

    __tablename__ = "categorization_decisions"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    transaction_id: Mapped[str] = mapped_column(
        String,
        ForeignKey("transactions.id", ondelete="CASCADE"),
        nullable=False,
    )
    policy_version_id: Mapped[str] = mapped_column(
        String,
        ForeignKey("categorization_policy_versions.id", ondelete="RESTRICT"),
        nullable=False,
    )
    stage_name: Mapped[str] = mapped_column(String(64), nullable=False)
    chosen_category_id: Mapped[str | None] = mapped_column(
        String,
        ForeignKey("categories.id", ondelete="SET NULL"),
        nullable=True,
    )
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    explanation_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    # Stamped by the app's clock, the one the prune and the metrics windows measure it against
    # (`now_utc() - …`). SQLite's `func.now()` is the same instant in use, but not under the test
    # suite's `--travel-to`, where it stays on the real day: a re-sort a year ahead pruned every
    # decision it had just written as ninety days old (#1745). The server default stays for a row
    # written outside the ORM.
    decided_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        default=now_utc,
        server_default=func.now(),
    )

    __table_args__ = (
        CheckConstraint(
            "json_valid(explanation_json)",
            name="ck_categorization_decisions_explanation_json",
        ),
        Index("ix_categorization_decisions_transaction", "transaction_id"),
        Index("ix_categorization_decisions_policy", "policy_version_id"),
        Index("ix_categorization_decisions_stage_decided", "stage_name", "decided_at"),
    )


class CategorizationFeedback(Base):
    """User/bulk/admin corrections used as governance feedback signals."""

    __tablename__ = "categorization_feedback"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    transaction_id: Mapped[str] = mapped_column(
        String,
        ForeignKey("transactions.id", ondelete="CASCADE"),
        nullable=False,
    )
    previous_category_id: Mapped[str | None] = mapped_column(
        String,
        ForeignKey("categories.id", ondelete="SET NULL"),
        nullable=True,
    )
    corrected_category_id: Mapped[str] = mapped_column(
        String,
        ForeignKey("categories.id", ondelete="RESTRICT"),
        nullable=False,
    )
    feedback_source: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        server_default=func.now(),
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    __table_args__ = (
        CheckConstraint(
            "feedback_source IN ('user_override','bulk_action','admin_review')",
            name="ck_categorization_feedback_source",
        ),
        CheckConstraint(
            "status IN ('pending','approved','rejected')",
            name="ck_categorization_feedback_status",
        ),
        Index("ix_categorization_feedback_transaction", "transaction_id"),
        Index("ix_categorization_feedback_status", "status"),
        Index("ix_categorization_feedback_created_at", "created_at"),
    )


class ModelTrainingRun(Base):
    """Audit trail for ML model retraining runs and quality metrics."""

    __tablename__ = "model_training_runs"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    model_name: Mapped[str] = mapped_column(String(120), nullable=False)
    model_version: Mapped[str] = mapped_column(String(120), nullable=False)
    dataset_size: Mapped[int] = mapped_column(Integer, nullable=False)
    metrics_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        server_default=func.now(),
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    __table_args__ = (
        CheckConstraint(
            "status IN ('running','failed','completed')",
            name="ck_model_training_runs_status",
        ),
        CheckConstraint(
            "json_valid(metrics_json)",
            name="ck_model_training_runs_metrics_json",
        ),
        Index("ix_model_training_runs_created_at", "created_at"),
        Index("ix_model_training_runs_status", "status"),
    )
