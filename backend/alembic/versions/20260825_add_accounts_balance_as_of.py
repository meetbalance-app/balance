"""add accounts.balance_as_of

Revision ID: f4c0a6d19e73
Revises: e2b6f04a91c7
Create Date: 2026-08-25

A hand-kept balance had no date of its own, so the transfer pass anchored on `created_at` — the
day the account was made. Those agree until the reader restates the balance, which is not an edge
case but the way a hand-kept account is kept. A transfer booked between the two, still unflagged
at the moment of the restatement, was then subtracted from a figure that already contained it:
once, silently, with no adjustment row and no alert (#626).

Additive and NOT backfilled. A backfill would have to invent the day each stored balance was
stated, and the only stamp available — `updated_at` — moves for a rename. NULL therefore means
"written before this column existed" and falls back to `created_at`, which is exactly the
behaviour those installs have today; the next time anyone states a balance, the truth is written.
The same reading `balance_source` (d1a7c3f28b40) and `account_kind_source` settled on.

A DATE rather than a timestamp, because it is compared against `booking_date`, which is a date.
That choice is also what keeps a later "state this balance as of an earlier day" free: the column
holds whatever date is written into it, while narrowing a timestamp to a date afterwards would be
a contraction under `scripts/check_migration_expand_only.py`.
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "f4c0a6d19e73"
down_revision = "e2b6f04a91c7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("accounts", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "balance_as_of",
                sa.Date(),
                nullable=True,
                comment="The day `balance` is true for. The transfer pass folds a transfer into a "
                "hand-kept balance only when it was booked on or after this day; before that the "
                "money was already inside the figure the reader typed. NULL means the row "
                "predates this column and falls back to `created_at`, preserving existing "
                "behaviour. Stamped with today wherever a person or a provider states the "
                "balance; never by the transfer pass itself (#626).",
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("accounts", schema=None) as batch_op:
        batch_op.drop_column("balance_as_of")
