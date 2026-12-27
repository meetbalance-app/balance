"""A10 foundation: report templates schema, validator support, and render-run storage.

Revision ID: 033_report_templates_foundation
Revises: 017_transaction_indices
Create Date: 2026-06-08
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "033_report_templates_foundation"
down_revision = "017_transaction_indices"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "report_templates",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("auth_users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("description", sa.String(length=1000), nullable=True),
        sa.Column("category", sa.String(length=120), nullable=True),
        sa.Column("config_json", sa.JSON(), nullable=False),
        sa.Column("is_system", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("is_favorite", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("json_valid(config_json)", name="ck_report_templates_config_json"),
    )
    op.create_index("ix_report_templates_user", "report_templates", ["user_id"])

    op.create_table(
        "report_template_versions",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column(
            "template_id",
            sa.String(),
            sa.ForeignKey("report_templates.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("version_no", sa.Integer(), nullable=False),
        sa.Column("config_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column(
            "created_by_user_id",
            sa.Integer(),
            sa.ForeignKey("auth_users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.CheckConstraint("json_valid(config_json)", name="ck_report_template_versions_config_json"),
        sa.UniqueConstraint("template_id", "version_no", name="uq_report_template_versions_template_version"),
    )

    op.create_table(
        "report_runs",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column(
            "template_id",
            sa.String(),
            sa.ForeignKey("report_templates.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("params_json", sa.JSON(), nullable=False),
        sa.Column("output_json", sa.JSON(), nullable=False),
        sa.Column("generated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("json_valid(params_json)", name="ck_report_runs_params_json"),
        sa.CheckConstraint("json_valid(output_json)", name="ck_report_runs_output_json"),
    )
    op.create_index("ix_report_runs_template", "report_runs", ["template_id"])


def downgrade() -> None:
    op.drop_index("ix_report_runs_template", table_name="report_runs")
    op.drop_table("report_runs")

    op.drop_table("report_template_versions")

    op.drop_index("ix_report_templates_user", table_name="report_templates")
    op.drop_table("report_templates")
