"""six categories become standard, Particulier is merged away, Kinderopvang moves under Kinderen

The owner's decision of 22 September 2026 (#1301), after measuring his production tree (36
categories) against the shipped one (32). Four categories he had made himself were never standard —
Verbouwing, Bouwdepot, Buitengewoon and Particulier — while the palette, the family table and the
migration fall-backs already knew their ids. Three of them become standard under English ids like
the rest of the tree, one is merged away, and three more leaves the engine and the places fixture
point at are added:

* ``cat_renovation``           Verbouwing, under Wonen
* ``cat_construction_deposit`` Bouwdepot, under Wonen, EXCLUDED from cashflow — a construction
                               deposit is the mortgage paying itself out, not a month's income
* ``cat_income_oneoff``        Eenmalige inkomsten (was Buitengewoon), under Inkomsten, EXCLUDED —
                               an inheritance or a house sale does not belong in an average
* ``cat_children``             Kinderen, a top-level group, with ``cat_childcare`` moving INTO it
* ``cat_gifts``                Cadeaus, under Shoppen
* ``cat_charity``              Giften & Goede doelen, under Vaste Lasten

and ``cat_particulier`` is merged into ``cat_other_fixed_costs`` and dropped: all six of the
owner's sample decisions filed a standing payment to a private person there.

RENAME BY COPY, NOT BY REWRITING A PRIMARY KEY. Where a Dutch id exists (his ledger), the row's
flags, budget and children move to the new id, every one of the eleven columns that carries a
category id is repointed, and only then does the old row go. SQLite would allow the key itself to
be rewritten, but the foreign keys have to move either way, and copying keeps each step visible and
separately reversible.

Expand-only in effect: no transaction, rule, envelope, memory row, merchant or scenario event
loses its category — each is carried to the new id.

Revision ID: f2b8c1d9e4a7
Revises: 8a2f4c6e9b1d
Create Date: 2026-09-22 14:30:00
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f2b8c1d9e4a7"
down_revision: str | None = "8a2f4c6e9b1d"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

#: (id, name, parent, icon, colour, excluded from cashflow)
NEW: tuple[tuple[str, str, str | None, str, str, int], ...] = (
    ("cat_renovation", "Verbouwing", "cat_wonen", "hammer", "#b45309", 0),
    ("cat_construction_deposit", "Bouwdepot", "cat_wonen", "landmark", "#0f766e", 1),
    ("cat_income_oneoff", "Eenmalige inkomsten", "cat_income", "gift", "#15803d", 1),
    ("cat_children", "Kinderen", None, "baby", "#7c3aed", 0),
    ("cat_gifts", "Cadeaus", "cat_shopping", "gift", "#be185d", 0),
    ("cat_charity", "Giften & Goede doelen", "cat_fixed_costs", "heart-handshake", "#0369a1", 0),
)
#: the owner's own Dutch ids -> the standard English ones, for the install that has them
RENAMES: tuple[tuple[str, str, str], ...] = (
    ("cat_verbouwing", "cat_renovation", "Verbouwing"),
    ("cat_bouwdepot", "cat_construction_deposit", "Bouwdepot"),
    ("cat_buitengewoon", "cat_income_oneoff", "Buitengewoon"),
)
#: every column in the schema that holds a category id
REFERENCES: tuple[tuple[str, str], ...] = (
    ("transactions", "category_id"),
    ("transactions", "default_category_id"),
    ("budget_envelopes", "category_id"),
    ("category_memory", "category_id"),
    ("merchant_aliases", "category_id"),
    ("merchants", "category_id"),
    ("rules", "category_id"),
    ("scenario_events", "category_id"),
    ("categorization_decisions", "chosen_category_id"),
    ("categorization_feedback", "previous_category_id"),
    ("categorization_feedback", "corrected_category_id"),
)


def _repoint(old: str, new: str) -> None:
    for table, column in REFERENCES:
        op.execute(sa.text(f"UPDATE {table} SET {column} = :new WHERE {column} = :old")  # noqa: S608 — the constant list above
                   .bindparams(new=new, old=old))


def _carry_over(old: str, new: str) -> None:
    """Move the row at ``old`` to ``new``, with everything that points at it.

    FOUR STEPS, AND THE ORDER IS THE POINT. `categories.name` is UNIQUE, so the new row cannot be
    inserted under its final name while the old row still holds it — measured on a copy of the
    owner's ledger, a plain `INSERT OR IGNORE` did nothing at all for Verbouwing and Bouwdepot and
    the rows were then deleted. And `PRAGMA foreign_keys` is ON in this app, so the primary key
    cannot be rewritten under its children either. So: copy the row under a name nothing else has,
    repoint every reference, delete the old row, and only then give the copy its real name.

    The target's due day and snooze travel with the row too (#1357): the first version of this
    copied every column but those two, so a renamed category lost both. An install that ran that
    version has them only in its pre-upgrade backup; `b7e3d9a1c5f2` says so.
    """
    op.execute(sa.text(
        "INSERT OR IGNORE INTO categories (id, name, color, monthly_budget, icon, is_system, "
        "is_excluded_from_cashflow, is_archived, rollover_enabled, parent_id, created_at, updated_at, "
        "target_amount, target_type, target_date, note, is_hidden_from_budgets, sort_order, "
        "target_due_day, target_snoozed_month) "
        "SELECT :new, :new, color, monthly_budget, icon, is_system, is_excluded_from_cashflow, "
        "       is_archived, rollover_enabled, parent_id, created_at, CURRENT_TIMESTAMP, "
        "       target_amount, target_type, target_date, note, is_hidden_from_budgets, sort_order, "
        "       target_due_day, target_snoozed_month "
        "FROM categories WHERE id = :old"
    ).bindparams(old=old, new=new))
    _repoint(old, new)
    op.execute(sa.text("UPDATE categories SET parent_id = :new WHERE parent_id = :old")
               .bindparams(old=old, new=new))
    op.execute(sa.text("DELETE FROM categories WHERE id = :old").bindparams(old=old))


def upgrade() -> None:
    # The reader's own Dutch ids first, where they exist: the row itself moves, with its flags,
    # its budget, its note and its children, and the unique name it holds is freed in the same
    # step. An install that never had them skips this and gets the plain inserts below.
    for old, new, _dutch in RENAMES:
        _carry_over(old, new)

    for cid, name, parent, icon, colour, excluded in NEW:
        op.execute(sa.text(
            "INSERT OR IGNORE INTO categories (id, name, color, monthly_budget, icon, is_system, "
            "is_excluded_from_cashflow, is_archived, rollover_enabled, parent_id, created_at, updated_at) "
            "VALUES (:id, :name, :color, 0.0, :icon, 0, :excluded, 0, 0, :parent, "
            "        CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
        ).bindparams(id=cid, name=name, color=colour, icon=icon, excluded=excluded, parent=parent))
        # A row that was carried over above keeps the reader's own flags; only its NAME becomes the
        # standard one, which the insert above could not set while it was still the old row's.
        op.execute(sa.text("UPDATE categories SET name = :name WHERE id = :id AND name = :id")
                   .bindparams(id=cid, name=name))

    # Particulier goes into Overige Vaste Lasten and disappears.
    _repoint("cat_particulier", "cat_other_fixed_costs")
    op.execute(sa.text("UPDATE categories SET parent_id = 'cat_other_fixed_costs' WHERE parent_id = 'cat_particulier'"))
    op.execute(sa.text("DELETE FROM categories WHERE id = 'cat_particulier'"))

    # Childcare belongs to the children, not to the fixed costs.
    op.execute(sa.text("UPDATE categories SET parent_id = 'cat_children' WHERE id = 'cat_childcare'"))


def downgrade() -> None:
    op.execute(sa.text("UPDATE categories SET parent_id = 'cat_fixed_costs' WHERE id = 'cat_childcare'"))
    # Particulier comes back empty: its rows are indistinguishable from the ones that were already
    # Overige Vaste Lasten, and inventing a split would be worse than an honest empty category.
    op.execute(sa.text(
        "INSERT OR IGNORE INTO categories (id, name, color, monthly_budget, icon, is_system, "
        "is_excluded_from_cashflow, is_archived, rollover_enabled, parent_id, created_at, updated_at) VALUES "
        "('cat_particulier', 'Particulier', '#6b7280', 0.0, 'user', 0, 1, 0, 0, 'cat_fixed_costs', "
        " CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
    ))
    for old, new, dutch in RENAMES:
        # The same four steps in reverse, and for the same two reasons: the name is unique and the
        # foreign keys are enforced.
        op.execute(sa.text(
            "INSERT OR IGNORE INTO categories (id, name, color, monthly_budget, icon, is_system, "
            "is_excluded_from_cashflow, is_archived, rollover_enabled, parent_id, created_at, updated_at, "
            "target_amount, target_type, target_date, note, is_hidden_from_budgets, sort_order) "
            "SELECT :old, :old, color, monthly_budget, icon, is_system, is_excluded_from_cashflow, "
            "       is_archived, rollover_enabled, parent_id, created_at, CURRENT_TIMESTAMP, "
            "       target_amount, target_type, target_date, note, is_hidden_from_budgets, sort_order "
            "FROM categories WHERE id = :new"
        ).bindparams(old=old, new=new))
        _repoint(new, old)
        op.execute(sa.text("UPDATE categories SET parent_id = :old WHERE parent_id = :new")
                   .bindparams(old=old, new=new))
        op.execute(sa.text("DELETE FROM categories WHERE id = :new").bindparams(new=new))
        op.execute(sa.text("UPDATE categories SET name = :dutch WHERE id = :old AND name = :old")
                   .bindparams(old=old, dutch=dutch))
    for cid, *_rest in NEW:
        op.execute(sa.text("UPDATE transactions SET category_id = 'cat_uncategorized' WHERE category_id = :cid")
                   .bindparams(cid=cid))
        op.execute(sa.text("UPDATE transactions SET default_category_id = NULL WHERE default_category_id = :cid")
                   .bindparams(cid=cid))
        op.execute(sa.text("DELETE FROM merchant_aliases WHERE category_id = :cid").bindparams(cid=cid))
        op.execute(sa.text("DELETE FROM merchants WHERE category_id = :cid").bindparams(cid=cid))
        op.execute(sa.text("DELETE FROM categories WHERE id = :cid").bindparams(cid=cid))
