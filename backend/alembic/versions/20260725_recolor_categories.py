"""recolor categories to the Papier palette

Revision ID: c4e1a90f27b6
Revises: a1d59e4c7b02
Create Date: 2026-07-25

Rewrites every category's stored ``color`` to its canonical Papier tone (ADR-0017).

The seeded colours were Tailwind defaults — indigo, rose, violet, cyan, sky,
emerald — and ~30 UI sites read ``category.color`` directly rather than resolving a
token, so those hues rendered straight into charts. The token work could not fix
that from the CSS side: the data itself was off-system.

ALL rows are rewritten, including any a user edited by hand. Consistency wins —
those choices were made inside a palette that no longer exists — and there is
deliberately no per-row exemption logic.

Running this on a FRESH install is what puts a new database on the new palette, so
the seed INSERTs in the earlier migrations are left untouched. Editing historical
migrations would make the history non-reproducible for anyone who has already run
them, and would silently disagree with an existing database.

Expand-only: a pure data UPDATE, no schema change. Idempotent — re-running is a
no-op. Preview it first with:

    cd /opt/balance/backend && uv run python -m scripts.recolor_categories

which prints a per-row (category, old, new, texture) table without writing.
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op
from app.services.category_palette import color_for

# revision identifiers, used by Alembic.
revision = "c4e1a90f27b6"
down_revision = "a1d59e4c7b02"
branch_labels = None
depends_on = None


def upgrade() -> None:
    conn = op.get_bind()
    rows = conn.execute(sa.text("SELECT id FROM categories")).fetchall()
    for (category_id,) in rows:
        conn.execute(
            sa.text("UPDATE categories SET color = :color WHERE id = :id"),
            {"color": color_for(category_id), "id": category_id},
        )


def downgrade() -> None:
    """Intentionally a no-op.

    Category colour is derived, not authored: it is a deterministic function of the
    category id (``app.services.category_palette``). There is no prior value worth
    restoring — the old values were Tailwind defaults from a palette that has been
    replaced — and re-running ``upgrade`` reproduces this state exactly. Recording
    the pre-migration colours purely to be able to put a rainbow back would add a
    table and a failure mode for no benefit.
    """
