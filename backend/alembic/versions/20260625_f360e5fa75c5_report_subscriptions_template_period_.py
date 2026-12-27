"""report_subscriptions template + period_strategy

Revision ID: f360e5fa75c5
Revises: 07e9ac1f0624
Create Date: 2026-06-25 10:21:18.249604

"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'f360e5fa75c5'
down_revision: str | None = '07e9ac1f0624'
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    with op.batch_alter_table("report_subscriptions") as batch_op:
        batch_op.add_column(sa.Column("template_id", sa.String(), nullable=True))
        batch_op.add_column(
            sa.Column(
                "period_strategy",
                sa.String(length=32),
                nullable=False,
                server_default="previous_month",
            )
        )
        # Widen the format guard to allow Excel for template-based subscriptions.
        batch_op.drop_constraint("ck_report_subscriptions_format", type_="check")
        batch_op.create_check_constraint(
            "ck_report_subscriptions_format",
            "report_format IN ('pdf', 'xlsx')",
        )
        batch_op.create_check_constraint(
            "ck_report_subscriptions_period_strategy",
            "period_strategy IN ('previous_month', 'month_to_date', 'year_to_date')",
        )
        batch_op.create_foreign_key(
            "fk_report_subscriptions_template",
            "report_templates",
            ["template_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch_op.create_index(
            "ix_report_subscriptions_template", ["template_id"]
        )


def downgrade() -> None:
    with op.batch_alter_table("report_subscriptions") as batch_op:
        batch_op.drop_index("ix_report_subscriptions_template")
        batch_op.drop_constraint("fk_report_subscriptions_template", type_="foreignkey")
        batch_op.drop_constraint("ck_report_subscriptions_period_strategy", type_="check")
        batch_op.drop_constraint("ck_report_subscriptions_format", type_="check")
        batch_op.create_check_constraint(
            "ck_report_subscriptions_format",
            "report_format IN ('pdf')",
        )
        batch_op.drop_column("period_strategy")
        batch_op.drop_column("template_id")
