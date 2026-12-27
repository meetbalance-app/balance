"""add_description_stage_to_categorization_policy

Revision ID: 03e5446f21be
Revises: 049_waitlist_signups
Create Date: 2026-06-15 14:34:38.235560

"""
from __future__ import annotations

from alembic import op

# revision identifiers, used by Alembic.
revision: str = '03e5446f21be'
down_revision: str | None = '049_waitlist_signups'
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    # Insert 'description' stage after 'dictionary' in the active categorization policy.
    # The JSON may be compact (no spaces) or pretty-printed; handle both variants.
    op.execute("""
        UPDATE categorization_policy_versions
        SET stage_order_json = REPLACE(
            stage_order_json,
            '"dictionary","ml"',
            '"dictionary","description","ml"'
        )
        WHERE is_active = 1
          AND stage_order_json NOT LIKE '%"description"%'
    """)
    # Also handle pretty-printed variant (with spaces after commas)
    op.execute("""
        UPDATE categorization_policy_versions
        SET stage_order_json = REPLACE(
            stage_order_json,
            '"dictionary", "ml"',
            '"dictionary", "description", "ml"'
        )
        WHERE is_active = 1
          AND stage_order_json NOT LIKE '%"description"%'
    """)


def downgrade() -> None:
    op.execute("""
        UPDATE categorization_policy_versions
        SET stage_order_json = REPLACE(
            REPLACE(
                stage_order_json,
                '"dictionary","description","ml"',
                '"dictionary","ml"'
            ),
            '"dictionary", "description", "ml"',
            '"dictionary", "ml"'
        )
        WHERE is_active = 1
    """)
