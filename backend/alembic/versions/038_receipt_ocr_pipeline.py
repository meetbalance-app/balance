"""A8 receipt OCR pipeline and tenant-aware attachment metadata.

Revision ID: 038_receipt_ocr_pipeline
Revises: 037_feedback_quarantine_and_user_locks
Create Date: 2026-06-09
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "038_receipt_ocr_pipeline"
down_revision = "037_feedback_quarantine_and_user_locks"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("transaction_attachments") as batch:
        batch.add_column(
            sa.Column(
                "user_id",
                sa.Integer(),
                nullable=True,
            )
        )
        batch.create_foreign_key(
            "fk_transaction_attachments_user_id_auth_users",
            "auth_users",
            ["user_id"],
            ["id"],
            ondelete="CASCADE",
        )
        batch.alter_column("transaction_id", existing_type=sa.String(), nullable=True)
        batch.add_column(sa.Column("storage_path", sa.String(length=500), nullable=True))
        batch.add_column(sa.Column("file_size", sa.Integer(), nullable=False, server_default="0"))
        batch.add_column(sa.Column("ocr_status", sa.String(length=20), nullable=False, server_default="processing"))
        batch.add_column(sa.Column("extracted_amount", sa.Float(), nullable=True))
        batch.add_column(sa.Column("extracted_date", sa.Date(), nullable=True))

    bind = op.get_bind()
    first_user_id = bind.execute(sa.text("SELECT id FROM auth_users ORDER BY id LIMIT 1")).scalar()
    if first_user_id is not None:
        bind.execute(
            sa.text("UPDATE transaction_attachments SET user_id = :user_id WHERE user_id IS NULL"),
            {"user_id": int(first_user_id)},
        )

    bind.execute(
        sa.text(
            """
            UPDATE transaction_attachments
            SET storage_path =
                COALESCE(
                    storage_path,
                    'data/attachments/' || transaction_id || '/' || stored_name
                )
            """
        )
    )
    bind.execute(
        sa.text(
            "UPDATE transaction_attachments SET file_size = COALESCE(size_bytes, 0)"
        )
    )
    bind.execute(
        sa.text(
            """
            UPDATE transaction_attachments
            SET ocr_status = CASE
                WHEN transaction_id IS NULL THEN 'unmatched'
                ELSE 'matched'
            END
            """
        )
    )

    with op.batch_alter_table("transaction_attachments") as batch:
        batch.alter_column("storage_path", existing_type=sa.String(length=500), nullable=False)
        batch.drop_column("stored_name")
        batch.drop_column("size_bytes")

    op.create_index("ix_transaction_attachments_user_id", "transaction_attachments", ["user_id"])
    op.create_index("ix_transaction_attachments_ocr_status", "transaction_attachments", ["ocr_status"])


def downgrade() -> None:
    op.drop_index("ix_transaction_attachments_ocr_status", table_name="transaction_attachments")
    op.drop_index("ix_transaction_attachments_user_id", table_name="transaction_attachments")

    with op.batch_alter_table("transaction_attachments") as batch:
        batch.add_column(sa.Column("stored_name", sa.String(length=255), nullable=True))
        batch.add_column(sa.Column("size_bytes", sa.Integer(), nullable=False, server_default="0"))

    bind = op.get_bind()
    bind.execute(
        sa.text("UPDATE transaction_attachments SET size_bytes = COALESCE(file_size, 0)")
    )
    bind.execute(
        sa.text(
            """
            UPDATE transaction_attachments
            SET stored_name = COALESCE(storage_path, 'legacy_attachment')
            """
        )
    )
    bind.execute(sa.text("DELETE FROM transaction_attachments WHERE transaction_id IS NULL"))

    with op.batch_alter_table("transaction_attachments") as batch:
        batch.drop_constraint(
            "fk_transaction_attachments_user_id_auth_users",
            type_="foreignkey",
        )
        batch.drop_column("extracted_date")
        batch.drop_column("extracted_amount")
        batch.drop_column("ocr_status")
        batch.drop_column("file_size")
        batch.drop_column("storage_path")
        batch.alter_column("transaction_id", existing_type=sa.String(), nullable=False)
        batch.drop_column("user_id")
        batch.alter_column("stored_name", existing_type=sa.String(length=255), nullable=False)
