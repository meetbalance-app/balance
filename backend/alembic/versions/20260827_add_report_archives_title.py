"""add report_archives.title

Revision ID: a9c17e40b2f5
Revises: f4c0a6d19e73
Create Date: 2026-08-27

An archived report had no name of its own — only the on-disk filename, which is a slug. The slug
replaces every run of non-[a-z0-9] with a dash, so a name written in any script but Latin leaves
nothing behind: the Greek, Japanese and Bulgarian household-cashflow presets all collapse to
exactly "balance-report", and the vault then title-cases that back into "Balance Report". In a
22-locale app the entire archive of a non-Latin reader reads as one repeated English phrase, and
two runs of one template over different periods are the same row twice.

The name is stored BESIDE the slug rather than the slug being fixed, because the two want
opposite things: the filename must stay safe on every filesystem and inside a Content-Disposition
header, while the label must stay verbatim. String(255) matches scenario_name, the neighbouring
free-text column.

Additive and NOT backfilled. NULL means "archived before this column existed" and cannot be
repaired: the verbatim name was never written anywhere, and the one artefact that survives has
already destroyed it. Those rows keep the label the vault derives today, which is exactly what
those installs show now; the next report anyone generates carries its real name.
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "a9c17e40b2f5"
down_revision = "f4c0a6d19e73"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("report_archives", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "title",
                sa.String(length=255),
                nullable=True,
                comment="The report's name exactly as the reader saw it when it was generated, in "
                "their own language and script. Distinct from `filename`, which is a slug built "
                "for the filesystem and loses every non-ASCII character. NULL means the row "
                "predates this column; the name it was generated under was never stored and "
                "cannot be recovered, so the reader falls back to deriving a label from the "
                "filename, as it did before.",
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("report_archives", schema=None) as batch_op:
        batch_op.drop_column("title")
