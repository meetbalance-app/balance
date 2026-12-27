"""Add persistent budget envelope ledger tables (A2).

Revision ID: 040_budget_envelopes
Revises: 039_city_coordinates_cache
Create Date: 2026-06-09
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "040_budget_envelopes"
down_revision = "039_city_coordinates_cache"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "budget_envelopes",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("month_key", sa.String(length=7), nullable=False),
        sa.Column("category_id", sa.String(), nullable=False),
        sa.Column("opening_balance", sa.Float(), nullable=False, server_default="0"),
        sa.Column("budgeted_amount", sa.Float(), nullable=False, server_default="0"),
        sa.Column("spent_amount", sa.Float(), nullable=False, server_default="0"),
        sa.Column("rollover_in", sa.Float(), nullable=False, server_default="0"),
        sa.Column("rollover_out", sa.Float(), nullable=False, server_default="0"),
        sa.Column("closing_balance", sa.Float(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="open"),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("status IN ('open', 'closed')", name="ck_budget_envelopes_status"),
        sa.ForeignKeyConstraint(["category_id"], ["categories.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("month_key", "category_id", name="uq_budget_envelopes_month_category"),
    )
    op.create_index("ix_budget_envelopes_month_key", "budget_envelopes", ["month_key"])
    op.create_index("ix_budget_envelopes_category_id", "budget_envelopes", ["category_id"])

    op.create_table(
        "budget_envelope_postings",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("envelope_id", sa.String(), nullable=False),
        sa.Column("posting_type", sa.String(length=24), nullable=False),
        sa.Column("amount", sa.Float(), nullable=False),
        sa.Column("source_type", sa.String(length=24), nullable=False),
        sa.Column("source_id", sa.String(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("posted_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(
            "posting_type IN ('allocate','spend','adjust','rollover_in','rollover_out','close')",
            name="ck_budget_envelope_postings_type",
        ),
        sa.CheckConstraint(
            "source_type IN ('manual','transaction','month_close','system')",
            name="ck_budget_envelope_postings_source",
        ),
        sa.ForeignKeyConstraint(["envelope_id"], ["budget_envelopes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_budget_envelope_postings_envelope_id",
        "budget_envelope_postings",
        ["envelope_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_budget_envelope_postings_envelope_id", table_name="budget_envelope_postings")
    op.drop_table("budget_envelope_postings")

    op.drop_index("ix_budget_envelopes_category_id", table_name="budget_envelopes")
    op.drop_index("ix_budget_envelopes_month_key", table_name="budget_envelopes")
    op.drop_table("budget_envelopes")
