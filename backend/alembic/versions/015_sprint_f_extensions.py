"""Sprint F resterend — multi-currency, annotaties, bijlagen, beleggingen, spaardeadline.

Revision ID: 015
Revises: 014
Create Date: 2026-06-03

Voegt toe:
- `transactions.notes` / `tags` / `splits` (F8 — annotaties + splitsen).
- `accounts.savings_target_date` (F14 — spaartempo-advies).
- tabel `exchange_rates` (F7 — multi-currency).
- tabel `transaction_attachments` (F8 — bonnetjes).
- tabel `investments` (gap 11 — beleggingen/vermogen).
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "015"
down_revision = "014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("transactions") as batch:
        batch.add_column(sa.Column("notes", sa.String(length=2000), nullable=True))
        batch.add_column(sa.Column("tags", sa.JSON(), nullable=True))
        batch.add_column(sa.Column("splits", sa.JSON(), nullable=True))

    with op.batch_alter_table("accounts") as batch:
        batch.add_column(sa.Column("savings_target_date", sa.Date(), nullable=True))

    op.create_table(
        "exchange_rates",
        sa.Column("currency", sa.String(length=3), primary_key=True),
        sa.Column("rate", sa.Float(), nullable=False),
        sa.Column("source", sa.String(length=50), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_index("ix_exchange_rates_currency", "exchange_rates", ["currency"])

    op.create_table(
        "transaction_attachments",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "transaction_id",
            sa.String(),
            sa.ForeignKey("transactions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("filename", sa.String(length=255), nullable=False),
        sa.Column("stored_name", sa.String(length=255), nullable=False),
        sa.Column(
            "content_type",
            sa.String(length=100),
            nullable=False,
            server_default="application/octet-stream",
        ),
        sa.Column("size_bytes", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_at",
            sa.DateTime(),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_index(
        "ix_transaction_attachments_transaction_id",
        "transaction_attachments",
        ["transaction_id"],
    )

    op.create_table(
        "investments",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False, server_default="other"),
        sa.Column("quantity", sa.Float(), nullable=True),
        sa.Column("current_value", sa.Float(), nullable=False, server_default="0"),
        sa.Column("cost_basis", sa.Float(), nullable=True),
        sa.Column("currency", sa.String(length=3), nullable=False, server_default="EUR"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("last_valued", sa.DateTime(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_index("ix_investments_is_active", "investments", ["is_active"])


def downgrade() -> None:
    op.drop_index("ix_investments_is_active", table_name="investments")
    op.drop_table("investments")

    op.drop_index(
        "ix_transaction_attachments_transaction_id",
        table_name="transaction_attachments",
    )
    op.drop_table("transaction_attachments")

    op.drop_index("ix_exchange_rates_currency", table_name="exchange_rates")
    op.drop_table("exchange_rates")

    with op.batch_alter_table("accounts") as batch:
        batch.drop_column("savings_target_date")

    with op.batch_alter_table("transactions") as batch:
        batch.drop_column("splits")
        batch.drop_column("tags")
        batch.drop_column("notes")
