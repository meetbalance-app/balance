"""Undo a statement import that ran twice, in one move, reversibly.

WHAT THIS IS FOR. A tester's ledger held 1,520 duplicate pairs — 1,519 of them with both rows
written by the PDF statement import, concentrated in 2017-2019 at 68-78% of all rows in those
years and 0% everywhere else. One route, run twice, over a contiguous window. Before the removal
those three years sat 43% above the untouched 2020-2021 baseline; after it, 9% below. The
duplication explains the whole anomaly.

At that size the existing repair is not a repair. "Merge" on the duplicates screen is one press
per pair, and 1,520 presses is not a decision anybody makes — it is a decision they abandon
halfway, leaving a ledger that is half corrected and no longer tells them which half.

WHAT IT DOES, AND WHAT IT REFUSES TO DO.

It does not delete anything. It sets ``duplicate_of_id`` — the same soft-merge the screen's own
button uses — so the second copy is hidden from every figure, listing and export while staying in
the history, and the existing unmerge puts it back. This script's own ``--undo`` reverses exactly
the rows it hid, and nothing else.

It only acts on pairs whose two rows did not ARRIVE TOGETHER, by the duplicates screen's own
definition (``duplicate_suspects.arrived_together``, #1964). Two ids the bank issued are two
bookings; two rows of one import run are one file; two rows imported before runs were stamped are
one file when they share ``created_at``, a database default stamped at insert and never set by
hand, so the wall clock of the run that wrote them. A file that lists a payment twice is a real
repeat and not this script's business. That distinction is the whole safety of the thing: without
it, an ordinary ledger's genuine same-day repeats would be hidden as though they were an accident.
Pairs that arrived together are counted and named, never touched. ``--same-moment-too`` exists
for the case where a person has looked at that list and decided otherwise; it is not the default
and it says so every time it runs.

Nor does it act on two rows that EACH CARRY A SOURCE-LINE KEY (#1964): the later import read the
earlier row's key and wrote its own line as a line of its own. A fuller export that lists the same
coffee twice brings its second coffee in beside the first, and that is a purchase. A copy hidden
behind either row, by this repair, the import, a merge by hand or an earlier one, answers for that
row, so what its key tells apart stays as well. They are counted. A keyed line a poppler or parser change minted anew is recognised by the
import itself since #1455, and an older pair of that kind stays on the duplicates screen.

It leaves manual (cash) rows alone. Hiding one of those has to move an account balance back, and
the endpoint does that atomically; a script that set the column directly would leave the balance
overstated. They are counted and named so nobody thinks they were handled.

It never touches a row already merged, a row tagged ``duplicate-reviewed`` (the reader has said
"not a duplicate" about that one), or an internal transfer.

WHICH ROW SURVIVES. The row that carries the reader's own work — a category set or locked by
hand, a note, a split, tags, an attachment, a correction the engine learned from, a recurring
override, the reader's own name for the counterparty, a row left out of the totals. Measured on
the tester's ledger (3 September 2026): 21 of the 1,519 earlier rows carried such work and 22 of
the later ones did, so "keep the earlier" would have thrown away hand work on 22 rows, and "keep
the later" on 21. When neither row carries work, the earlier one survives, by
``created_at``, ties broken by the lower id — stable across two runs. When BOTH carry work and
they agree on the category, the later copy's work is a duplicate of the survivor's and is hidden
with it, except its label, its exclusion from the totals and its receipts, which go to the
survivor, whose own values stand (#1964), and come back with ``--undo``; when both carry work and
DISAGREE on the category, the script does not choose: the pair is left visible and named, because
a person put two different answers on one movement and only a person can say which.

THE NAME. On that same ledger the earlier row of 1,515 pairs carried the WHOLE raw statement line
as its counterparty name (the parser of the first import stored it that way) and the later row the
parsed name — ``TRIBUUT BELASTINGCENTRUM Omschrijving: … Valutadatum: 27-12-2019`` against
``TRIBUUT BELASTINGCENTRUM``. Keeping the earlier row would leave three years of names like that.
So when the hidden row's name is a strict prefix of the survivor's, the survivor takes the shorter
name. That reads the two names themselves — the parsed name is the start of the raw line, by
construction — and not the clock, which would only be a proxy for "which parser wrote this". The
old name is recorded and ``--undo`` puts it back.

MOST INSTALLS NEVER NEED THIS. A ledger with no double import finds nothing and says so.

SINCE #847 THE DECISION LIVES IN `app.services.duplicate_import` and the app offers the same
repair from the duplicates screen; this file is the command-line face of it — the report, the
flags, the backup — and calls the service so the two cannot drift.

Run:  cd backend && uv run python -m scripts.undo_duplicate_import          # shows what it would do
      cd backend && uv run python -m scripts.undo_duplicate_import --apply  # backs up, then does it
      cd backend && uv run python -m scripts.undo_duplicate_import --undo   # puts back what it hid
"""
from __future__ import annotations

import asyncio
import sys
from collections import defaultdict
from pathlib import Path

from app.services import duplicate_import
from app.services.duplicate_import import LEDGER_NAME  # noqa: F401 — the tests read the name here
from scripts._repair_backup import repair_backup_dir, take_repair_backup

SAMPLE_ROWS = 12


def _fmt(amount: float) -> str:
    return f"{amount:>12,.2f}"


async def _undo(session, ledger: Path) -> int:
    try:
        done = await duplicate_import.undo(session, ledger)
    except duplicate_import.LoanWouldBeInCredit as exc:
        print(f"{exc} Nothing was changed.")
        return 1
    if done is None:
        print(f"No record of a run at {ledger} — nothing to undo.")
        return 1
    print(f"restored: {done.restored} of {done.hidden_by_run} row(s) this script had hidden")
    if done.names_back:
        print(f"names put back: {done.names_back}")
    if done.restored < done.hidden_by_run:
        print(
            f"  ({done.hidden_by_run - done.restored} were already visible again — unmerged by hand, "
            "or a previous --undo)"
        )
    from app.api.v1.endpoints.transactions import _invalidate_duplicate_cache

    _invalidate_duplicate_cache()
    return 0


async def main() -> int:  # noqa: C901 — a report and a decision, read top to bottom
    from app.core.config import get_settings
    from app.core.database import AsyncSessionLocal

    apply = "--apply" in sys.argv
    undo = "--undo" in sys.argv
    same_moment_too = "--same-moment-too" in sys.argv

    backup_dir = repair_backup_dir(get_settings().DATABASE_URL)
    ledger = (backup_dir or Path(".")) / LEDGER_NAME

    async with AsyncSessionLocal() as session:
        if undo:
            return await _undo(session, ledger)

        plan = await duplicate_import.plan(session, same_moment_too=same_moment_too)
        if not plan.pairs:
            print("No possible duplicates at all. Nothing to undo.")
            return 0
        rows = plan.rows
        hide = set(plan.hide)
        rename = plan.rename

        print(f"possible duplicate pairs:            {plan.pairs:>7}")
        print(
            f"  rows that arrived with their survivor: {plan.same_moment:>7}  <- one file, or two bank ids"
        )
        if plan.told_apart:
            print(f"  rows their source-line keys tell apart: {plan.told_apart:>7}  <- lines of their own")
        if plan.manual_skipped:
            print(f"  manual cash rows, left alone:      {plan.manual_skipped:>7}")
        print(f"\nrows this would hide:                {len(hide):>7}")
        print(f"  survivors chosen because they carry your work: {plan.kept_for_work:>7}")
        print(f"  survivors that take the parsed name from the hidden copy: {len(rename):>7}")
        if plan.disagreeing:
            print(
                f"\nleft alone — both copies carry your work and disagree on the category: "
                f"{len(plan.disagreeing)} cluster(s)"
            )
            for members in plan.disagreeing[:SAMPLE_ROWS]:
                for m in members:
                    txn = rows[m]
                    print(
                        f"    {txn.booking_date}  {txn.amount:>10.2f}  cat={txn.category_id or '-':<24} "
                        f"{(txn.counterparty_name or '')[:30]}  [{m}]"
                    )
                print("    --")
            print("  Decide these by hand on the duplicates screen; this script will not pick a side.")

        if not hide:
            if plan.same_moment and not same_moment_too:
                print(
                    "\nEvery pair arrived together — one file, or two ids the bank issued — so none\n"
                    "of them looks like a second import: the source listed a payment twice, which\n"
                    "is a real repeat. Nothing hidden. If you have looked at them and disagree,\n"
                    "`--same-moment-too` acts on them as well."
                )
            return 0

        by_year: dict[str, int] = defaultdict(int)
        income = expense = 0.0
        for txn_id in hide:
            txn = rows[txn_id]
            by_year[str(txn.booking_date.year)] += 1
            if txn.amount >= 0:
                income += txn.amount
            else:
                expense += -txn.amount

        print("\nwhat comes off each year:")
        for year in sorted(by_year):
            print(f"    {year}  {by_year[year]:>6}")
        print("\nwhat those rows are inflating today:")
        print(f"    income  {_fmt(income)}")
        print(f"    expense {_fmt(expense)}")

        print(f"\na sample of what would be hidden ({min(SAMPLE_ROWS, len(hide))} of {len(hide)}):")
        sample = sorted(hide, key=lambda i: (rows[i].booking_date, i))[:SAMPLE_ROWS]
        for txn_id in sample:
            txn = rows[txn_id]
            name = (txn.counterparty_name or txn.description or "")[:38]
            print(f"    {txn.booking_date}  {txn.amount:>10.2f}  {name}")

        if rename:
            shown = sorted(rename, key=lambda i: (rows[i].booking_date, i))[:SAMPLE_ROWS]
            print(f"\nnames the survivors would take ({len(shown)} of {len(rename)}):")
            for txn_id in shown:
                before = (rows[txn_id].counterparty_name or "")[:44]
                print(f"    {before:<46} -> {rename[txn_id][:38]}")

        if not apply:
            print(
                "\nDry run — nothing changed. Re-run with --apply to back up the database and\n"
                "hide these; `--undo` afterwards puts back exactly these rows."
            )
            return 0

        if same_moment_too:
            print(
                "\n--same-moment-too: rows that arrived together are included. Those are not a\n"
                "re-import; they are one file, or the bank, listing a payment twice."
            )

        backup = take_repair_backup(get_settings().DATABASE_URL, "dupimport")
        if backup is None:
            print("\nCould not locate the database file to back up — refusing to change anything.")
            return 1
        print(f"\nbackup: {backup}")

        try:
            done = await duplicate_import.apply(session, plan, ledger=ledger, backup=backup)
        except duplicate_import.LoanWouldBeInCredit as exc:
            print(f"\n{exc} Nothing was changed.")
            return 1
        from app.api.v1.endpoints.transactions import _invalidate_duplicate_cache

        _invalidate_duplicate_cache()

        print(f"hidden: {done.hidden}")
        print(f"names cleaned: {done.renamed}")
        print(f"record: {ledger}")
        print("\nNothing was deleted. Every hidden row is still in your history, and")
        print("`--undo` — or the Hidden tab on the duplicates screen — puts it back.")
        return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
