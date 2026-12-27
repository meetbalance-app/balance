"""Store OCR amount candidate diagnostics on attachments.

Revision ID: 045_attachment_ocr_amount_candidates
Revises: 044_subscription_profile_start_date
Create Date: 2026-06-10
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "045_attachment_ocr_amount_candidates"
down_revision = "044_subscription_profile_start_date"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("transaction_attachments") as batch_op:
        batch_op.add_column(sa.Column("ocr_amount_candidates", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("transaction_attachments") as batch_op:
        batch_op.drop_column("ocr_amount_candidates")
