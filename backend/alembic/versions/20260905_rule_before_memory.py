"""rule before memory in the active categorization policy

Revision ID: b7f4c1a90d33
Revises: e7a1c0d4b9f2
Create Date: 2026-09-05

A rule the reader wrote now answers before a habit the engine derived. The engine reads its stage
order from `categorization_policy_versions.stage_order_json`, which `ensure_active_policy` writes
once per install from `DEFAULT_STAGE_ORDER` and never reconciles — so changing that constant reaches
a fresh install and nobody else. This carries the same move to a database that already exists.

Why it matters: the memory is keyed on the counterparty and holds exactly one category per key, so
with it in front a payee who bills for several different things could never be told apart. Hand-file
one payment and every rule written afterwards was unreachable, because the first stage to answer
wins. Where no rule matches, the memory still answers exactly as before.

Idempotent: `promote_rule_above_memory` returns an order that is already right unchanged, and an
order holding only one of the two untouched. Reads and writes JSON rather than replacing substrings,
so it does not care whether the stored list is compact or pretty-printed.

The downgrade restores the shipped order this came from and touches nothing else — the upgrade
MOVES a stage, which loses the index it came from, so an arbitrary arrangement cannot be inverted
without inventing one.
"""
from __future__ import annotations

import json

import sqlalchemy as sa

from alembic import op
from app.services.categorization_governance import promote_rule_above_memory

revision: str = "b7f4c1a90d33"
down_revision: str | None = "e7a1c0d4b9f2"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def _rewrite(flip: bool) -> None:
    conn = op.get_bind()
    rows = conn.execute(
        sa.text(
            "SELECT id, stage_order_json FROM categorization_policy_versions WHERE is_active = 1"
        )
    ).fetchall()

    for row in rows:
        try:
            order = json.loads(row.stage_order_json)
        except (TypeError, ValueError):
            continue  # a row we cannot read is a row we must not rewrite
        if not isinstance(order, list):
            continue
        updated = promote_rule_above_memory(order) if flip else _restore_previous_order(order)
        if updated == order:
            continue
        conn.execute(
            sa.text(
                "UPDATE categorization_policy_versions SET stage_order_json = :order WHERE id = :id"
            ),
            {"order": json.dumps(updated), "id": row.id},
        )


# The one arrangement this migration is known to have produced, and the one it came from.
#
# THE UPGRADE MOVES A STAGE, WHICH LOSES THE INDEX IT CAME FROM, so an arbitrary order cannot be
# inverted. Putting `rule` back "just after `memory`" turns the shipped `memory, mcc, rule` into
# `memory, rule, mcc` — a third arrangement nobody ever chose, which is worse than not undoing at
# all. That was measured on exactly that list before this file was handed over; the round trip did
# not come back. So the downgrade restores the pair it knows and leaves every other order alone.
_SHIPPED_AFTER = [
    "internal_transfer", "rule", "memory", "mcc", "ob_hint",
    "dictionary", "description", "ml", "txn_code", "fallback",
]
_SHIPPED_BEFORE = [
    "internal_transfer", "memory", "mcc", "rule", "ob_hint",
    "dictionary", "description", "ml", "txn_code", "fallback",
]


def _restore_previous_order(order: list[str]) -> list[str]:
    """Undo this migration where that is exact, and change nothing otherwise."""
    if order == _SHIPPED_AFTER:
        return list(_SHIPPED_BEFORE)
    return list(order)


def upgrade() -> None:
    _rewrite(flip=True)


def downgrade() -> None:
    _rewrite(flip=False)
