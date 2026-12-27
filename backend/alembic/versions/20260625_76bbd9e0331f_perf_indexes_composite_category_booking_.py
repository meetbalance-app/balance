"""perf indexes: composite category_booking + drop dead/dup indexes + analyze

Revision ID: 76bbd9e0331f
Revises: f360e5fa75c5
Create Date: 2026-06-25 21:17:25.349495

"""
from __future__ import annotations

from alembic import op

# revision identifiers, used by Alembic.
revision: str = '76bbd9e0331f'
down_revision: str | None = 'f360e5fa75c5'
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

# SQLite creates/drops indexes natively (no table recreation), so plain op.create_index /
# op.drop_index is correct + cheap here — batch_alter_table is only needed for column ALTERs.


def upgrade() -> None:
    # The composite (category_id, booking_date) turns the per-category month spend roll-up from an
    # index-merge fallback into a tight range scan (measured ~196x on a 30-category month). It also
    # makes the single-column category index redundant (left-prefix), so drop that.
    op.create_index(
        "ix_transactions_category_booking", "transactions", ["category_id", "booking_date"]
    )
    op.drop_index("ix_transactions_category_id", table_name="transactions")
    # Low-selectivity boolean indexes: one value dominates (is_internal_transfer ≈ 85% of rows), so
    # they never drive a query as the primary path — they only add write-amplification on every
    # sync upsert and mislead a stats-less planner. Drop all three.
    op.drop_index("ix_transactions_is_internal_transfer", table_name="transactions")
    op.drop_index("ix_transactions_is_subscription", table_name="transactions")
    op.drop_index("ix_transactions_is_fixed_cost", table_name="transactions")
    # Indexes duplicated by a UNIQUE constraint already covering the same column(s).
    op.drop_index("ix_net_worth_snapshots_date", table_name="net_worth_snapshots")
    op.drop_index("ix_accounts_iban", table_name="accounts")
    op.drop_index("ix_budget_envelopes_month_key", table_name="budget_envelopes")
    # Build query-planner statistics so the right index is chosen immediately (and going forward via
    # the weekly VACUUM+ANALYZE job). On a fresh/empty DB this is a harmless no-op.
    op.execute("ANALYZE")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS sqlite_stat1")
    op.create_index("ix_budget_envelopes_month_key", "budget_envelopes", ["month_key"])
    op.create_index("ix_accounts_iban", "accounts", ["iban"])
    op.create_index("ix_net_worth_snapshots_date", "net_worth_snapshots", ["snapshot_date"])
    op.create_index("ix_transactions_is_fixed_cost", "transactions", ["is_fixed_cost"])
    op.create_index("ix_transactions_is_subscription", "transactions", ["is_subscription"])
    op.create_index(
        "ix_transactions_is_internal_transfer", "transactions", ["is_internal_transfer"]
    )
    op.create_index("ix_transactions_category_id", "transactions", ["category_id"])
    op.drop_index("ix_transactions_category_booking", table_name="transactions")
