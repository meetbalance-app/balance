"""The pairs the duplicates screen offers: the import's rule, asked of the whole ledger (#1546).

THE IMPORT'S RULE ON THE SCREEN TOO: every import and every sync decides "probably the same
booking" with `same_booking.probable_match_similarity` (#1455): the screen offers what it hides.

WHAT THE SCREEN OFFERS, the sets joined:
  · every pair `probable_match_similarity` accepts between two rows that did not arrive together:
    the pairs an import or a sync would have marked had the rows come in the other order;
  · every pair `same_movement` accepts, as before, so no group the screen offered yesterday leaves
    it without the reader's decision: two rows of one source with the same description to the
    letter, which the import's rule never compares, and a pair a cent or two apart after a pending
    payment was booked (#165);
  · every pair `same_movement`'s name path would accept a day apart (#1830): no IBAN on either
    row, the same counterparty and description, the amounts within the band, booking dates one
    day apart (bank data from the United States and Canada names no IBAN). Offered
    here only: `same_movement` itself, which the repair of a statement imported twice hides by
    and its notice counts by, keeps the one day, so two real equal purchases on two days are
    never hidden without the reader.
It decides and writes nothing; the reader merges, or says the rows are not a duplicate.

ARRIVED TOGETHER is the import's first rule in the ledger's terms. Two synced rows are two ids the
bank issued, and the bank's id is the sync's certain key. Two imported rows of one run
(`import_run_id`, #1041), or, for rows imported before runs were stamped, of one insert moment
(`created_at`, the wall clock of the run that wrote them), are one file listing a payment twice:
the bank saying it happened twice.

HOW IT READS THE LEDGER. The rows the screen may offer (visible, not an own-account transfer, not
kept by the reader as "not a duplicate") are read once and paired in memory: per account, ordered by
amount and split where two neighbours are not `same_amount_minor`, and inside each stretch compared
only within `PROBABLE_WINDOW_DAYS`. Nothing is rounded or bucketed as text;
`probable_match_similarity` makes every decision, the currency included.

IN WHOLE MINOR UNITS (#1849, ADR-0045). Every amount this module compares is a row's `amount_minor`
twin, an integer of its own currency: a stretch is one integer, and the day-apart band is
`within_duplicate_band_minor`, two hundredths of the pair's one currency. So the screen, the merge
guard (`within_duplicate_band_minor` too) and the pairs decide on the same integers.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.transaction import Transaction
from app.services import duplicate_import
from app.services.duplicate_pairs import within_duplicate_band_minor
from app.services.same_booking import (
    ORIGIN_IMPORT,
    ORIGIN_SYNC,
    PROBABLE_WINDOW_DAYS,
    Booking,
    origin_of,
    probable_match_similarity,
    same_amount_minor,
    same_currency,
)

#: The tag "Not a duplicate" leaves on both rows; a row that carries it is never offered again.
REVIEWED_TAG = "duplicate-reviewed"


@dataclass(frozen=True, slots=True)
class Candidate:
    """A row the screen may offer, with what says where it came from."""

    booking: Booking
    account_id: str
    import_run_id: str | None
    created_at: datetime | None

    @classmethod
    def of(cls, row: Any) -> Candidate:
        """A stored transaction, or a result row carrying the same column names."""
        return cls(Booking.of(row), str(row.account_id), row.import_run_id, row.created_at)


def arrived_together(a: Candidate, b: Candidate) -> bool:
    """True for two rows one source delivered at once, which the import's rule never compares."""
    origin_a, origin_b = origin_of(a.booking.key), origin_of(b.booking.key)
    if origin_a == ORIGIN_SYNC and origin_b == ORIGIN_SYNC:
        return True
    if a.import_run_id is not None or b.import_run_id is not None:
        return a.import_run_id == b.import_run_id
    return origin_a == ORIGIN_IMPORT == origin_b and a.created_at == b.created_at


def probable_pairs(rows: Iterable[Candidate]) -> set[tuple[str, str]]:
    """Every pair `probable_match_similarity` accepts between rows that did not arrive together,
    the smaller id first. Pure: the caller hands the rows over, and nothing is written."""
    books: dict[str, list[Candidate]] = defaultdict(list)
    for row in rows:
        books[row.account_id].append(row)
    found: set[tuple[str, str]] = set()
    for book in books.values():
        # By the amount in whole minor units; a row without a twin last, each in a stretch of its own.
        book.sort(key=lambda row: (
            row.booking.amount_minor is None, row.booking.amount_minor or 0,
            row.booking.booking_date, row.booking.key,
        ))
        stretch: list[Candidate] = []
        for row in book:
            if stretch and not same_amount_minor(stretch[-1].booking.amount_minor, row.booking.amount_minor):
                found |= _pairs_within(stretch)
                stretch = []
            stretch.append(row)
        found |= _pairs_within(stretch)
    return found


def _pairs_within(stretch: Sequence[Candidate]) -> set[tuple[str, str]]:
    """The accepted pairs among rows of one amount, each row compared only inside the date window."""
    ordered = sorted(stretch, key=lambda row: (row.booking.booking_date, row.booking.key))
    found: set[tuple[str, str]] = set()
    for index, a in enumerate(ordered):
        for b in ordered[index + 1 :]:
            if (b.booking.booking_date - a.booking.booking_date).days > PROBABLE_WINDOW_DAYS:
                break
            if arrived_together(a, b):
                continue
            # One order for every pair, so the name comparison cannot answer two ways.
            first, second = sorted((a, b), key=lambda row: row.booking.key)
            if probable_match_similarity(first.booking, second.booking) is not None:
                found.add((first.booking.key, second.booking.key))
    return found


def a_day_apart_without_iban(rows: Iterable[Candidate]) -> set[tuple[str, str]]:
    """Every pair of rows that name no IBAN, the same counterparty and the same description, one
    day apart, the amounts within the duplicate band, in one currency (#1830): `same_movement`'s
    name path with the day its IBAN path allows. The smaller id first. Pure, like `probable_pairs`.
    The band is in whole minor units of the pair's currency, on the twins, as `same_movement`'s is.
    """
    groups: dict[tuple[str, str, str], list[Candidate]] = defaultdict(list)
    for row in rows:
        booking = row.booking
        if booking.counterparty_iban is None and booking.counterparty_name and booking.description is not None:
            groups[(row.account_id, booking.counterparty_name, booking.description)].append(row)
    found: set[tuple[str, str]] = set()
    for group in groups.values():
        group.sort(key=lambda row: (row.booking.booking_date, row.booking.key))
        for index, a in enumerate(group):
            for b in group[index + 1 :]:
                gap = (b.booking.booking_date - a.booking.booking_date).days
                if gap > 1:
                    break
                if (
                    gap == 1
                    and same_currency(a.booking.currency, b.booking.currency)
                    and within_duplicate_band_minor(
                        a.booking.amount_minor, b.booking.amount_minor, a.booking.currency
                    )
                ):
                    first, second = sorted((a.booking.key, b.booking.key))
                    found.add((first, second))
    return found


def _reviewed(tags: object) -> bool:
    return isinstance(tags, list) and REVIEWED_TAG in tags


async def _candidates(db: AsyncSession) -> list[Candidate]:
    """The rows the screen may offer: visible, on an account, not an own-account transfer, and not
    kept by the reader as "not a duplicate"."""
    result = await db.execute(
        select(
            Transaction.id,
            Transaction.account_id,
            Transaction.booking_date,
            Transaction.amount,
            Transaction.amount_minor,
            Transaction.currency,
            Transaction.counterparty_name,
            Transaction.counterparty_iban,
            Transaction.description,
            Transaction.tags,
            Transaction.import_run_id,
            Transaction.created_at,
        ).where(
            Transaction.duplicate_of_id.is_(None),
            Transaction.is_internal_transfer.is_(False),
            Transaction.account_id.is_not(None),
        )
    )
    return [Candidate.of(row) for row in result.all() if not _reviewed(row.tags)]


def _newest_day(days: dict[str, date], pair: tuple[str, str]) -> date:
    return max(days.get(pair[0], date.min), days.get(pair[1], date.min))


async def offered_pairs(db: AsyncSession) -> list[tuple[str, str]]:
    """Every pair the duplicates screen offers, each once with the smaller id first.

    Newest first by the later booking date of the two, then by the ids: the screen's order, and a
    fixed one, so a bound the caller puts on the list keeps the same pairs from one run to the next.
    """
    rows = await _candidates(db)
    pairs = (
        probable_pairs(rows) | a_day_apart_without_iban(rows) | set(await duplicate_import.suspect_pairs(db))
    )
    days = {row.booking.key: row.booking.booking_date for row in rows}
    return sorted(pairs, key=lambda pair: (-_newest_day(days, pair).toordinal(), pair))
