"""Take the transfer mark off a row marked on an own account's name beside a stranger's IBAN.

WHAT THIS IS. Before #1625 the transfer pass read a counterparty name that exactly one own account
carries as a transfer to that account, also when the bank sent a counterparty IBAN that no own
account holds: a payment to a stranger called Emma was a transfer to the pot called Emma, and left
spending. Since #1625 the name is read only when there is no counterparty IBAN, but the pass does
not lower a flag it raised that way, so a row an earlier run marked stays a transfer. Measured on
production on 27 September 2026: two such rows, neither paired, neither towards an account kept by
hand.

WHAT IT DOES. It takes the mark off a visible row that
  · the reader did not mark, and that has no other leg;
  · sits on an active own account, the rows the pass reads;
  · carries a counterparty IBAN that no own account holds, a closed one included, and that is no
    card's settlement IBAN (the matcher lowers that flag itself, #1553). The rule since #1625 never
    marks such a row on its own: neither the name nor the free text is read beside it;
  · names exactly one other active own account, read the way the pass read the name.
The mark comes off the way the matcher takes one down itself: a row filed under the internal
category loses that category, and the next sync files it, because a row without a category is
filed on every run (#1188). The pair path may still find the row's other leg through its text
fallback, which #1625 left alone; with that leg the row is a transfer again, as the rule says.

WHAT IT LEAVES, counted.
  · A paired row: it has its other leg, and taking a pair apart is the reader's call in the app.
  · A row naming an account kept by hand, or recording a move on one: the pass may have moved that
    balance with it. Taking the mark off in the app gives a recorded move back (#1609).
  · A hidden row, which counts nowhere.

`--undo` puts back exactly the marks `--apply` took off, from the record it keeps beside the
backup, and leaves a row the reader has filed by hand since. It prints counts only, never an
amount, a name or an IBAN.

MOST INSTALLS NEVER NEED THIS: only a ledger synced before #1625 with an own account named like
someone it paid. It must not be wired into the installer or an update step: it changes what counts
as spending, which is the reader's decision.

Run:  cd backend && uv run python -m scripts.fix_external_iban_transfers          # shows what it would do
      cd backend && uv run python -m scripts.fix_external_iban_transfers --apply  # backs up, then does it
      cd backend && uv run python -m scripts.fix_external_iban_transfers --undo   # puts the marks back
"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import CAT_INTERNAL
from app.core.timezone import today_local
from app.models.account import Account
from app.models.transaction import Transaction
from app.services.card_balance import CARD_KIND
from app.services.transfer_matcher import _normalize_iban, _normalize_name
from scripts._repair_backup import repair_backup_dir, take_repair_backup

LEDGER_NAME = "fix_external_iban_transfers.json"


async def _marked_by_name(session: AsyncSession) -> tuple[list[Transaction], int, int]:
    """Visible rows the pass marked on an own account's name beside a stranger's IBAN: the ones
    whose mark comes off, how many are paired, and how many name or moved an account kept by
    hand."""
    ours: set[str] = set()
    own_ids: set[str] = set()
    hand_kept: set[str] = set()
    by_name: dict[str, list[str]] = {}
    accounts = await session.execute(
        select(
            Account.id,
            Account.iban,
            Account.name,
            Account.is_manual,
            Account.is_active,
            Account.settlement_iban,
            Account.manual_account_kind,
        ).where(Account.is_own_account.is_(True))
    )
    for account_id, iban, name, is_manual, is_active, settlement, kind in accounts.all():
        normalized = _normalize_iban(iban)
        # An own IBAN is never a stranger's, also on an account no longer active.
        if normalized:
            ours.add(normalized)
        if not is_active:
            continue
        # From here the matcher's own index (step 1 of `match_internal_transfers`).
        if is_manual:
            hand_kept.add(account_id)
        settled = _normalize_iban(settlement)
        if settled and kind == CARD_KIND:
            ours.add(settled)
        if not normalized:
            continue
        own_ids.add(account_id)
        normalized_name = _normalize_name(name)
        if normalized_name:
            by_name.setdefault(normalized_name, []).append(account_id)

    rows = (
        (
            await session.execute(
                select(Transaction).where(
                    Transaction.is_internal_transfer.is_(True),
                    Transaction.is_manual_override.is_(False),
                    Transaction.duplicate_of_id.is_(None),
                    Transaction.counterparty_iban.is_not(None),
                )
            )
        )
        .scalars()
        .all()
    )
    lower: list[Transaction] = []
    paired = moved = 0
    for row in rows:
        counterparty_iban = _normalize_iban(row.counterparty_iban)
        if row.account_id not in own_ids or counterparty_iban is None or counterparty_iban in ours:
            continue
        named = by_name.get(_normalize_name(row.counterparty_name) or "", [])
        if len(named) != 1 or named[0] == row.account_id:
            continue
        if row.matched_transfer_id is not None:
            paired += 1
        elif named[0] in hand_kept or row.moved_manual_account_id is not None:
            moved += 1
        else:
            lower.append(row)
    return lower, paired, moved


async def _undo(session: AsyncSession, ledger: Path) -> int:
    if not ledger.exists():
        print(f"No record of a run at {ledger} — nothing to undo.")
        return 1
    taken: dict[str, str | None] = json.loads(ledger.read_text())["lowered"]
    rows = (
        (await session.execute(select(Transaction).where(Transaction.id.in_(list(taken)))))
        .scalars()
        .all()
    )
    restored = filed_since = 0
    for row in rows:
        if row.is_internal_transfer:
            continue
        if row.is_manual_override:
            # Filed by hand since: the reader's answer stands.
            filed_since += 1
            continue
        row.is_internal_transfer = True
        row.category_id = taken[row.id]
        restored += 1
    await session.commit()
    # The record is spent: a second undo has nothing to put back.
    ledger.unlink(missing_ok=True)
    print(f"marks put back: {restored} of {len(taken)} this script took off")
    if filed_since:
        print(f"  left as filed by hand since: {filed_since}")
    return 0


async def main() -> int:
    from app.core.config import get_settings
    from app.core.database import AsyncSessionLocal

    apply = "--apply" in sys.argv
    undo = "--undo" in sys.argv
    ledger = (repair_backup_dir(get_settings().DATABASE_URL) or Path(".")) / LEDGER_NAME

    async with AsyncSessionLocal() as session:
        if undo:
            return await _undo(session, ledger)

        lower, paired, moved = await _marked_by_name(session)
        print(
            "rows marked a transfer on an own account's name beside a stranger's IBAN: "
            f"{len(lower) + paired + moved}"
        )
        print(f"  paired with another row, left alone                  : {paired}")
        print(f"  naming or moving an account kept by hand, left alone : {moved}")
        print(f"  to take the transfer mark off                        : {len(lower)}")

        if not lower:
            return 0
        if not apply:
            print(
                "\nDry run. Re-run with --apply to back up the database and do it;\n"
                "--undo afterwards puts these marks back."
            )
            return 0

        # Not beside the database: `_repair_backup` says why.
        backup = take_repair_backup(get_settings().DATABASE_URL, "extibantransfer")
        if backup is None:
            print("\nCould not locate the database file to back up — refusing to change anything.")
            return 1
        print(f"\nbackup: {backup}")

        # The record `--undo` reads, written before the rows are: each row with the category it
        # had. A record an earlier run left keeps its own rows.
        taken = {row.id: row.category_id for row in lower}
        if ledger.exists():
            taken.update(json.loads(ledger.read_text())["lowered"])
        ledger.parent.mkdir(parents=True, exist_ok=True)
        ledger.write_text(
            json.dumps(
                {"taken_at": today_local().isoformat(), "lowered": taken, "backup": str(backup)},
                indent=2,
            )
        )

        for row in lower:
            row.is_internal_transfer = False
            # As the matcher lowers a flag itself (#1553): out of the internal category, and the
            # next sync files the row.
            if row.category_id == CAT_INTERNAL:
                row.category_id = None
        await session.commit()

        still, _paired, _moved = await _marked_by_name(session)
        print(f"marks taken off: {len(lower) - len(still)}")
        print(f"still to take off: {len(still)}  (expected 0)")
        print(f"record: {ledger}")
        print("The next sync files these rows under a category; --undo puts the marks back.")
        return 0 if not still else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
