"""Reset categorisation to the curated-merchant setup (the ``make resetcat`` command).

For the owner + testers + production to adopt the new categorisation engine on an existing
install. It:
  1. makes a timestamped backup of the SQLite DB;
  2. clears every learned/personal categorisation crutch — transaction categories, ALL rules
     (they become pure user overrides going forward), the learned merchant memory, feedback,
     decision trace, and the personally-learned merchant aliases;
  3. drops the noisy unaudited merchant dumps (Wikidata + builtin), replaced by the curated list;
  4. seeds the curated NL + global-giants merchant list;
  5. re-runs the categorisation engine and retrains the per-user ML model;
  6. prints a coverage summary.

Run: ``make resetcat`` (or ``cd backend && uv run python -m scripts.reset_categorisation``).
Destructive but fully reversible via the backup. Set ``RESETCAT_YES=1`` to skip the prompt.
"""
from __future__ import annotations

import asyncio
import os


async def _run() -> None:
    from sqlalchemy import text

    from app.core.config import get_settings
    from app.core.database import AsyncSessionLocal
    from app.services.categorization import recategorize_all
    from app.services.categorization_ml import retrain_model
    from app.services.merchant_seed import seed_curated_merchants
    from app.services.transfer_matcher import match_internal_transfers
    from scripts._repair_backup import take_repair_backup

    # NOT beside the database — see `_repair_backup`. Its sibling script wrote a copy there and
    # a 42 MB database reached a commit on 13 August; this one had the same shape and had simply
    # not been run with a real database since.
    backup = take_repair_backup(get_settings().DATABASE_URL, "resetcat")
    if backup is not None:
        print(f"  backup: {backup}")
    else:
        print("  WARNING: could not locate the DB file for a backup — continuing without one.")

    async with AsyncSessionLocal() as s:
        # 1. clear personal/learned categorisation state, incl. stale internal-transfer
        #    flags (recomputed from scratch below — they are not user data here since
        #    is_manual_override is also reset).
        await s.execute(text(
            "UPDATE transactions SET category_id=NULL, is_manual_override=0, "
            "is_locked_by_user=0, is_internal_transfer=0, matched_transfer_id=NULL"
        ))
        nrules = (await s.execute(text("SELECT COUNT(*) FROM rules"))).scalar_one()
        await s.execute(text("DELETE FROM rules"))
        for tbl in ("category_memory", "categorization_feedback", "categorization_decisions"):
            await s.execute(text(f"DELETE FROM {tbl}"))  # noqa: S608 — hardcoded identifiers only; no user input reaches the query
        # 2. drop the legacy / learned merchant data the curated list replaces:
        #    - wikidata + builtin: large unaudited dumps that false-match NL merchants
        #      (e.g. one Adyen collection IBAN tagged 50 shops as "dining"); superseded
        #      by the curated list (the good builtin entries are folded into it).
        #    - user: personally-learned aliases (incl. poisoned shared-IBAN aliases) —
        #      a true clean slate, exactly like the rules/memory cleared above.
        legacy_sources = "('wikidata', 'builtin', 'user')"
        wiped = (await s.execute(text(
            f"SELECT COUNT(*) FROM merchant_aliases WHERE source IN {legacy_sources}"  # noqa: S608 — hardcoded identifiers only; no user input reaches the query
        ))).scalar_one()
        await s.execute(text(f"DELETE FROM merchant_aliases WHERE source IN {legacy_sources}"))  # noqa: S608 — hardcoded identifiers only; no user input reaches the query
        await s.execute(text(f"DELETE FROM merchants WHERE source IN {legacy_sources}"))  # noqa: S608 — hardcoded identifiers only; no user input reaches the query
        await s.commit()
        print(
            f"  cleared: categories, {nrules} rules, memory/feedback/decisions; "
            f"dropped {wiped} legacy/learned aliases (wikidata+builtin+user)"
        )

        # 3. seed the curated list
        added = await seed_curated_merchants(s)
        await s.commit()
        print(f"  seeded curated merchant aliases (+{added} new)")

        # 3b. recompute internal transfers from scratch (flags were reset above).
        #     adjust_manual_balances=False: balances are already correct, this is a
        #     categorisation reset — re-adjusting would double-count.
        n_internal = await match_internal_transfers(s, adjust_manual_balances=False)
        await s.commit()
        print(f"  matched internal transfers: {n_internal}")

        # 4. re-categorise + retrain
        changed = await recategorize_all(s)
        await s.commit()
        print(f"  recategorised {changed} transactions")
        try:
            n = await retrain_model(s)
            await s.commit()
            print(f"  retrained ML model on {n} examples")
        except Exception as exc:  # noqa: BLE001 - retrain is best-effort
            print(f"  ML retrain skipped: {exc}")

        # 5. coverage summary
        total = (await s.execute(text("SELECT COUNT(*) FROM transactions WHERE is_internal_transfer=0"))).scalar_one()
        uncat = (await s.execute(text(
            "SELECT COUNT(*) FROM transactions WHERE is_internal_transfer=0 AND (category_id IS NULL OR category_id='cat_uncategorized')"
        ))).scalar_one()
        cov = 100 * (total - uncat) / max(total, 1)
        print(f"\n  done. external transactions categorised: {total - uncat}/{total} = {cov:.1f}% (uncategorised: {uncat})")


def main() -> None:
    print("\nResetcat — reset categorisation to the curated-merchant setup.")
    print("This CLEARS all categories, ALL rules, learned memory + aliases, and the unaudited")
    print("merchant dumps (Wikidata + builtin), then re-categorises from the curated list.")
    print("A timestamped DB backup is made first.\n")
    if os.environ.get("RESETCAT_YES") != "1":
        try:
            if input("Type 'reset' to continue: ").strip().lower() != "reset":
                print("Aborted.")
                return
        except EOFError:
            print("No TTY and RESETCAT_YES != 1 — aborted.")
            return
    asyncio.run(_run())


if __name__ == "__main__":
    main()
