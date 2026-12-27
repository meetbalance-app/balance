"""Give rows imported before #849 the re-import key they were never written with.

WHAT THIS IS FOR. Since #849 every imported row carries a key built from the raw source line, so a
statement imported twice inserts nothing the second time however much the parser changed in
between. That key protects a row from the moment it is written — and every row older than it
carries none. Measured on the maintainer's ledger on 10 September 2026: 9,549 rows from statement
imports, **nought** of them keyed. Re-import one of those statements after a parser release and the
whole thing comes in again, which is the defect #794 is about, still live on the rows that were
already there.

The only thing that can fix that is the original file. This script reads it, parses it exactly as
the import would, and instead of inserting anything it matches the parsed lines to the rows the
ledger already holds and writes the key onto them.

WHAT IT WILL NOT DO.

It never inserts. A line in the file with no counterpart in the ledger is reported as a group whose
counts disagree, and nothing happens to it. If you wanted those rows imported, that is the import
dialog's job and it will now recognise the ones already there.

It never overwrites a key. A row that carries one was written by an import that knew its own line;
this is a reconstruction, and a reconstruction does not overwrite a first-hand record.

It changes no other column. Not the name, not the description, not the category, not the amount.
One nullable column on rows that have it empty.

IT REFUSES A GROUP WHOSE COUNTS DISAGREE, and that refusal is the safety of the whole thing. Three
lines in the file against two rows in the ledger is not the same history — a partial import, a row
added by hand, a row already merged away — and there is no honest way to say which two of the three
these are. A key on the WRONG row is worse than no key: the next import then refuses the real line,
which is a silent hole rather than a visible duplicate.

WHY IT MATCHES ON DATE, AMOUNT AND ORDER AND ON NOTHING ELSE. Every other field a row carries is
parser output, and that is the entire reason this key exists. Matching on the counterparty name
would reproduce the defect inside the repair: on the tester's ledger the two parser versions stored
two different names for one line, and a name-based matcher would have failed on 1,519 of 1,520
rows — exactly where it was needed.

WHAT IT DOES NOT FIX, and the residual is named rather than hidden. For a PDF the "raw source
line" is one step from the file: it is `pdftotext -layout` output. A poppler upgrade that moves the
layout moves every PDF hash on that install, and neither this script nor the key itself can see
that happen — the rows keep the keys the old poppler produced, and the next import of the same
statement mints different ones. Nothing here prevents that; the import's second level recognises
such a line as it arrives (#1455), an older pair of that kind is merged on the duplicates screen
(`scripts.undo_duplicate_import` leaves two keyed rows alone, #1964), and this script deliberately
does NOT re-key a row that already carries one, because overwriting a first-hand record on a guess
is how a repair becomes the defect.

Run:  cd backend && uv run python -m scripts.stamp_source_line_hashes <file> --account <id>
      cd backend && uv run python -m scripts.stamp_source_line_hashes <file> --account <id> --apply

The first form shows what it would do and writes nothing. The second takes a database backup first.
Run it once per statement file you still have; anything you no longer have stays unkeyed, and the
name check remains its only defence. Most installs never need this — a ledger imported entirely
since #849 is already keyed, and the run says so.

THE APP DOES THE SAME since #1546 (owner's decision of 25 September 2026: nobody runs a script), at
the foot of the duplicates screen, through `POST /transactions/import/keys/plan` and `.../keys`.
Both doors read the ledger with `source_line.ledger_rows_for_stamp`, decide with `plan_stamp` and
write with `write_stamp`, so the two cannot key the same file differently.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

from app.core.config import get_settings
from app.core.database import AsyncSessionLocal
from app.models.account import Account
from app.services.bank_statement_import import build_bank_import_preflight
from app.services.source_line import (
    STAMP_ALREADY_KEYED,
    STAMP_COUNT_DIFFERS,
    STAMP_MATCHED,
    StampVerdict,
    key_amount_text,
    ledger_rows_for_stamp,
    plan_stamp,
    write_stamp,
)
from scripts._repair_backup import take_repair_backup


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="stamp_source_line_hashes",
        description="Give rows imported before the re-import key existed the key their own line "
        "would have produced.",
    )
    parser.add_argument("file", type=Path, help="The statement file, as it was imported.")
    parser.add_argument(
        "--account",
        required=True,
        help="The account these rows belong to. Required: the key is scoped to one account, and "
        "guessing it from the file is what the import dialog does with a person watching.",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Write the keys. Without it the run reports and changes nothing.",
    )
    return parser.parse_args(argv)


def _report(verdicts: list[StampVerdict]) -> tuple[int, int, int]:
    matched = [v for v in verdicts if v.outcome == STAMP_MATCHED]
    differs = [v for v in verdicts if v.outcome == STAMP_COUNT_DIFFERS]
    keyed = [v for v in verdicts if v.outcome == STAMP_ALREADY_KEYED]
    rows = sum(len(v.pairs) for v in matched)

    print(f"groups in the file        : {len(verdicts)}")
    print(f"  would take a key        : {len(matched)}  ({rows} row(s))")
    print(f"  already keyed, untouched: {len(keyed)}")
    print(f"  counts disagree, skipped: {len(differs)}")

    if differs:
        # NAMED, NOT SUMMARISED. A count of refusals tells the operator nothing they can act on;
        # the day and the amount are what let them open the ledger and look. No name, no
        # description, no counterparty: this prints where and how many, never what.
        print("\nSkipped — the file and the ledger hold different numbers of rows here:")
        for verdict in differs[:40]:
            print(
                f"    {verdict.booking_date}  {key_amount_text(verdict.amount):>12}"
                f"   file {verdict.in_file}  ledger {verdict.in_ledger}"
            )
        if len(differs) > 40:
            print(f"    … and {len(differs) - 40} more")
    return rows, len(differs), len(keyed)


async def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    if not args.file.exists():
        print(f"not found: {args.file}", file=sys.stderr)
        return 2

    file_bytes = args.file.read_bytes()

    async with AsyncSessionLocal() as session:
        account = await session.get(Account, args.account)
        if account is None:
            print(f"no such account: {args.account}", file=sys.stderr)
            return 2

        try:
            preflight = await build_bank_import_preflight(
                session,
                file_bytes,
                target_account_id=args.account,
                filename=args.file.name,
            )
        except ValueError as exc:
            print(f"could not read the statement: {exc}", file=sys.stderr)
            return 2

        parsed = [
            (tx.source.key_date or tx.source.booking_date, tx.source.amount, tx.source.raw_line)
            for tx in preflight.transactions
        ]
        if not parsed:
            print("the file parsed to no transactions at all — nothing to stamp.")
            return 0

        # The same read and the same write the duplicates screen uses (#1546): one rule, two doors.
        existing = await ledger_rows_for_stamp(session, args.account)

        print(f"file       : {args.file.name}")
        print(f"account    : {account.name} ({args.account})")
        print(f"lines read : {len(parsed)}")
        print(f"rows on the account: {len(existing)}\n")

        verdicts = plan_stamp(account_id=args.account, parsed=parsed, existing=existing)
        rows, differs, _keyed = _report(verdicts)

        if not args.apply:
            print("\nNothing was written. Re-run with --apply to write the keys above.")
            return 0
        if rows == 0:
            print("\nNothing to write.")
            return 0

        backup = take_repair_backup(get_settings().DATABASE_URL, "stamphash")
        print(f"\nbackup: {backup}")

        # A row that gained a key between the plan and the write keeps it — the same refusal the
        # rule makes, held once more at the moment of writing (`write_stamp`).
        written = await write_stamp(session, verdicts)
        await session.commit()

        print(f"keys written: {written}")
        if differs:
            print(f"groups left alone: {differs} — they are listed above and nothing changed there.")
        print("\nNo row was inserted, renamed or moved. One empty column was filled.")
        return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
