"""Move an existing install onto the curated merchant engine without costing it anything.

THE BIND THIS EXISTS TO REMOVE

Since the curated list replaced the Wikidata + built-in dictionaries, a FRESH install
converges on ``curated`` + ``places`` by itself. An install made before that keeps its old
dumps forever, and the only tool that removed them was ``reset_categorisation`` — which also
deletes every rule, wipes learned memory and feedback, and clears ``is_manual_override`` and
``is_locked_by_user`` on every transaction.

So an existing user's choice was: keep an engine that mis-categorises (one Adyen collection
IBAN tagging fifty unrelated shops as "dining"), or hand over every categorisation decision
they had ever made. Neither is acceptable, and nobody should have to pick.

This is the half of ``reset_categorisation`` that only removes data the USER never authored:

  * dropped: merchant aliases sourced ``wikidata`` and ``builtin`` — bulk imports, superseded
    by the curated list, which nobody chose;
  * kept: rules, category memory, feedback, decisions, ``user``-sourced aliases, and every
    ``is_manual_override`` / ``is_locked_by_user`` flag.

DELETE ORDER IS LOad-BEARING

``merchant_aliases.merchant_id`` is ``ON DELETE CASCADE`` (``models/merchant.py``) and the
app runs with ``PRAGMA foreign_keys = ON`` (``core/database.py``). Deleting a merchant row
therefore deletes ITS aliases too — including a ``user`` alias that happens to hang off a
built-in merchant, which is exactly the hand-corrected data this pass promises to keep.

So aliases go first, by their own ``source``, and a merchant row is only removed once it has
no aliases left at all. ``reset_categorisation`` can delete merchants directly because it
discards ``user`` aliases anyway; here that shortcut would quietly destroy the thing being
protected.

IDEMPOTENT BY CONSTRUCTION

The precondition is its own ledger: the pass runs when unaudited rows exist and its own
success removes them, so a second run finds nothing. No marker, no migration bookkeeping,
and a post-cutover install never does any work.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.merchant import MerchantAlias

logger = logging.getLogger(__name__)

UNAUDITED_SOURCES = ("wikidata", "builtin")


@dataclass(frozen=True)
class RefreshResult:
    aliases_removed: int
    merchants_removed: int
    curated_added: int
    transactions_recategorised: int

async def unaudited_alias_count(session: AsyncSession) -> int:
    """How many bulk-imported aliases remain. Zero means this install is already converted."""
    return int(
        (
            await session.execute(
                select(func.count())
                .select_from(MerchantAlias)
                .where(MerchantAlias.source.in_(UNAUDITED_SOURCES))
            )
        ).scalar_one()
    )


async def refresh_curated_categorisation(
    session: AsyncSession,
    *,
    log: Callable[[str], None] = logger.info,
) -> RefreshResult:
    """Drop the unaudited dumps, seed the curated list, re-categorise. Caller commits.

    Preserves every user-authored artefact. ``recategorize_all`` already excludes
    transactions carrying ``is_manual_override`` or ``is_locked_by_user`` in its own WHERE
    clause, so re-categorisation cannot walk over a manual decision either.
    """
    from app.services.categorization import recategorize_all
    from app.services.merchant_seed import seed_curated_merchants

    # Counted before deleting rather than read off rowcount: the count is the number this
    # reports to the user, and a SELECT says the same thing on every driver.
    aliases_removed = await unaudited_alias_count(session)
    await session.execute(
        text("DELETE FROM merchant_aliases WHERE source IN ('wikidata', 'builtin')")
    )

    # Only merchant rows that now have NO alias at all — anything still referenced is either
    # curated/places or carries a user alias, and must survive. Never a bare
    # `DELETE FROM merchants WHERE source IN (...)`: the CASCADE would take user aliases too.
    orphan_clause = (
        "FROM merchants WHERE source IN ('wikidata', 'builtin') "
        "AND id NOT IN (SELECT merchant_id FROM merchant_aliases)"
    )
    merchants_removed = int(
        (await session.execute(text(f"SELECT COUNT(*) {orphan_clause}"))).scalar_one()  # noqa: S608 — the interpolated fragment is a module constant, no user input
    )
    await session.execute(text(f"DELETE {orphan_clause}"))  # noqa: S608 — same constant fragment

    curated_added = await seed_curated_merchants(session)

    # refresh_subscriptions is left at its default: this changes which category a transaction
    # lands in, and the subscription view is derived from exactly that.
    #
    # Worth being exact about, because it is the one thing here that DOES touch a protected
    # row: `_refresh_flags` recomputes `is_subscription` / `is_fixed_cost` across the board
    # with no override/lock check, so those two can flip on a transaction the user pinned.
    # They are derived labels, not decisions — the user pinned a CATEGORY, and leaving the
    # derived view disagreeing with the new categories would be its own kind of wrong. The
    # guarantee this pass makes is about authored data: category, the two flags that record
    # the user's intent, rules, and user aliases.
    recategorised = await recategorize_all(session)

    result = RefreshResult(
        aliases_removed=aliases_removed,
        merchants_removed=merchants_removed,
        curated_added=curated_added,
        transactions_recategorised=recategorised,
    )
    log(
        f"Curated categorisation refresh: removed {aliases_removed} unaudited alias(es) and "
        f"{merchants_removed} orphaned merchant(s), added {curated_added} curated alias(es), "
        f"re-categorised {recategorised} transaction(s). Rules, manual overrides and locks "
        f"were not touched."
    )
    return result
