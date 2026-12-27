"""accounts.settlement_payee — the payee a card's payment names when it names no IBAN

Revision ID: 0e0bc04baecf
Revises: 975cf049d1bf
Create Date: 2026-10-22

#2507, the follow-up of #2000. Safe to spend keeps a card's monthly payment out of the bills by the
card's settlement IBAN (#410), or, for a hand-kept card without one, by a recurring group filed as a
card payment (#2000). A payment that never forms such a group, or one that is not filed as a card
payment, still went off as a bill on top of the card's balance. The reader can now name the payee
the payment shows; NULL, which every account holds today, keeps the behaviour of #2000.

NO `batch_alter_table`, as in `c4e81d2b7a90`: on `accounts` it rebuilds the table and the money
twins' triggers on it then name a table that is gone. `op.add_column` is a plain ALTER TABLE in
SQLite, and `downgrade()` uses SQLite's own DROP COLUMN; neither rebuilds anything. One column, so
no transaction has to hold two ALTERs together.

EXPAND-ONLY. A nullable column every existing row holds as NULL; nothing that was read goes. The
code before it never names it, so a code-only rollback reads every card as it did before.
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0e0bc04baecf"
down_revision: str | None = "975cf049d1bf"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    op.add_column("accounts", sa.Column("settlement_payee", sa.String(length=140), nullable=True))


def downgrade() -> None:
    op.drop_column("accounts", "settlement_payee")  # balance:allow-contract: the downgrade of this revision's own column
