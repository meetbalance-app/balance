"""Re-file the transactions whose category contradicts the direction of their money.

WHAT THIS IS. A payment OUT is not income. The engine refuses that combination since
`_sign_contradicts` landed, but the rows that were filed before it existed are still filed: on the
owner's data, 182 negative transactions sitting under the income subtree. Measured by how they got
there:

    176  put there by the ML model
      6  put there by the learned memory
      0  set by hand

Nothing here was a choice anybody made, which is why re-filing them is a cleanup rather than an
overwrite — and it is also why the script REFUSES to touch a row carrying a manual override, even
though there are none today.

WHY NOT `POST /sync/recategorize`. That reruns the engine over the whole table to repair 182 rows,
and on the way it re-decides everything the engine has ever decided correctly. A big instrument for
a small job, and the owner said so. `recategorize_all` takes a set of ids; this hands it exactly the
contradicting ones and nothing else.

WHAT IT DOES NOT DO. It does not undo the memory rows that taught the mistake: a counterparty the
reader once filed as income keeps that association, and the sign rule is what stops it being
offered again. It does not touch positive transactions. And it does not decide what the right
category IS — it hands the rows back to the engine, which now has the rule, and accepts whatever it
says, including Uncategorised.

MOST INSTALLS NEVER NEED THIS, and it must not be wired into the installer or an update step.

  A NEW install cannot have these rows: the engine carries the sign rule from its first
  transaction, so the combination is never written.

  An EXISTING install repairs itself at the next sync. `sync_service` calls `recategorize_all`
  with no id filter (sync_service.py:1324, :1372, :1622), and that re-decides EVERY row whose
  `is_manual_override` is false — whatever category it currently holds (categorization.py:1068).
  With the rule in place the contradicting ones are re-filed on the way through.

  What is left for this script is the one case that is genuinely its own: repairing them NOW,
  without waiting for a sync. That is a person's decision about their own books, which is also
  why it refuses to run without `--apply` and takes a backup first.

Run:  cd backend && uv run python -m scripts.fix_income_sign_rows          # shows what it would do
      cd backend && uv run python -m scripts.fix_income_sign_rows --apply  # backs up, then does it
"""
from __future__ import annotations

import asyncio
import sys

from sqlalchemy import select

from scripts._repair_backup import take_repair_backup


async def main() -> int:
    from app.core.config import get_settings
    from app.core.database import AsyncSessionLocal
    from app.models.category import KIND_INCOME, Category
    from app.models.transaction import Transaction
    from app.services.categorization import recategorize_all

    apply = "--apply" in sys.argv

    async with AsyncSessionLocal() as session:
        income_ids = set(
            (
                await session.execute(
                    select(Category.id).where(Category.kind == KIND_INCOME)
                )
            )
            .scalars()
            .all()
        )
        if not income_ids:
            print("No income subtree in this database — nothing to check.")
            return 0

        rows = (
            (
                await session.execute(
                    select(Transaction).where(
                        Transaction.amount < 0,
                        Transaction.category_id.in_(income_ids),
                        Transaction.duplicate_of_id.is_(None),
                    )
                )
            )
            .scalars()
            .all()
        )
        # A row somebody set by hand is a decision, not a defect — it stays whatever it says.
        manual = [t for t in rows if t.is_manual_override]
        targets = [t for t in rows if not t.is_manual_override]

        print(f"payments OUT filed under income : {len(rows)}")
        print(f"  set by hand, left alone       : {len(manual)}")
        print(f"  to be handed back to the engine: {len(targets)}")
        by_source: dict[str, int] = {}
        for t in targets:
            by_source[t.categorization_source or "unknown"] = (
                by_source.get(t.categorization_source or "unknown", 0) + 1
            )
        for source, n in sorted(by_source.items(), key=lambda kv: -kv[1]):
            print(f"      {source:<10} {n}")

        if not targets:
            return 0
        if not apply:
            print("\nDry run. Re-run with --apply to back up the database and do it.")
            return 0

        # NOT beside the database. This wrote `<db>.incomesign.<stamp>.bak` into `backend/data/`,
        # and on 13 August that 42 MB copy of somebody's finances went into a commit — the ignore
        # rule listed extensions and `.bak` was not one of them. The copy now lands in
        # `backups/manual`, which git does not walk.
        backup = take_repair_backup(get_settings().DATABASE_URL, "incomesign")
        if backup is None:
            print("\nCould not locate the database file to back up — refusing to change anything.")
            return 1
        print(f"\nbackup: {backup}")

        changed = await recategorize_all(
            session, transaction_ids={t.id for t in targets}, refresh_subscriptions=False
        )
        await session.commit()
        print(f"re-filed: {changed}")

        left = (
            (
                await session.execute(
                    select(Transaction.id).where(
                        Transaction.amount < 0,
                        Transaction.category_id.in_(income_ids),
                        Transaction.duplicate_of_id.is_(None),
                        Transaction.is_manual_override.is_(False),
                    )
                )
            )
            .scalars()
            .all()
        )
        print(f"still contradicting: {len(left)}  (expected 0)")
        return 0 if not left else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
