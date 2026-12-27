"""add accounts.balance_source

Revision ID: d1a7c3f28b40
Revises: c9e4a2b17d38
Create Date: 2026-08-19

An absent balance was written as 0.0 and became indistinguishable from a bank saying "you hold
nothing" (#412). This column carries the difference so the withholding path built for #410 can
refuse the figure at every fold instead of every reader summing it.

Additive and NOT backfilled, deliberately. A heuristic backfill (`NOT is_manual AND
abs(balance) <= MONEY_EPSILON`) would mark dormant, closed and genuinely-empty accounts as
unmeasured, and for an account whose consent has lapsed that withholding would be permanent --
a worse trade than the defect. NULL therefore means "written before this column existed" and is
COUNTED, so an upgrade never blanks an install's net worth; the next sync stamps the truth.
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "d1a7c3f28b40"
down_revision = "c9e4a2b17d38"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("accounts", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "balance_source",
                sa.String(length=16),
                nullable=True,
                comment="WHETHER `balance` was measured at all, and by whom: 'provider' (the bank "
                "stated it), 'transactions' (derived from this account's own running balance when "
                "/balances gave nothing), 'user' (a human typed it), or 'absent' (nobody stated it "
                "-- the column is NOT NULL, so the stored figure is a placeholder rather than a "
                "measurement, and every total built on it is withheld). NULL means the row "
                "predates this column and is counted: existing installs must not have their net "
                "worth blanked by an upgrade. Not settable through the API -- it records what "
                "happened, not what anyone chose. An UNKNOWN value is withheld rather than "
                "counted, so a later 'stale' or 'estimated' is refused the day it is first "
                "written (#412).",
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("accounts", schema=None) as batch_op:
        batch_op.drop_column("balance_source")
