"""a holding of kind crypto becomes a holding of kind other

Revision ID: 8bda7471009d
Revises: d4e6f8a0b2c4
Create Date: 2026-09-18

`investments.kind = 'crypto'` leaves the product (#1221). Coins have one home, a wallet under
Settings → Crypto wallets, read from an address on the chain. A holding of kind crypto was a second
way to enter the same coins — a value typed by hand, linked to nothing — so a reader who had both
saw them counted twice in net worth, and nothing on either screen said which one was meant. The
write schemas refuse the kind from now on, and the kind picker no longer offers it.

THE ROW STAYS AND KEEPS COUNTING. Only the kind moves, to `other`: name, value, quantity, ISIN and
snapshots are untouched, and no net-worth path branches on an investment's kind, so the total does
not move.

THE DOWNGRADE DOES NOTHING, deliberately. Which rows were crypto is not recoverable afterwards, and
turning every `other` back into `crypto` would be wrong for each holding that was always `other`.
Old code reads `other` as it always has.

DATA-ONLY. No column, index or constraint changes.
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "8bda7471009d"
down_revision: str | None = "d4e6f8a0b2c4"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    op.execute(sa.text("UPDATE investments SET kind = 'other' WHERE kind = 'crypto'"))


def downgrade() -> None:
    # Irreversible by design: see the module docstring.
    pass
