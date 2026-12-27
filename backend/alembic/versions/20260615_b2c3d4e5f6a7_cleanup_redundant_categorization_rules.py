"""Clean up redundant and false-positive-prone default categorization rules.

Analysis of 24.8k production transactions (June 2026) showed:
- Rule 2  (spotify/netflix/... → cat_subscriptions): exact duplicate of rule 12
  (rule 12 is a superset with amazon prime + apple tv). Zero unique hits.
- Rule 7  (zorgverzekering/cz/vgz/menzis/achmea → cat_health): same pattern
  as rule 11 (which adds ditzo). Rule 7 is the subset duplicate. Zero unique
  hits since cat_insurance now exists.
- Rule 10 (basic.fit/nsx/sportschool → cat_sport): nsx\\b matches any word
  ending in "nsx"; basic.fit uses unescaped dot (matches any char). Also
  0 hits in production — memory handles all sport merchants.
- Rule 3  (ns\\b|ovpay|connexxion|arriva|qbuzz|gvb → cat_transport): ns\\b
  generates false positives on "SNS Bank", "Bij Ons", "Hans Anders",
  "Bistro bij Ons", "DIXONS", words ending in "ns". Fix: replace ns\\b
  with (?i:^ns[- ]|ns\\.nl|\\bns\\s+fiets|\\bns-) (explicit NS-prefix forms).
  The simpler fix is to remove ns\\b and keep the other OV keywords — NS
  transactions are almost universally caught by memory after 1 booking.
- Rule 6  (hypotheek|huur|mortgage on description): 'huur' matches
  'inhuur', 'verhuurkracht', 'verhuurder'. Replace with word-boundary form.
- Rule 10 seed in 021: basic.fit uses dot as any-char wildcard; fix to
  basic[\\.\\s]fit in the description of fresh installs (handled by removing
  the rule — sport merchants are better handled by memory/ML).

Revision ID: b2c3d4e5f6a7
Revises: a1b2c3d4e5f6
Create Date: 2026-06-15
"""
from __future__ import annotations

from alembic import op

revision: str = "b2c3d4e5f6a7"
down_revision: str | None = "a1b2c3d4e5f6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. Delete rule 2: exact subset-duplicate of rule 12 (subscriptions).
    #    Rule 12 covers spotify|netflix|videoland|disney+|hbo max|amazon prime|apple.*tv
    #    Rule 2 is just the first 5 of those — never fires first due to same priority.
    op.execute("DELETE FROM rules WHERE id = 2")

    # 2. Delete rule 7: duplicate of rule 11 for cat_health/cat_insurance.
    #    Rule 11 (with ditzo, → cat_insurance) supersedes rule 7 (→ cat_health).
    #    Keeping both causes ambiguity between cat_health and cat_insurance for
    #    the same counterparty pattern. cat_insurance is the more specific category.
    op.execute("DELETE FROM rules WHERE id = 7")

    # 3. Delete rule 10: sport rule with problematic patterns.
    #    - nsx\\b matches any word ending in "nsx" (e.g. "BRONSX")
    #    - basic.fit uses unescaped dot (regex any-char wildcard)
    #    - nationaal\\s*sportcentrum is highly specific and not a national chain
    #    - onefit/sportschool are already covered by dictionary + memory stages
    #    Sport merchants are reliably learned by category_memory after first transaction.
    op.execute("DELETE FROM rules WHERE id = 10")

    # 4. Fix rule 3: remove ns\\b from the OV/transport pattern.
    #    ns\\b generates false positives on: SNS Bank, "Bij Ons", "Hans Anders",
    #    "Bistro bij Ons", "DIXONS", words ending in "ns" (e.g. "Italians").
    #    NS train station BEA-transactions are recognised by memory after first booking.
    #    The remaining keywords (ovpay|connexxion|arriva|qbuzz|gvb) still catch
    #    OV-chipkaart + regional carriers reliably.
    op.execute(
        r"""
        UPDATE rules
        SET pattern = 'ovpay|connexxion|arriva|qbuzz|gvb'
        WHERE id = 3
        """
    )

    # 5. Fix rule 6: tighten 'huur' to word boundary to prevent false positives
    #    on 'inhuur', 'verhuurder', 'verhuurkracht' in description fields.
    op.execute(
        r"""
        UPDATE rules
        SET pattern = 'hypotheek|\bhuur\b|mortgage'
        WHERE id = 6
        """
    )


def downgrade() -> None:
    # Restore deleted rules
    op.execute(
        r"""
        INSERT OR IGNORE INTO rules (id, pattern, match_field, category_id, priority, is_active)
        VALUES
            (2,  'spotify|netflix|videoland|disney\+|hbo\s*max',
             'counterparty_name', 'cat_subscriptions', 90, 1),
            (7,  'zorgverzekering|zorgpremie|cz\b|vgz\b|menzis|achmea',
             'counterparty_name', 'cat_health', 60, 1),
            (10, 'basic.fit|nsx\b|nationaal\s*sportcentrum|sportschool|onefit',
             'counterparty_name', 'cat_sport', 70, 1)
        """
    )

    # Restore rule 3 pattern
    op.execute(
        r"""
        UPDATE rules
        SET pattern = 'ns\b|ovpay|connexxion|arriva|qbuzz|gvb'
        WHERE id = 3
        """
    )

    # Restore rule 6 pattern
    op.execute(
        r"""
        UPDATE rules
        SET pattern = 'hypotheek|huur|mortgage'
        WHERE id = 6
        """
    )
