"""
018 — merchant_enrichment: merchants + merchant_aliases tables.

Introduces a database-backed merchant lookup to replace the hard-coded
dictionary.  The built-in patterns (1253 aliases) are seeded once from
``app.services.merchant_dictionary``; that import works as long as the file
exists — after the migration it can be removed if desired.

Tables added:
    merchants           — canonical brand records
    merchant_aliases    — normalized search terms (name and IBAN aliases)
"""
from __future__ import annotations

from typing import Any

import sqlalchemy as sa

from alembic import op

revision: str = "018"
down_revision: str = "017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ------------------------------------------------------------------ #
    # 1. Table structure                                                  #
    # ------------------------------------------------------------------ #
    op.create_table(
        "merchants",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("clean_name", sa.String(200), nullable=False),
        sa.Column(
            "category_id",
            sa.String(50),
            sa.ForeignKey("categories.id", ondelete="SET NULL"),
            nullable=False,
        ),
        sa.Column("source", sa.String(20), nullable=False, server_default="builtin"),
        sa.Column("logo_url", sa.String(500)),
        sa.Column("website", sa.String(200)),
        sa.Column("country_code", sa.String(2)),
        sa.Column("wikidata_id", sa.String(20)),
        sa.Column("osm_id", sa.String(20)),
        sa.Column(
            "created_at",
            sa.DateTime,
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime,
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
    )

    op.create_table(
        "merchant_aliases",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column(
            "merchant_id",
            sa.Integer,
            sa.ForeignKey("merchants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        # Denormalized for a fast lookup without a JOIN
        sa.Column("category_id", sa.String(50), nullable=False),
        sa.Column("search_string", sa.String(200), nullable=False),
        sa.Column("alias_type", sa.String(10), nullable=False, server_default="name"),
        sa.Column("source", sa.String(20), nullable=False, server_default="builtin"),
        sa.Column(
            "created_at",
            sa.DateTime,
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.UniqueConstraint(
            "search_string", "alias_type", name="uq_merchant_aliases_str_type"
        ),
    )

    op.create_index(
        "ix_merchant_aliases_search",
        "merchant_aliases",
        ["search_string", "alias_type"],
    )

    # ------------------------------------------------------------------ #
    # 2. Seed the built-in dictionary                                     #
    # ------------------------------------------------------------------ #
    _seed_builtin(op.get_bind())


def downgrade() -> None:
    op.drop_index("ix_merchant_aliases_search", table_name="merchant_aliases")
    op.drop_table("merchant_aliases")
    op.drop_table("merchants")


# --------------------------------------------------------------------------- #
# Seed-helpers                                                                 #
# --------------------------------------------------------------------------- #


def _title(s: str) -> str:
    """A capital letter per word, at most 200 characters."""
    return " ".join(w.capitalize() for w in s.split())[:200]


def _seed_builtin(conn: Any) -> None:
    """
    Import the built-in dictionary and write every pattern as a
    ``merchant_aliases`` row.  Idempotent through INSERT OR IGNORE.
    """
    try:
        from app.services.merchant_dictionary import (  # type: ignore[import]
            _DICTIONARY,
            _IBAN_DICTIONARY,
        )
    except ImportError:
        # merchant_dictionary.py has already been removed (future installs);
        # the tables stay empty until the seed script is run.
        return

    for category_id, patterns in _DICTIONARY.items():
        for search_string in patterns:
            clean_name = _title(search_string)
            result = conn.execute(
                sa.text(
                    "INSERT INTO merchants (clean_name, category_id, source, created_at, updated_at) "
                    "VALUES (:n, :c, 'builtin', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                ),
                {"n": clean_name, "c": category_id},
            )
            merchant_id = result.lastrowid
            conn.execute(
                sa.text(
                    "INSERT OR IGNORE INTO merchant_aliases "
                    "(merchant_id, category_id, search_string, alias_type, source, created_at) "
                    "VALUES (:m, :c, :s, 'name', 'builtin', CURRENT_TIMESTAMP)"
                ),
                {"m": merchant_id, "c": category_id, "s": search_string},
            )

    for iban, category_id in _IBAN_DICTIONARY.items():
        clean_name = f"IBAN {iban[:8]}…"
        result = conn.execute(
            sa.text(
                "INSERT INTO merchants (clean_name, category_id, source, created_at, updated_at) "
                "VALUES (:n, :c, 'builtin', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            ),
            {"n": clean_name, "c": category_id},
        )
        merchant_id = result.lastrowid
        conn.execute(
            sa.text(
                "INSERT OR IGNORE INTO merchant_aliases "
                "(merchant_id, category_id, search_string, alias_type, source, created_at) "
                "VALUES (:m, :c, :s, 'iban', 'builtin', CURRENT_TIMESTAMP)"
            ),
            {"m": merchant_id, "c": category_id, "s": iban},
        )
