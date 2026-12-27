"""The key a re-import cannot dodge: the source line as it came from the file.

WHY THIS EXISTS (#794): a duplicate defence that reads fields the PARSER produces is dodged by a
parser release between two imports of the same statement, while the line in the file stays the same.

So the key is built from what the parser does not touch: the account, the booking date, the
amount as a two-decimal string (how the existing ids already format it — a key, not arithmetic,
ADR-0003 untouched), and the raw source line with whitespace runs collapsed. What "raw source
line" means per route:

  PDF / text statement   the transaction block as extracted — its start line and detail lines —
                         from the text layer. One step from the file (it is pdftotext output),
                         and named as such: a poppler upgrade that moves the layout moves the hash.
  ING CSV, generic CSV   every cell of the row, joined — before any header mapping, so a mapping
                         change cannot move it.
  MT940                  the statement's own fields for the entry, joined.
  CAMT.053               NtryRef when the bank issued one, otherwise the entry element's XML.
  OFX / QFX              FITID when the bank issued one, otherwise the entry's own fields.

A file that lists the same line twice — one statement, two identical direct debits — must stay two
rows, so the n-th identical line in one parse gets ``#n`` in its input. Re-importing the
same file reproduces the same n-th hashes and is refused; a different export of the same period
that carries the line once matches ``#1`` and is refused too, which is the point.

``already_imported_hashes`` answers "which of these has the ledger seen", and the unique index on
``(account_id, source_line_hash)`` makes the answer a constraint rather than a hope.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import to_float_for_unconverted
from app.models.import_run import ImportRun
from app.models.transaction import Transaction

#: Cells and fields are joined on a separator no bank export contains, so two rows that differ
#: only in where a cell boundary falls do not hash alike.
_FIELD_SEPARATOR = "\x1f"
#: Bound-variable chunk for the IN() lookup, well under SQLite's limit.
_LOOKUP_CHUNK = 500


def normalize_source_line(raw: str) -> str:
    """Whitespace runs collapsed to one space, ends trimmed — nothing else."""
    return " ".join((raw or "").split())


def key_amount_text(amount: Decimal) -> str:
    """A file row's amount as every key and id an import makes of it writes it: its float's two
    decimals (#1852). The exact rounding reads "1.015" as 1.02 where the float's reads 1.01, which
    would key a re-imported line apart from the row it was imported as."""
    return f"{to_float_for_unconverted(amount):.2f}"


def source_line_hashes(
    account_id: str, rows: Iterable[tuple[date, Decimal, str]]
) -> list[str | None]:
    """One hash per (booking_date, amount, raw source line), in order; None where no line came."""
    seen: dict[str, int] = {}
    out: list[str | None] = []
    for booking_date, amount, raw in rows:
        line = normalize_source_line(raw)
        if not line:
            out.append(None)
            continue
        base = f"{account_id}|{booking_date.isoformat()}|{key_amount_text(amount)}|{line}"
        nth = seen.get(base, 0) + 1
        seen[base] = nth
        out.append(hashlib.sha256(f"{base}|#{nth}".encode()).hexdigest())
    return out


class SourceLineKeyer:
    """The same keys as ``source_line_hashes``, handed out one row at a time while a file is parsed.

    For the routes that build their ``Transaction`` rows inside the parse loop (CSV, MT940, CAMT):
    one keyer per file keeps the n-th-identical-line count, so the loop can set the hash on each
    row as it goes without collecting the rows first.
    """

    def __init__(self, account_id: str) -> None:
        self._account_id = account_id
        self._seen: dict[str, int] = {}

    def key(self, booking_date: date, amount: Decimal, raw: str) -> str | None:
        line = normalize_source_line(raw)
        if not line:
            return None
        base = f"{self._account_id}|{booking_date.isoformat()}|{key_amount_text(amount)}|{line}"
        nth = self._seen.get(base, 0) + 1
        self._seen[base] = nth
        return hashlib.sha256(f"{base}|#{nth}".encode()).hexdigest()


def csv_row_source(cells: Sequence[str]) -> str:
    """A CSV row's raw content: every cell, before any header mapping."""
    return _FIELD_SEPARATOR.join(cells)


def mt940_entry_source(data: Mapping[str, object]) -> str:
    """The fields the MT940 library hands over for one entry, joined in a fixed order."""
    keys = (
        "date",
        "entry_date",
        "amount",
        "funds_code",
        "id",
        "customer_reference",
        "bank_reference",
        "transaction_details",
        "extra_details",
    )
    return _FIELD_SEPARATOR.join(str(data.get(k) or "") for k in keys)


def camt_entry_source(ntry_ref: str, element_xml: str) -> str:
    """The bank's own entry reference when it issued one, otherwise the entry's XML."""
    return ntry_ref.strip() or element_xml


def ofx_entry_source(fitid: str, fields: Sequence[str]) -> str:
    """The bank's own id for an OFX entry (`FITID`) when it issued one, otherwise its fields."""
    return f"FITID:{fitid.strip()}" if fitid.strip() else _FIELD_SEPARATOR.join(fields)


async def already_imported_hashes(
    db: AsyncSession, account_id: str, hashes: Sequence[str]
) -> set[str]:
    """Of these hashes, the ones a row on this account already carries."""
    found: set[str] = set()
    for i in range(0, len(hashes), _LOOKUP_CHUNK):
        chunk = list(hashes[i : i + _LOOKUP_CHUNK])
        result = await db.execute(
            select(Transaction.source_line_hash).where(
                Transaction.account_id == account_id,
                Transaction.source_line_hash.in_(chunk),
            )
        )
        found.update(str(r[0]) for r in result.all())
    return found


async def drop_already_imported(
    db: AsyncSession, account_id: str, rows: Sequence[Transaction]
) -> tuple[list[Transaction], int]:
    """(the rows this account has not seen, how many it had) — the one-step routes' gate.

    A row without a key is never dropped here: it has nothing to be recognised by, and the id
    check that precedes this call is all it gets.
    """
    keys = [r.source_line_hash for r in rows if r.source_line_hash is not None]
    known = await already_imported_hashes(db, account_id, keys) if keys else set()
    kept = [r for r in rows if r.source_line_hash is None or r.source_line_hash not in known]
    return kept, len(rows) - len(kept)


async def hashes_an_undo_hid(
    db: AsyncSession, account_id: str, hashes: Sequence[str]
) -> set[str]:
    """Of these hashes, the ones carried by a row an UNDONE import hid as its own survivor (#1455).

    The key is unique per account, so such a line is in the table and nowhere in the ledger the
    reader sees: the import that wrote it was taken back. It is not "already imported"; importing
    the file again is how the reader brings it back, and the commit restores it.
    """
    found: set[str] = set()
    for i in range(0, len(hashes), _LOOKUP_CHUNK):
        chunk = list(hashes[i : i + _LOOKUP_CHUNK])
        result = await db.execute(
            select(Transaction.source_line_hash)
            .join(ImportRun, ImportRun.id == Transaction.import_run_id)
            .where(
                Transaction.account_id == account_id,
                Transaction.source_line_hash.in_(chunk),
                Transaction.duplicate_of_id == Transaction.id,
                ImportRun.undone_at.is_not(None),
            )
        )
        found.update(str(r[0]) for r in result.all())
    return found


#: What a stamping run decided about one (date, amount) group of rows.
#:
#: `matched` is the only outcome that writes anything. The other two are counted and named rather
#: than guessed at, because the alternative is putting a key on a row it did not come from — and
#: a wrong key is worse than no key: it makes the ledger REFUSE the real line on the next import.
STAMP_MATCHED = "matched"
STAMP_COUNT_DIFFERS = "count-differs"
STAMP_ALREADY_KEYED = "already-keyed"


@dataclass(frozen=True)
class StampVerdict:
    """One (booking_date, amount) group, and what the run decided about it."""

    booking_date: date
    amount: Decimal
    outcome: str
    in_file: int
    in_ledger: int
    #: (transaction id, the key it would get) for a matched group; empty for the other outcomes.
    pairs: tuple[tuple[str, str], ...] = ()


def plan_stamp(
    *,
    account_id: str,
    parsed: Sequence[tuple[date, Decimal, str]],
    existing: Sequence[tuple[str, date, float, str | None]],
) -> list[StampVerdict]:
    """Which existing rows would take which key, for a statement that was imported before #849.

    THE PROBLEM THIS SOLVES, AND ITS LIMIT. The key protects a row from the moment it is written;
    every row imported before it existed carries none, so a re-import of any old statement still
    duplicates — the very case #794 is about — and only the original file, read again and matched to
    what is already there, can fix that.

    THE MATCH IS (ACCOUNT, DATE, AMOUNT, ORDER WITHIN THAT GROUP) and deliberately nothing else.
    Every other field a row carries — the name, the description, the id — is parser output, which
    is the whole reason this key exists; matching on any of them would reproduce the defect inside
    the repair. Date and amount survive every parser version, and within one (date, amount) group
    the n-th line of the file is the n-th row in the ledger because that is the order the import
    inserted them in.

    A GROUP WHOSE COUNTS DISAGREE IS NOT STAMPED. Three lines in the file against two rows in the
    ledger means the file and the ledger are not the same history — a partial import, a hand-added
    row, a row already merged away — and there is no honest way to say which of the three the two
    are. It is counted and named. That refusal is the safety of the whole thing: a key on the wrong
    row makes the next import refuse the REAL line, which is a silent hole rather than a duplicate.

    A ROW THAT ALREADY CARRIES A KEY IS LEFT ALONE, whatever the file says. It was written by an
    import that knew its own line; this run is reconstructing, and a reconstruction does not
    overwrite a first-hand record. Nor is a line keyed whose key a row on another day carries
    (#2101): an import since #1962 books a row on its booking day under the value date's key.

    IT DECIDES AND WRITES NOTHING. The caller applies the verdicts, so the rule can be measured
    over a table of cases rather than through a database and a file.
    """
    by_group: dict[tuple[str, str], list[tuple[date, Decimal, str]]] = {}
    for booking_date, amount, raw in parsed:
        by_group.setdefault((booking_date.isoformat(), key_amount_text(amount)), []).append(
            (booking_date, amount, raw)
        )

    ledger: dict[tuple[str, str], list[tuple[str, str | None]]] = {}
    for txn_id, booking_date, stored, existing_key in existing:
        ledger.setdefault((booking_date.isoformat(), f"{stored:.2f}"), []).append(
            (txn_id, existing_key)
        )

    known = {existing_key for *_row, existing_key in existing if existing_key is not None}

    verdicts: list[StampVerdict] = []
    for group, file_rows in sorted(by_group.items()):
        rows = ledger.get(group, [])
        booking_date, amount = file_rows[0][0], file_rows[0][1]
        keys = source_line_hashes(account_id, file_rows)
        if any(key is not None for _id, key in rows) or not known.isdisjoint(keys):
            verdicts.append(
                StampVerdict(booking_date, amount, STAMP_ALREADY_KEYED, len(file_rows), len(rows))
            )
            continue
        if len(rows) != len(file_rows):
            verdicts.append(
                StampVerdict(booking_date, amount, STAMP_COUNT_DIFFERS, len(file_rows), len(rows))
            )
            continue
        if any(key is None for key in keys):
            # A line the parser could not hand over raw is a line this run cannot key. It is not a
            # disagreement, but it is not a match either, so it goes in the same visible bucket.
            verdicts.append(
                StampVerdict(booking_date, amount, STAMP_COUNT_DIFFERS, len(file_rows), len(rows))
            )
            continue
        verdicts.append(
            StampVerdict(
                booking_date,
                amount,
                STAMP_MATCHED,
                len(file_rows),
                len(rows),
                tuple((txn_id, str(key)) for (txn_id, _), key in zip(rows, keys, strict=True)),
            )
        )
    return verdicts


async def ledger_rows_for_stamp(
    db: AsyncSession, account_id: str
) -> list[tuple[str, date, float, str | None]]:
    """What `plan_stamp` matches a file against: every row the account holds, hidden ones included,
    as (id, booking date, amount, key). One read for the script and the duplicates screen (#1546)."""
    result = await db.execute(
        select(
            Transaction.id,
            Transaction.booking_date,
            Transaction.amount,
            Transaction.source_line_hash,
        ).where(Transaction.account_id == account_id)
    )
    return [(str(r.id), r.booking_date, float(r.amount), r.source_line_hash) for r in result.all()]


async def write_stamp(db: AsyncSession, verdicts: Sequence[StampVerdict]) -> int:
    """Write the keys the matched groups carry; the caller commits. Returns how many were written.

    Only `source_line_hash`, only where it is empty: nothing is inserted, no key is overwritten and
    no other column is touched. A row that gained a key between the plan and the write keeps it, the
    rule's refusal held once more at the moment of writing.
    """
    pairs = [pair for verdict in verdicts for pair in verdict.pairs]
    ids = [txn_id for txn_id, _key in pairs]
    by_id: dict[str, Transaction] = {}
    for i in range(0, len(ids), _LOOKUP_CHUNK):
        result = await db.execute(
            select(Transaction).where(Transaction.id.in_(ids[i : i + _LOOKUP_CHUNK]))
        )
        by_id.update((str(txn.id), txn) for txn in result.scalars().all())
    written = 0
    for txn_id, key in pairs:
        txn = by_id.get(txn_id)
        if txn is None or txn.source_line_hash is not None:
            continue
        txn.source_line_hash = key
        written += 1
    return written
