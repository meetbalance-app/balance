"""transactions and merchant_aliases: the normalised counterparty IBAN and the alias's merchant are indexed

Revision ID: 5d2f8a1c7e30
Revises: c8d2e5f1a947
Create Date: 2026-09-25

THE NORMALISED IBAN (#1530). The shared-IBAN count and the counterparty's rows that follow a
correction compare `upper(replace(counterparty_iban, ' ', ''))`, because the memory keys an IBAN
that way and a feed may space it. `ix_transactions_counterparty_iban` indexes the raw column, which
a function over the column cannot use, so each of those questions read all of `transactions`:
measured on a copy of the owner's ledger, 60 ms a question, 395 of them for one answer covering 130
rows and 376 for a full re-sort. This index is built on the expression
`app.models.transaction.normalized_counterparty_iban` spells, and the queries compare that same
function with its literals inline, because SQLite matches an expression index by its text: with the
index and bound arguments the same question still took 60 ms, with literal ones 0.08 ms.

`merchant_aliases.merchant_id` (#1378). Deleting a merchant cascades to its aliases, and a retired
seed source deletes its merchants by the hundred thousand; with the child key unindexed, SQLite
scans the alias table once for every merchant deleted, and the orphan check before the delete looks
aliases up by the same column.

The owner's decisions: both indexes in one migration (24 September 2026), and the IBAN index with
literal SQL (25 September 2026).

A LATER REBUILD OF `transactions` WOULD LOSE THE FIRST. SQLAlchemy does not reflect an expression
index, so batch mode's copy-and-move makes the new table without it;
`test_schema_matches_migrations.py` names it when that happens.

EXPAND-ONLY. Two indexes; no column and no row touched. A code-only rollback ignores them.
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "5d2f8a1c7e30"
down_revision: str | None = "c8d2e5f1a947"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

IBAN_INDEX = "ix_transactions_counterparty_iban_normalized"
ALIAS_INDEX = "ix_merchant_aliases_merchant_id"


def upgrade() -> None:
    op.create_index(IBAN_INDEX, "transactions", [sa.text("upper(replace(counterparty_iban, ' ', ''))")])
    op.create_index(ALIAS_INDEX, "merchant_aliases", ["merchant_id"])


def downgrade() -> None:
    op.drop_index(ALIAS_INDEX, table_name="merchant_aliases")
    op.drop_index(IBAN_INDEX, table_name="transactions")
