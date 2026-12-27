"""transactions (account_id, counterparty_iban, description) — the index the double-import scan asks for

Revision ID: c847a1b2d3e4
Revises: ffffc42d8a84
Create Date: 2026-09-19

The scan that counts a statement imported twice (#847) joins the ledger against itself on the
three equalities of the IBAN path — `account_id`, `counterparty_iban`, `description` — with the
amount tolerance and the day window as filters. Measured on 5 September 2026: without a composite
index SQLite builds an automatic one on `account_id` alone at 200k rows, and the split predicate
takes about 4 s; the two single-column indexes that exist (`ix_transactions_account_id`,
`ix_transactions_counterparty_iban`) serve one equality each. Owner's decision of 19 September
2026 (inventory, point 10): form A, with this index.

EXPAND-ONLY. An index, no column and no row touched. A code-only rollback ignores it.
"""

from __future__ import annotations

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c847a1b2d3e4"
down_revision: str | None = "ffffc42d8a84"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

INDEX = "ix_transactions_account_iban_description"


def upgrade() -> None:
    op.create_index(INDEX, "transactions", ["account_id", "counterparty_iban", "description"])


def downgrade() -> None:
    op.drop_index(INDEX, table_name="transactions")
