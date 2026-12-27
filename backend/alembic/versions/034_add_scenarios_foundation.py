"""A7 foundation: scenario planning tables and simulation cache.

Revision ID: 034_add_scenarios_foundation
Revises: 033_report_templates_foundation
Create Date: 2026-06-08
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "034_add_scenarios_foundation"
down_revision = "033_report_templates_foundation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "scenarios",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("auth_users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("description", sa.String(length=1000), nullable=True),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_scenarios_user", "scenarios", ["user_id"])

    op.create_table(
        "scenario_events",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column(
            "scenario_id",
            sa.String(),
            sa.ForeignKey("scenarios.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("event_date", sa.Date(), nullable=False),
        sa.Column("event_type", sa.String(length=32), nullable=False),
        sa.Column("amount", sa.Float(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False, server_default="EUR"),
        sa.Column(
            "category_id",
            sa.String(),
            sa.ForeignKey("categories.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "account_id",
            sa.String(),
            sa.ForeignKey("accounts.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("note", sa.String(length=1000), nullable=True),
        sa.Column("recurrence_rule", sa.String(length=120), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "event_type IN ('income','expense','transfer','investment')",
            name="ck_scenario_events_event_type",
        ),
        sa.CheckConstraint("amount > 0", name="ck_scenario_events_amount_gt_zero"),
    )
    op.create_index(
        "ix_scenario_events_scenario_date",
        "scenario_events",
        ["scenario_id", "event_date"],
    )

    op.create_table(
        "scenario_run_cache",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column(
            "scenario_id",
            sa.String(),
            sa.ForeignKey("scenarios.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("from_date", sa.Date(), nullable=False),
        sa.Column("to_date", sa.Date(), nullable=False),
        sa.Column("output_json", sa.JSON(), nullable=False),
        sa.Column("generated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("json_valid(output_json)", name="ck_scenario_run_cache_output_json"),
        sa.UniqueConstraint(
            "scenario_id",
            "from_date",
            "to_date",
            name="uq_scenario_run_cache_window",
        ),
    )
    op.create_index("ix_scenario_run_cache_scenario", "scenario_run_cache", ["scenario_id"])


def downgrade() -> None:
    op.drop_index("ix_scenario_run_cache_scenario", table_name="scenario_run_cache")
    op.drop_table("scenario_run_cache")

    op.drop_index("ix_scenario_events_scenario_date", table_name="scenario_events")
    op.drop_table("scenario_events")

    op.drop_index("ix_scenarios_user", table_name="scenarios")
    op.drop_table("scenarios")
