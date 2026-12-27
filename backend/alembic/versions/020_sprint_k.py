"""Sprint K — Crypto wallets + pensioen + investment snapshots.

Maakt:
- ``crypto_wallets``-tabel (K1)
- ``investment_snapshots``-tabel (K2)
- Voegt pensioen-velden toe aan ``investments`` (K2)

Revision ID: 020
Revises: 003d0ea1d8a3
Create Date: 2026-06-04
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "020"
down_revision: str | None = "003d0ea1d8a3"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    # ── crypto_wallets ────────────────────────────────────────────────────────
    op.create_table(
        "crypto_wallets",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("label", sa.String(255), nullable=False),
        sa.Column("blockchain", sa.String(10), nullable=False),
        sa.Column("address", sa.String(128), nullable=False),
        sa.Column("balance_native", sa.Float(), nullable=False, server_default="0"),
        sa.Column("balance_eur", sa.Float(), nullable=False, server_default="0"),
        sa.Column("last_synced_at", sa.DateTime(), nullable=True),
        sa.Column("last_error", sa.String(512), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("address"),
    )
    op.create_index("ix_crypto_wallets_is_active", "crypto_wallets", ["is_active"])

    # ── investment_snapshots ──────────────────────────────────────────────────
    op.create_table(
        "investment_snapshots",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("investment_id", sa.String(), nullable=False),
        sa.Column("snapshot_date", sa.Date(), nullable=False),
        sa.Column("value_eur", sa.Float(), nullable=False),
        sa.Column("source", sa.String(20), nullable=False, server_default="manual"),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["investment_id"], ["investments.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_investment_snapshots_investment_id", "investment_snapshots", ["investment_id"])
    op.create_index("ix_investment_snapshots_date", "investment_snapshots", ["snapshot_date"])

    # ── investments: pensioen-velden ──────────────────────────────────────────
    with op.batch_alter_table("investments") as batch_op:
        batch_op.add_column(sa.Column("pension_provider", sa.String(255), nullable=True))
        batch_op.add_column(sa.Column("pension_type", sa.String(30), nullable=True))
        batch_op.add_column(sa.Column("retirement_age", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("expected_monthly_payout", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("upo_year", sa.Integer(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("investments") as batch_op:
        batch_op.drop_column("upo_year")
        batch_op.drop_column("expected_monthly_payout")
        batch_op.drop_column("retirement_age")
        batch_op.drop_column("pension_type")
        batch_op.drop_column("pension_provider")

    op.drop_index("ix_investment_snapshots_date", "investment_snapshots")
    op.drop_index("ix_investment_snapshots_investment_id", "investment_snapshots")
    op.drop_table("investment_snapshots")

    op.drop_index("ix_crypto_wallets_is_active", "crypto_wallets")
    op.drop_table("crypto_wallets")
