"""Start over (#1289): forget what Balance learned from the reader, or file everything again.

Two levels, one door — Settings → Categorization, at the foot, behind a backup and a confirmation.

``learning`` forgets what the reader taught it and leaves every transaction where it is: the
merchant names learned from corrections (``LEARNED_ALIAS``; what the Shops screen re-pointed stays),
the counterparty memory, the feedback and decision trail, and the trained model file. The
reader's own rules stay — a rule is a choice the reader wrote down, and a choice of the reader's is
never overwritten by anything Balance does (pinned in ``tests/test_the_readers_choice_wins.py``).

``all`` is ``learning`` plus a clean slate: every rule the reader made goes, every transaction
returns to *Uncategorised* with its override and lock lifted, and the engine files the whole ledger
again the way it would for a new reader — the shipped rules, the curated list, the places fixture,
and nothing learned. Categories, budgets, splits, notes, attachments, accounts and the
internal-transfer flags stay.

WHAT BALANCE SHIPS STAYS, OR COMES BACK AT ONCE (#1889). A shipped rule exactly as shipped stays
(`shipped_rules.keep_on_reset`), one missing is put back (`restore_missing`), and each shipped name
a correction had taken over goes back before the reset ends; without that a tester's
Belastingdienst, Zilveren Kruis and Simpel are filed nowhere. What the reader decided about a
shipped rule stays decided.

THE BACKUP COMES FIRST AND IS NOT OPTIONAL, but in the public demo, reseeded nightly (#2017). It
lands in ``backend/data/backups/manual``, named ``<db>.pre-reset-<level>.<stamp>.bak``, through
SQLite's online backup API (a raw file copy misses the write-ahead log). A database that cannot be
copied — not a file, not readable — stops the reset before it touches a row.
"""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from sqlalchemy import delete, exists, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import CAT_UNCATEGORIZED
from app.models.categorization_governance import CategorizationDecision, CategorizationFeedback
from app.models.category_memory import CategoryMemory
from app.models.merchant import Merchant, MerchantAlias
from app.models.rule import Rule
from app.models.transaction import Transaction
from app.services import categorization_ml, merchant_fixture, shipped_rules
from app.services.database_backup import copy_database_aside
from app.services.merchant_lookup import LEARNED_ALIAS

logger = logging.getLogger(__name__)

Level = Literal["learning", "all"]
LEVELS: tuple[Level, ...] = ("learning", "all")

def backup_before(level: Level, database_url: str | None = None) -> Path | None:
    """Copy the database aside; the copy's path, or ``None`` when there is nothing to copy."""
    return copy_database_aside(f"pre-reset-{level}", database_url)


async def _count(session: AsyncSession, stmt) -> int:  # noqa: ANN001 — a Select, typed by SQLAlchemy
    return int((await session.execute(stmt)).scalar_one())


async def forget_learning(session: AsyncSession) -> dict[str, int]:
    """Level 1: what the reader taught Balance goes; the transactions keep their category."""
    out: dict[str, int] = {}
    out["aliases_removed"] = await _count(
        session, select(func.count()).select_from(MerchantAlias).where(LEARNED_ALIAS)
    )
    await session.execute(delete(MerchantAlias).where(LEARNED_ALIAS))
    # ONLY THE MERCHANTS NOTHING POINTS AT ANY MORE (#1585). A correction learned on a shipped name
    # marks its merchant `user` too, and deleting by source took the chain's other shipped names
    # along with it (`ON DELETE CASCADE`).
    await session.execute(delete(Merchant).where(
        Merchant.source == "user",
        ~exists(select(MerchantAlias.id).where(MerchantAlias.merchant_id == Merchant.id)),
    ))
    out["memory_removed"] = await _count(session, select(func.count()).select_from(CategoryMemory))
    await session.execute(delete(CategoryMemory))
    # THE ROWS STAY AND TEACH NO MORE (#1966): the bootstrap after a sync, Re-sort and the retrain
    # learned it all back from them. A later correction of a row teaches again.
    await session.execute(
        update(Transaction)
        .where(Transaction.is_manual_override.is_(True), Transaction.memory_declined.is_(False))
        .values(memory_declined=True)
    )
    out["feedback_removed"] = await _count(
        session, select(func.count()).select_from(CategorizationFeedback)
    )
    await session.execute(delete(CategorizationFeedback))
    await session.execute(delete(CategorizationDecision))
    model = categorization_ml.model_file()
    out["model_removed"] = 1 if model.exists() else 0
    model.unlink(missing_ok=True)
    categorization_ml.signature_file(model).unlink(missing_ok=True)  # the HMAC beside it (#1770, #1780)
    categorization_ml.forget_model()
    return out


async def clear_everything(session: AsyncSession) -> dict[str, int]:
    """Level 2's extra step: the reader's rules go and every transaction is handed back to the engine."""
    out: dict[str, int] = {}
    kept = await shipped_rules.keep_on_reset(session)
    out["rules_removed"] = await _count(
        session, select(func.count()).select_from(Rule).where(Rule.id.not_in(kept))
    )
    await session.execute(delete(Rule).where(Rule.id.not_in(kept)))
    await shipped_rules.bring_up_to_date(session)
    out["rules_restored"] = len(await shipped_rules.restore_missing(session))
    out["transactions_reset"] = await _count(session, select(func.count()).select_from(Transaction))
    await session.execute(
        update(Transaction)
        .values(
            category_id=CAT_UNCATEGORIZED,
            default_category_id=None,
            categorization_source=None,
            categorization_confidence=None,
            is_manual_override=False,
            is_locked_by_user=False,
        )
        .execution_options(synchronize_session=False)
    )
    return out


async def restore_shipped_names(session: AsyncSession, marker: Path) -> None:
    """Put the curated names and the places back where the database lacks them. Commits.

    Both loaders skip a name the database holds and never touch the reader's own (`user`), so this
    adds back only what a reset took. The places only where they were loaded before: without a
    marker the next start loads them all anyway. Behind the lock the start's two loaders share, so a
    reset in the first minute after a start does not race them on the aliases' UNIQUE constraint.
    Non-fatal: the reset has committed, and the next start does the same work.
    """
    from app.services.merchant_seed import seed_curated_merchants

    try:
        async with merchant_fixture.LIST_WRITER:
            await seed_curated_merchants(session)
            await session.commit()
            if merchant_fixture.read_state(marker):
                await merchant_fixture.adopt_places_seed(session, state=marker)
                await session.commit()
    except Exception:
        await session.rollback()
        logger.warning("The shipped names could not be put back now; the next start does it.", exc_info=True)


async def restore_after_earlier_resets(session: AsyncSession, database_url: str | None = None) -> int:
    """The first start after #1889: put back what a reset by the code before it took (#1889).

    In this order: a `rule.deleted` of a shipped rule still in the activity log, and a shipped rule
    the reader edited, become decisions; then each shipped rule missing without a decision is put
    back, logged; then the places marker is emptied, so the start's loader puts back the shipped
    places names (the start's curated seed puts back the curated ones on its own). Nothing the
    reader made or changed is touched: no rule is edited or deleted, no alias of theirs, no
    transaction. Returns how many rules came back. Commits.
    """
    await shipped_rules.adopt_logged_deletions(session)
    await shipped_rules.adopt_earlier_edits(session)
    restored = await shipped_rules.restore_missing(session)
    await session.commit()
    merchant_fixture.refill_at_next_start(merchant_fixture.state_path(database_url=database_url))
    return len(restored)


async def reset_categorisation(
    session: AsyncSession,
    *,
    level: Level,
    database_url: str | None = None,
    on_phase: Callable[[str], None] = lambda _phase: None,
    on_progress: Callable[[int, int], None] | None = None,
    copy_first: bool = True,
) -> dict[str, int]:
    """Back up, clear, and — for ``all`` — match transfers and file everything again.

    ``on_phase`` is told each step as it starts (``backup``, ``clear``, ``transfers``,
    ``categories``), ``on_progress`` the rows the last step has walked. Commits as it goes; the
    counts it returns are the sentence the screen prints when it is over.
    """
    if level not in LEVELS:
        raise ValueError(f"unknown reset level: {level!r}")
    if copy_first:
        on_phase("backup")
        backup = await asyncio.to_thread(backup_before, level, database_url)
        if backup is None:
            raise RuntimeError("The database could not be backed up, so nothing was reset.")
        logger.info("Categorisation reset (%s): backup written to %s", level, backup)

    on_phase("clear")
    out = await forget_learning(session)
    if level == "all":
        out.update(await clear_everything(session))
    await session.commit()
    # THE SHIPPED NAMES COME BACK NOW, NOT AT THE NEXT START (#1585, #1889). A correction takes a
    # shipped name over in place, one row per name, so forgetting it took the name along, and the
    # re-sort below filed those parties nowhere until a restart. The marker is emptied first, so a
    # put-back that fails here still happens at the next start.
    if out["aliases_removed"]:
        marker = merchant_fixture.state_path(database_url=database_url)
        merchant_fixture.refill_at_next_start(marker)
        await restore_shipped_names(session, marker)

    out["matched"] = 0
    out["recategorized"] = 0
    if level == "all":
        from app.services.categorization import recategorize_all
        from app.services.transfer_matcher import match_internal_transfers

        on_phase("transfers")
        # The flags were kept; this only confirms them. `adjust_manual_balances=False` for the
        # reason `scripts/reset_categorisation.py` gives: balances are already right.
        out["matched"] = await match_internal_transfers(session, adjust_manual_balances=False)
        await session.commit()
        on_phase("categories")
        out["recategorized"] = await recategorize_all(session, on_progress=on_progress)
        await session.commit()
        # WHAT STAYED IS PART OF THE ANSWER (#1300): the matcher counts only what it found NEW, so
        # beside the flags this level keeps, its "0 transfers matched" read as if it lost them.
        out["transfers_kept"] = int((await session.execute(
            select(func.count()).select_from(Transaction).where(Transaction.is_internal_transfer.is_(True))
        )).scalar_one())
    return out
