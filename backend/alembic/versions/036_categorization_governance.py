"""Add A9 categorization governance tables.

Revision ID: 036_categorization_governance
Revises: 035_report_archives
Create Date: 2026-06-09
"""
from __future__ import annotations

import json

import sqlalchemy as sa

from alembic import op

revision = "036_categorization_governance"
down_revision = "035_report_archives"
branch_labels = None
depends_on = None

_DEFAULT_STAGE_ORDER = [
    "internal_transfer",
    "memory",
    "mcc",
    "rule",
    "ob_hint",
    "dictionary",
    "ml",
    "txn_code",
    "fallback",
]
_DEFAULT_THRESHOLDS = {
    "ml_confidence_threshold": 0.65,
}


def upgrade() -> None:
    op.create_table(
        "categorization_policy_versions",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("version_label", sa.String(length=120), nullable=False),
        sa.Column("stage_order_json", sa.JSON(), nullable=False),
        sa.Column("thresholds_json", sa.JSON(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("activated_at", sa.DateTime(), nullable=True),
        sa.CheckConstraint(
            "json_valid(stage_order_json)",
            name="ck_categorization_policy_stage_order_json",
        ),
        sa.CheckConstraint(
            "json_valid(thresholds_json)",
            name="ck_categorization_policy_thresholds_json",
        ),
    )
    op.create_index(
        "ix_categorization_policy_is_active",
        "categorization_policy_versions",
        ["is_active"],
    )
    op.create_index(
        "ix_categorization_policy_created_at",
        "categorization_policy_versions",
        ["created_at"],
    )

    op.create_table(
        "categorization_decisions",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column(
            "transaction_id",
            sa.String(),
            sa.ForeignKey("transactions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "policy_version_id",
            sa.String(),
            sa.ForeignKey("categorization_policy_versions.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("stage_name", sa.String(length=64), nullable=False),
        sa.Column(
            "chosen_category_id",
            sa.String(),
            sa.ForeignKey("categories.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column("explanation_json", sa.JSON(), nullable=False),
        sa.Column("decided_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "json_valid(explanation_json)",
            name="ck_categorization_decisions_explanation_json",
        ),
    )
    op.create_index(
        "ix_categorization_decisions_transaction",
        "categorization_decisions",
        ["transaction_id"],
    )
    op.create_index(
        "ix_categorization_decisions_policy",
        "categorization_decisions",
        ["policy_version_id"],
    )
    op.create_index(
        "ix_categorization_decisions_stage_decided",
        "categorization_decisions",
        ["stage_name", "decided_at"],
    )

    op.create_table(
        "categorization_feedback",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column(
            "transaction_id",
            sa.String(),
            sa.ForeignKey("transactions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "previous_category_id",
            sa.String(),
            sa.ForeignKey("categories.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "corrected_category_id",
            sa.String(),
            sa.ForeignKey("categories.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("feedback_source", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "feedback_source IN ('user_override','bulk_action','admin_review')",
            name="ck_categorization_feedback_source",
        ),
    )
    op.create_index(
        "ix_categorization_feedback_transaction",
        "categorization_feedback",
        ["transaction_id"],
    )
    op.create_index(
        "ix_categorization_feedback_created_at",
        "categorization_feedback",
        ["created_at"],
    )

    op.create_table(
        "model_training_runs",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("model_name", sa.String(length=120), nullable=False),
        sa.Column("model_version", sa.String(length=120), nullable=False),
        sa.Column("dataset_size", sa.Integer(), nullable=False),
        sa.Column("metrics_json", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
        sa.CheckConstraint(
            "status IN ('running','failed','completed')",
            name="ck_model_training_runs_status",
        ),
        sa.CheckConstraint(
            "json_valid(metrics_json)",
            name="ck_model_training_runs_metrics_json",
        ),
    )
    op.create_index(
        "ix_model_training_runs_created_at",
        "model_training_runs",
        ["created_at"],
    )
    op.create_index(
        "ix_model_training_runs_status",
        "model_training_runs",
        ["status"],
    )

    op.execute(
        """
        INSERT INTO categorization_policy_versions (
            id,
            version_label,
            stage_order_json,
            thresholds_json,
            is_active,
            created_at,
            activated_at
        ) VALUES (
            'catpol_v1_default',
            'v1-default',
            '{stage_order_json}',
            '{thresholds_json}',
            1,
            CURRENT_TIMESTAMP,
            CURRENT_TIMESTAMP
        )
        """.format(  # noqa: S608 — static SQL; only hardcoded default JSON is interpolated (SQL-escaped)
            stage_order_json=json.dumps(_DEFAULT_STAGE_ORDER).replace("'", "''"),
            thresholds_json=json.dumps(_DEFAULT_THRESHOLDS).replace("'", "''"),
        )
    )


def downgrade() -> None:
    op.drop_index("ix_model_training_runs_status", table_name="model_training_runs")
    op.drop_index("ix_model_training_runs_created_at", table_name="model_training_runs")
    op.drop_table("model_training_runs")

    op.drop_index("ix_categorization_feedback_created_at", table_name="categorization_feedback")
    op.drop_index("ix_categorization_feedback_transaction", table_name="categorization_feedback")
    op.drop_table("categorization_feedback")

    op.drop_index("ix_categorization_decisions_stage_decided", table_name="categorization_decisions")
    op.drop_index("ix_categorization_decisions_policy", table_name="categorization_decisions")
    op.drop_index("ix_categorization_decisions_transaction", table_name="categorization_decisions")
    op.drop_table("categorization_decisions")

    op.drop_index("ix_categorization_policy_created_at", table_name="categorization_policy_versions")
    op.drop_index("ix_categorization_policy_is_active", table_name="categorization_policy_versions")
    op.drop_table("categorization_policy_versions")
