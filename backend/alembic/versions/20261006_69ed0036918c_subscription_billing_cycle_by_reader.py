"""a billing cycle the reader set stays the reader's, an empty one included (#2151, item 2)

Revision ID: 69ed0036918c
Revises: c4e81d2b7a90
Create Date: 2026-10-06

WHY A COLUMN. An empty `subscription_profiles.billing_cycle` meant two things: not known yet (a
subscription seen once, which the sync fills once a second booking shows its cadence, #2107) and
the drawer's "Auto from detection", which the reader saves as empty. `sync_subscription_profiles`
fills an empty cycle, so the next sync wrote the detector's cycle over the reader's choice. Nothing
in the row told the two apart.

WHAT IT HOLDS. True once a save of the reader's set or changed the cycle; the sync then leaves it,
empty or not. False for every existing row: before this there was no record, so none is claimed,
and the sync keeps filling an empty cycle there as it did.

NO TABLE REBUILD. A plain `ALTER TABLE … ADD COLUMN` with a literal default.

EXPAND-ONLY. One column with a server default, so code that never writes it keeps working.
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "69ed0036918c"
down_revision: str | None = "c4e81d2b7a90"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    op.add_column(
        "subscription_profiles",
        sa.Column("billing_cycle_by_reader", sa.Boolean(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_column("subscription_profiles", "billing_cycle_by_reader")  # balance:allow-contract: the downgrade of this revision's own column
