"""transaction_attachments.unlinked_at — an unlinked receipt's retention runs from the unlink

Revision ID: baf6fcf69c55
Revises: 77dbe0b419fe
Create Date: 2026-10-05

#1973, its first point. The weekly sweep deletes an attachment no transaction points at once it is
older than `ATTACHMENT_ORPHAN_RETENTION_DAYS`, and it read the age off `created_at`, the upload: a
receipt uploaded two years ago and unlinked from its booking today was gone at the next sweep, file
and all. Nothing stored when a receipt left its booking.

WHAT IT ADDS. `transaction_attachments.unlinked_at` (DATETIME, nullable, naive UTC like
`created_at`), written by the unlink route. The sweep counts from it, and from `created_at` for a
receipt that never had a booking (`retention.prune_orphan_attachments`).

THE BACKFILL GIVES EVERY RECEIPT ALREADY IN THE INBOX THIS MOMENT. No row says whether an orphan was
unlinked or never linked (both read `unmatched`), nor when, so an orphan left at NULL would keep the
old reading and could go at the first sweep after the update although it was unlinked yesterday.
Stamped now, none goes earlier than a year after this update: the cost is that a receipt that never
had a booking stays up to one retention longer, once. A receipt a transaction holds stays NULL.

THE FIRST WRITE IS A ROW, as in ed9f2d47b0b5: the driver opens a transaction only before its first
INSERT/UPDATE/DELETE, so the ALTER and the backfill arrive together or not at all.

NO `batch_alter_table`: it rebuilds the table and loses the money twins' triggers; `op.add_column`
is a plain ALTER TABLE in SQLite. `downgrade()` uses SQLite's own DROP COLUMN.

EXPAND-ONLY. One nullable column. The previous code never names it, so a code-only rollback reads
the age off the upload again, as it did.
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "baf6fcf69c55"
down_revision: str | None = "77dbe0b419fe"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    # Opens the transaction the ALTER and the backfill join (module docstring); it changes no row.
    op.execute("UPDATE alembic_version SET version_num = version_num")
    op.add_column("transaction_attachments", sa.Column("unlinked_at", sa.DateTime(), nullable=True))
    op.execute(
        "UPDATE transaction_attachments SET unlinked_at = CURRENT_TIMESTAMP WHERE transaction_id IS NULL"
    )


def downgrade() -> None:
    op.execute("UPDATE alembic_version SET version_num = version_num")
    op.drop_column("transaction_attachments", "unlinked_at")  # balance:allow-contract: the downgrade of this revision's own column
