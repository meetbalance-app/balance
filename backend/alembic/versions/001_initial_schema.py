"""Initial schema — Balance v0.1.0

Creates all tables, indexes, and seeds the default categories.

Revision ID: 001
Revises:
Create Date: 2026-05-31
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "001"
down_revision: str | None = None
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    # ── categories ────────────────────────────────────────────────────────────
    # Must be created before accounts/transactions due to FK references.
    op.create_table(
        "categories",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("color", sa.String(7), nullable=True),
        sa.Column(
            "monthly_budget",
            sa.Float(),
            nullable=False,
            server_default=sa.text("0.0"),
        ),
        sa.Column("icon", sa.String(50), nullable=True),
        sa.Column(
            "is_system",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name", name="uq_categories_name"),
    )
    op.create_index("ix_categories_name", "categories", ["name"])

    # ── accounts ──────────────────────────────────────────────────────────────
    op.create_table(
        "accounts",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("iban", sa.String(34), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column(
            "balance",
            sa.Float(),
            nullable=False,
            server_default=sa.text("0.0"),
        ),
        sa.Column(
            "currency",
            sa.String(3),
            nullable=False,
            server_default=sa.text("'EUR'"),
        ),
        sa.Column("last_synced", sa.DateTime(), nullable=True),
        sa.Column(
            "is_active",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("1"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("iban", name="uq_accounts_iban"),
    )
    op.create_index("ix_accounts_iban", "accounts", ["iban"])

    # ── transactions ──────────────────────────────────────────────────────────
    op.create_table(
        "transactions",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("account_id", sa.String(), nullable=True),
        sa.Column("booking_date", sa.Date(), nullable=False),
        sa.Column("value_date", sa.Date(), nullable=True),
        sa.Column("amount", sa.Float(), nullable=False),
        sa.Column(
            "currency",
            sa.String(3),
            nullable=False,
            server_default=sa.text("'EUR'"),
        ),
        sa.Column("counterparty_name", sa.String(255), nullable=True),
        sa.Column("counterparty_iban", sa.String(34), nullable=True),
        sa.Column("description", sa.String(500), nullable=True),
        sa.Column("category_id", sa.String(), nullable=True),
        sa.Column(
            "is_manual_override",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "is_internal_transfer",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column("matched_transfer_id", sa.String(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["account_id"], ["accounts.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["category_id"], ["categories.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["matched_transfer_id"], ["transactions.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    # Performance indexes — see Technical Specification §5.3
    op.create_index("ix_transactions_booking_date", "transactions", ["booking_date"])
    op.create_index("ix_transactions_account_id", "transactions", ["account_id"])
    op.create_index("ix_transactions_category_id", "transactions", ["category_id"])
    op.create_index(
        "ix_transactions_counterparty_iban", "transactions", ["counterparty_iban"]
    )
    op.create_index(
        "ix_transactions_is_internal_transfer",
        "transactions",
        ["is_internal_transfer"],
    )
    op.create_index(
        "ix_transactions_account_booking",
        "transactions",
        ["account_id", "booking_date"],
    )
    op.create_index(
        "ix_transactions_amount_date",
        "transactions",
        ["amount", "booking_date"],
    )

    # ── rules ─────────────────────────────────────────────────────────────────
    op.create_table(
        "rules",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("pattern", sa.String(500), nullable=False),
        sa.Column(
            "match_field",
            sa.String(50),
            nullable=False,
            server_default=sa.text("'description'"),
        ),
        sa.Column("category_id", sa.String(), nullable=True),
        sa.Column(
            "priority",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "is_active",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("1"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["category_id"], ["categories.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
    )

    # ── net_worth_snapshots ───────────────────────────────────────────────────
    op.create_table(
        "net_worth_snapshots",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("snapshot_date", sa.Date(), nullable=False),
        sa.Column("total_balance", sa.Float(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("snapshot_date", name="uq_net_worth_snapshot_date"),
    )
    op.create_index(
        "ix_net_worth_snapshots_date", "net_worth_snapshots", ["snapshot_date"]
    )

    # ── Seed: default categories ──────────────────────────────────────────────
    # System categories (is_system=1) cannot be deleted via the API.
    # User categories are safe to edit or remove.
    op.execute(
        sa.text("""
        INSERT INTO categories (id, name, color, monthly_budget, icon, is_system) VALUES
            ('cat_uncategorized', 'Ongecategoriseerd',  '#71717a',  0.0,   'help-circle',     1),
            ('cat_internal',      'Interne Overboeking','#71717a',  0.0,   'arrow-left-right',1),
            ('cat_salary',        'Salaris',            '#10b981',  0.0,   'briefcase',        0),
            ('cat_groceries',     'Boodschappen',       '#f59e0b',  400.0, 'shopping-cart',    0),
            ('cat_fixed_costs',   'Vaste Lasten',       '#3b82f6',  1500.0,'home',             0),
            ('cat_transport',     'Auto & Transport',   '#8b5cf6',  200.0, 'car',              0),
            ('cat_dining',        'Eten & Drinken',     '#f97316',  150.0, 'utensils',         0),
            ('cat_health',        'Zorg & Gezondheid',  '#14b8a6',  100.0, 'heart-pulse',      0),
            ('cat_entertainment', 'Ontspanning',        '#ec4899',  100.0, 'tv',               0),
            ('cat_savings',       'Sparen',             '#10b981',  0.0,   'piggy-bank',       0)
        """)
    )

    # ── Seed: starter categorization rules ───────────────────────────────────
    op.execute(
        sa.text("""
        INSERT INTO rules (pattern, match_field, category_id, priority, is_active) VALUES
            ('albert\\s*heijn|jumbo|lidl|aldi|plus\\b|dirk|ekoplaza|picnic', 'counterparty_name', 'cat_groceries',   100, 1),
            ('spotify|netflix|videoland|disney\\+|hbo\\s*max|amazon\\s*prime|apple.*tv', 'counterparty_name', 'cat_entertainment', 90, 1),
            ('ovpay|connexxion|arriva|qbuzz|gvb',                             'counterparty_name', 'cat_transport',    80, 1),
            ('thuisbezorgd|uber\s*eats|deliveroo',                           'counterparty_name', 'cat_dining',       80, 1),
            ('salaris|loon|salary|payroll',                                   'description',       'cat_salary',       70, 1),
            ('hypotheek|\\bhuur\\b|mortgage',                              'description',       'cat_fixed_costs',  70, 1)
        """)
    )


def downgrade() -> None:
    op.drop_table("net_worth_snapshots")
    op.drop_table("rules")
    op.drop_table("transactions")
    op.drop_table("accounts")
    op.drop_table("categories")
