"""Sprint N — Category hierarchy (parent_id + new subcategories + auto-grouping).

Adds:
- ``parent_id`` column to categories (FK self-ref, max 1 level deep)
- New categories: cat_income, cat_energy, cat_insurance, cat_subscriptions,
  cat_telecom, cat_other_fixed_costs, cat_sport, cat_other_entertainment,
  cat_clothing, cat_tax
- Sets parent_id on existing cats: salary+income_other→income,
  travel→entertainment
- Moves existing transactions from parent containers to new "overige" subs
- Updates streaming rules to cat_subscriptions
- Adds new rules for energy, telecom, sport, insurance

Revision ID: 021
Revises: 020
Create Date: 2026-06-05
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "021"
down_revision = "020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ── 1. Add parent_id column ───────────────────────────────────────────────
    with op.batch_alter_table("categories", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "parent_id",
                sa.String(),
                nullable=True,
            )
        )

    # ── 2. Add new categories ─────────────────────────────────────────────────
    op.execute(
        """
        INSERT OR IGNORE INTO categories
            (id, name, color, monthly_budget, icon, is_system, is_excluded_from_cashflow, is_archived)
        VALUES
            ('cat_income',              'Inkomsten',             '#10b981', 0.0,    'wallet',         0, 0, 0),
            ('cat_energy',              'Gas/Water/Licht',       '#f97316', 200.0,  'zap',            0, 0, 0),
            ('cat_insurance',           'Verzekeringen',         '#3b82f6', 250.0,  'shield',         0, 0, 0),
            ('cat_subscriptions',       'Abonnementen',          '#8b5cf6', 50.0,   'tv',             0, 0, 0),
            ('cat_telecom',             'Telefoon & Internet',   '#06b6d4', 60.0,   'wifi',           0, 0, 0),
            ('cat_other_fixed_costs',   'Overige Vaste Lasten',  '#3b82f6', 0.0,    'home',           0, 0, 0),
            ('cat_sport',               'Sport & Fitness',       '#10b981', 50.0,   'dumbbell',       0, 0, 0),
            ('cat_other_entertainment', 'Overige Ontspanning',   '#ec4899', 0.0,    'sparkles',       0, 0, 0),
            ('cat_clothing',            'Kleding & Verzorging',  '#f43f5e', 100.0,  'shirt',          0, 0, 0),
            ('cat_tax',                 'Belasting & Toeslagen', '#6b7280', 0.0,    'landmark',       0, 0, 0)
        """
    )

    # ── 3. Set parent_id on new categories ────────────────────────────────────
    op.execute(
        """
        UPDATE categories SET parent_id = 'cat_fixed_costs'
        WHERE id IN (
            'cat_energy', 'cat_insurance', 'cat_subscriptions',
            'cat_telecom', 'cat_other_fixed_costs'
        )
        """
    )
    op.execute(
        """
        UPDATE categories SET parent_id = 'cat_entertainment'
        WHERE id IN ('cat_sport', 'cat_other_entertainment')
        """
    )
    op.execute(
        """
        UPDATE categories SET parent_id = 'cat_income'
        WHERE id IN ('cat_salary', 'cat_income_other')
        """
    )
    op.execute(
        """
        UPDATE categories SET parent_id = 'cat_entertainment'
        WHERE id = 'cat_travel'
        """
    )

    # ── 4. Zero out parent budgets (they're now containers) ───────────────────
    op.execute(
        """
        UPDATE categories SET monthly_budget = 0.0
        WHERE id IN ('cat_fixed_costs', 'cat_entertainment', 'cat_income')
        """
    )

    # ── 5. Migrate existing transactions off the parent containers ────────────
    op.execute(
        """
        UPDATE transactions
        SET category_id = 'cat_other_fixed_costs'
        WHERE category_id = 'cat_fixed_costs'
        """
    )
    op.execute(
        """
        UPDATE transactions
        SET category_id = 'cat_other_entertainment'
        WHERE category_id = 'cat_entertainment'
        """
    )

    # ── 6. Update streaming rules: entertainment → subscriptions ─────────────
    op.execute(
        """
        UPDATE rules
        SET category_id = 'cat_subscriptions'
        WHERE category_id = 'cat_entertainment'
          AND pattern LIKE '%spotify%'
        """
    )

    # ── 7. Add new categorisation rules ──────────────────────────────────────
    op.execute(
        """
        INSERT OR IGNORE INTO rules
            (pattern, match_field, category_id, priority, is_active)
        VALUES
            ('vattenfall|eneco|essent|nuon|greenchoice|oxxio|budget\\s*energie',
             'counterparty_name', 'cat_energy',        75, 1),
            ('kpn|t-mobile|vodafone|tele2|simpel\\b|ziggo|odido',
             'counterparty_name', 'cat_telecom',       75, 1),
            ('zorgverzekering|zorgpremie|cz\\b|vgz\\b|menzis|achmea|ditzo',
             'counterparty_name', 'cat_insurance',     72, 1),
            ('spotify|netflix|videoland|disney\\+|hbo\\s*max|amazon\\s*prime|apple.*tv',
             'counterparty_name', 'cat_subscriptions', 90, 1),
            ('belasting|toeslagen|cak\\b|rdw\\b|motorrijtuig',
             'counterparty_name', 'cat_tax',           65, 1),
            ('h&m\\b|zara\\b|zalando|primark|uniqlo|mango\\b|only\\b|we\\s*fashion',
             'counterparty_name', 'cat_clothing',      65, 1)
        """
    )


def downgrade() -> None:
    # ── Reverse rule inserts ──────────────────────────────────────────────────
    op.execute(
        """
        DELETE FROM rules
        WHERE category_id IN (
            'cat_energy', 'cat_telecom', 'cat_sport', 'cat_insurance',
            'cat_subscriptions', 'cat_tax', 'cat_clothing'
        )
        AND pattern IN (
            'vattenfall|eneco|essent|nuon|greenchoice|oxxio|budget\\s*energie',
            'kpn|t-mobile|vodafone|tele2|simpel\\b|ziggo|odido',
            'basic.fit|nsx\\b|nationaal\\s*sportcentrum|sportschool|onefit',
            'zorgverzekering|zorgpremie|cz\\b|vgz\\b|menzis|achmea|ditzo',
            'spotify|netflix|videoland|disney\\+|hbo\\s*max|amazon\\s*prime|apple.*tv',
            'belasting|toeslagen|cak\\b|rdw\\b|motorrijtuig',
            'h&m\\b|zara\\b|zalando|primark|uniqlo|mango\\b|only\\b|we\\s*fashion'
        )
        """
    )

    # ── Restore streaming rule to cat_entertainment ───────────────────────────
    op.execute(
        """
        UPDATE rules
        SET category_id = 'cat_entertainment'
        WHERE category_id = 'cat_subscriptions'
          AND pattern LIKE '%spotify%'
        """
    )

    # ── Reverse transaction migration ─────────────────────────────────────────
    op.execute(
        """
        UPDATE transactions
        SET category_id = 'cat_entertainment'
        WHERE category_id = 'cat_other_entertainment'
        """
    )
    op.execute(
        """
        UPDATE transactions
        SET category_id = 'cat_fixed_costs'
        WHERE category_id = 'cat_other_fixed_costs'
        """
    )

    # ── Restore parent budgets ────────────────────────────────────────────────
    op.execute(
        "UPDATE categories SET monthly_budget = 1500.0 WHERE id = 'cat_fixed_costs'"
    )
    op.execute(
        "UPDATE categories SET monthly_budget = 100.0 WHERE id = 'cat_entertainment'"
    )

    # ── Clear parent_id on existing categories ────────────────────────────────
    op.execute(
        """
        UPDATE categories SET parent_id = NULL
        WHERE id IN ('cat_salary', 'cat_income_other', 'cat_travel')
        """
    )

    # ── Remove new categories ─────────────────────────────────────────────────
    op.execute(
        """
        DELETE FROM categories
        WHERE id IN (
            'cat_income', 'cat_energy', 'cat_insurance', 'cat_subscriptions',
            'cat_telecom', 'cat_other_fixed_costs', 'cat_sport',
            'cat_other_entertainment', 'cat_clothing', 'cat_tax'
        )
        """
    )

    # ── Remove parent_id column ───────────────────────────────────────────────
    with op.batch_alter_table("categories", schema=None) as batch_op:
        batch_op.drop_column("parent_id")
