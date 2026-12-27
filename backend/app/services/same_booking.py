"""One booking, one row, whichever source brought it: the check every import and every sync runs (#1455).

THE OWNER'S RULE, 24 September 2026: an import never produces a duplicate. The same file imported
twice was already refused (the source-line key of #794 and the bank's own id are keys a second
copy from the same source cannot dodge), but the same booking from a SECOND source was not: a
statement after a sync, a sync after a statement, a CSV and then the CAMT.053 of the same month, a
month's PDF and then the quarter's. Their keys differ by construction, and all that stood between
them and the ledger was a tick in the import dialog: advice the server never checked again, and on
the sync side not even that.

TWO LEVELS, and this module is the second.

  · CERTAINLY THE SAME: the source's own key, a statement line's hash or the bank's id. The caller
    skips it, as it always has.
  · PROBABLY THE SAME: another source, the same account, the amount to the cent in the same
    currency, a booking date within `PROBABLE_WINDOW_DAYS`, the same counterparty. The owner's
    decision of the same day: such a row is written and MARKED, reversibly, as a duplicate of the
    row that was there (`duplicate_of_id`, ADR-0013), and the caller says how many; it is never
    asked about row by row. `unmerge` puts one back.

A REAL REPEAT STAYS TWO ROWS. Two coffees of EUR 2.50 at one bakery on one day are two payments,
and these rules exist so that they survive every source:

  1. Rows that arrive together are never compared with each other: one statement or one sync that
     lists a payment twice is the bank saying it happened twice. Nor is an arrival compared with
     the ledger row that one of its own file's lines already stands for by its key.
  2. One to one: a row already in the ledger is taken by at most one arrival, in the fullest
     pairing (#1577): as many pairs as the window allows, and of those the one whose days lie
     closest together in total. A row a synced booking already points at stays taken for every
     later sync, so a second payment alike in a later sync finds nothing to match.
  3. Never outside the days the arriving source covers: a row dated before a file's first booking
     or after its last is not one of its lines, so the 31st of one month's statement is never "the
     same" as the 1st of the next.

The bank adds a case of its own: a row it has not booked yet (`status` `PDNG`, or `HOLD` for an
amount on hold) that it later books under a new id, often for another amount, or drops. Once the
bank no longer lists such a row inside the window it was asked about, the row is hidden, in
whichever sync that happens (#1606): behind the booking that replaces it when one matches (a tip or
a card payment abroad moves the amount a little), else as its own survivor, because a hold the bank
released or a reservation it booked for far less moved no money. A pending row the bank still lists
is a payment of its own; a payment it did not carry out (`RJCT`, `CNCL`) is never written; and a row
the sync hid stands again when the bank lists it again. The booking takes over what the reader put
on the pending row, and what the pending row moved on a hand-kept account, so one payment moves that
balance once (#1566); a row hidden on its own gives that move back, and takes it again when it
stands again; and a booking this check then marks as a statement row's copy hands the reader's work
on to that row, and its move with the transfer mark, else gives the move back as a merge does.

WHAT IT DOES NOT SEE, said rather than hidden: a pair whose counterparty neither side names (no IBAN
on both, no name or description on either) is not matched and stays two rows for the duplicates
screen to offer, and so does a booking one source dated outside the window.

EXACT AMOUNTS (#1849, ADR-0045). Every amount this check compares is a whole number of minor units
of the row's currency: a stored row's `amount_minor` twin, which #1847's triggers write, and for a
statement line not written yet the twin its float will get (`Booking.amount_minor`). "The same
amount" is the same integer (`same_amount_minor`), the pairing's lookup key is that integer, and
the drift and the duplicate band a booking may differ from its pending row by are integers too. The
tolerances that are not money stay, named as what they are: the drift share (a fifth of the pending
amount), the windows (days) and the name similarity. `Booking.amount` stays for the callers not
converted yet (#1852). `test_same_booking_parity.py` holds the exact decisions to the float ones
they replaced.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from difflib import SequenceMatcher
from typing import Any

from sqlalchemy import ColumnElement, String, cast, func, not_, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import decimal_from_json, round_money, to_minor
from app.core.timezone import today_local
from app.models.transaction import Transaction
from app.models.transaction_attachment import TransactionAttachment
from app.services.category_memory import normalize_name
from app.services.duplicate_pairs import within_duplicate_band_minor
from app.services.transfer_matcher import (
    hand_over_move,
    reverse_manual_balance,
    reverse_pot_move,
    sync_would_lift_a_loan,
)

#: Days either side a booking may sit from the row it probably is. The window the import dialog's
#: duplicate flag has always used, and now the one number the flag and the server both read.
PROBABLE_WINDOW_DAYS = 2
#: How far a booking may sit from the pending row it replaces: a card payment made on a Friday is
#: booked on the Monday, and a bank holiday adds a day.
PENDING_WINDOW_DAYS = 5
#: How far a booking's amount may drift from the pending row it replaces, as a share of the pending
#: amount (#1606): a tip, a card payment abroad booked at that day's rate. A reservation booked for
#: far less, such as a fuel station's, is not replaced but hidden on its own: the same money counts.
PENDING_DRIFT_SHARE = 0.2
#: How far back the sync reaches for a row the bank has not booked (#1606). A card authorisation
#: holds for about a month, and ninety days is what a bank shows without a fresh consent
#: (`enable_banking.py` narrows a refused window to it).
UNBOOKED_REACH_DAYS = 89
#: Two spellings of one counterparty: the dialog's similarity floor since it existed.
NAME_SIMILARITY_THRESHOLD = 0.74
#: Enable Banking's statuses for a booking the bank has not booked yet (ISO 20022): pending, and an
#: amount on hold, such as a hotel's or a fuel station's reservation (#1606).
PENDING_STATUSES = frozenset({"PDNG", "HOLD"})
#: The statuses of a payment the bank did not carry out, rejected or cancelled (#1606): never a
#: transaction, so the sync does not write one.
REFUSED_STATUSES = frozenset({"RJCT", "CNCL"})
#: What the sync notes on a row it hid itself (#1606), under the context it writes on every
#: payload: `SETTLED` behind the booking that replaced it, `LAPSED` as its own survivor.
HIDDEN_BY_SYNC_KEY = "hidden_by_sync"
SETTLED = "settled"
LAPSED = "lapsed"

ORIGIN_SYNC = "sync"
ORIGIN_IMPORT = "import"
ORIGIN_MANUAL = "manual"

#: Bound-variable chunk for an IN() lookup, well under SQLite's limit.
_LOOKUP_CHUNK = 500
#: The key `sync_service` writes its own context under, on every stored payload.
_SYNC_CONTEXT = "_balance_sync_context"
#: A name's unlikeness in whole thousandths: the pairing adds costs, and whole numbers add exactly.
_UNLIKENESS_STEPS = 1000


def origin_of(txn_id: str) -> str:
    """Where a row came from, read off its id: the prefixes every writer has always used."""
    if txn_id.startswith("imp_"):
        return ORIGIN_IMPORT
    if txn_id.startswith("manual_"):
        return ORIGIN_MANUAL
    return ORIGIN_SYNC


def _status(raw_payload: object) -> str:
    return str(raw_payload.get("status") or "").upper() if isinstance(raw_payload, dict) else ""


def is_pending(raw_payload: object) -> bool:
    """True for a synced row the bank listed as not booked yet: pending, or an amount on hold."""
    return _status(raw_payload) in PENDING_STATUSES


def is_refused(raw_payload: object) -> bool:
    """True for a row the bank lists as a payment it did not carry out: rejected or cancelled."""
    return _status(raw_payload) in REFUSED_STATUSES


def _hidden_by_sync(raw_payload: object) -> bool:
    """True for a row whose payload says the sync hid it itself (#1606)."""
    context = raw_payload.get(_SYNC_CONTEXT) if isinstance(raw_payload, dict) else None
    return isinstance(context, dict) and HIDDEN_BY_SYNC_KEY in context


def _status_among(statuses: Iterable[str]) -> ColumnElement[bool]:
    """A coarse filter on the stored payload's text; `is_pending` and `is_refused` make it exact."""
    text = cast(Transaction.raw_payload, String)
    return or_(*(text.like(f'%"{status}"%') for status in sorted(statuses)))


async def bring_back_if_hidden_by_sync(db: AsyncSession, row: Transaction) -> str | None:
    """A row the sync hid because the bank had stopped listing it, listed again: it was not gone, so
    it stands again (#1606). A row the reader hid or merged carries no such note and stays hidden.

    What it moved on a hand-kept account comes back with it (#1566), and while that would take a
    hand-kept loan above zero it stays hidden (#1952): the note it keeps is returned, for the next
    run to ask again. A row hidden behind its booking handed its move over, so it moves nothing."""
    payload = row.raw_payload
    if not isinstance(payload, dict) or row.duplicate_of_id is None or not _hidden_by_sync(payload):
        return None
    if await sync_would_lift_a_loan(db, row, sign=1):
        return str(payload[_SYNC_CONTEXT][HIDDEN_BY_SYNC_KEY])
    context = {
        key: value for key, value in payload[_SYNC_CONTEXT].items() if key != HIDDEN_BY_SYNC_KEY
    }
    row.duplicate_of_id = None
    row.raw_payload = {**payload, _SYNC_CONTEXT: context}
    await reverse_manual_balance(db, row, sign=1)
    return None


def _hide_by_sync(row: Transaction, survivor_id: str, how: str) -> None:
    """Hide a row behind `survivor_id` and say on its payload that the sync did it (#1606)."""
    payload = row.raw_payload if isinstance(row.raw_payload, dict) else {}
    context = payload.get(_SYNC_CONTEXT)
    row.duplicate_of_id = survivor_id
    row.raw_payload = {
        **payload,
        _SYNC_CONTEXT: {**(context if isinstance(context, dict) else {}), HIDDEN_BY_SYNC_KEY: how},
    }


@dataclass(frozen=True, slots=True)
class Booking:
    """What the check reads of a row: a stored transaction, or a statement line not written yet.

    `amount_minor` is what the check compares (#1849): the amount in whole minor units of
    `currency`. `Booking.of` gives a stored row's twin; a line not written yet leaves it out and gets
    the twin its float will be stored with (`_minor_of_line`). None where there is none: a float
    that is no finite number. `amount` stays for the callers not converted yet."""

    key: str
    booking_date: date
    amount: float
    currency: str | None
    counterparty_name: str | None
    counterparty_iban: str | None
    description: str | None
    amount_minor: int | None = None

    def __post_init__(self) -> None:
        if self.amount_minor is None:
            object.__setattr__(self, "amount_minor", _minor_of_line(self))

    @classmethod
    def of(cls, row: Any) -> Booking:
        """A stored transaction, or a result row carrying the same column names, `amount_minor`
        among them."""
        return cls(
            key=str(row.id),
            booking_date=row.booking_date,
            amount=float(row.amount),
            currency=row.currency,
            counterparty_name=row.counterparty_name,
            counterparty_iban=row.counterparty_iban,
            description=row.description,
            amount_minor=row.amount_minor,
        )


def _minor_of_line(line: Booking) -> int | None:
    """A statement line's amount in whole minor units of its currency, as the row it becomes will
    hold it: the shortest decimal that reads back as its float, to the minor unit, a half away from
    zero, the twin #1847's triggers write for any amount a statement writes. An amount on its
    currency's grid, as every amount in the ledger measured for #1811 is, is read exactly and
    rounds nothing. None for a float that is no finite number, and for a currency that is no ISO
    4217 code: no other row's amount is the same as that.
    """
    try:
        return to_minor(round_money(decimal_from_json(line.amount), _code(line.currency)))
    except (TypeError, ValueError):
        return None


def span_of(days: Iterable[date]) -> tuple[date, date] | None:
    """The first and last day a source covers; None for a source without rows."""
    listed = list(days)
    return (min(listed), max(listed)) if listed else None


def _code(currency: str | None) -> str:
    """A row's currency as one code: upper-cased, and the euro where a row names none."""
    return (currency or "EUR").strip().upper()


def same_currency(a: str | None, b: str | None) -> bool:
    """One currency: the same figure in two currencies is not the same money (#1344)."""
    return _code(a) == _code(b)


def same_amount_minor(a: int | None, b: int | None) -> bool:
    """The same amount to the minor unit (#1849): two amounts of one currency in whole minor units,
    the same integer. A twin no trigger could write (None) is no amount, the same as none."""
    return a is not None and a == b


def _iban(value: str | None) -> str | None:
    if not value:
        return None
    return "".join(value.split()).upper() or None


def _letters_and_digits(value: str | None) -> str:
    return "".join(ch for ch in (value or "").lower() if ch.isalnum())


def counterparty_similarity(a: Booking, b: Booking) -> float:
    """How alike two rows' counterparties are, from 0 to 1.

    Both IBANs known: the IBAN decides, because a name is how a source spells a party and the IBAN
    is the party. Otherwise the name (the description where a source has none), reduced to its
    letters and digits. One inside the other is one party written at two lengths, such as a sync's
    "Albert Heijn 1234" beside a statement's "ALBERT HEIJN 1234 AMSTERDAM NLD", which the ratio
    alone puts under the floor; the rest is the ratio the dialog has always used.

    A name of fewer than four letters and digits (KFC, H&M, BP) is a party too (#2825, IMP-6):
    category memory's key floor does not apply here. Such a name is only read whole: the same, or
    the other's leading whole word or words ("CVS" beside "CVS/PHARMACY #1234", "HM" beside
    "H&M HENNES"), never the start of a longer word ("NS" is not "NSPYRE BV"); a single letter only
    the same.
    """
    iban_a, iban_b = _iban(a.counterparty_iban), _iban(b.counterparty_iban)
    if iban_a and iban_b:
        return 1.0 if iban_a == iban_b else 0.0
    name_a = _letters_and_digits(a.counterparty_name or a.description)
    name_b = _letters_and_digits(b.counterparty_name or b.description)
    if not name_a or not name_b:
        return 0.0
    (short, _), (other, other_raw) = sorted(
        ((name_a, a.counterparty_name or a.description), (name_b, b.counterparty_name or b.description)),
        key=lambda pair: len(pair[0]),
    )
    if normalize_name(short) is None:
        if short == other:
            return 1.0
        if len(short) == 1:
            return 0.0
        leading = ""
        for word in re.findall(r"[^\W_]+", (other_raw or "").lower()):
            leading += word
            if len(leading) >= len(short):
                break
        return 1.0 if leading == short else 0.0
    if name_a in name_b or name_b in name_a:
        return 1.0
    return SequenceMatcher(None, name_a, name_b).ratio()


def probable_match_similarity(
    arrival: Booking, candidate: Booking, *, window_days: int = PROBABLE_WINDOW_DAYS
) -> float | None:
    """The counterparty similarity when `candidate` is probably the booking `arrival` is; else None."""
    if not same_currency(arrival.currency, candidate.currency):
        return None
    if not same_amount_minor(arrival.amount_minor, candidate.amount_minor):
        return None
    if abs((arrival.booking_date - candidate.booking_date).days) > window_days:
        return None
    similarity = counterparty_similarity(arrival, candidate)
    return similarity if similarity >= NAME_SIMILARITY_THRESHOLD else None


def _bucket(booking: Booking) -> tuple[str, int | None]:
    """Currency and amount in whole minor units: the lookup key `probable_match_similarity` accepts
    no pair across, so pairing reads one bucket rather than every row (#1849)."""
    return (_code(booking.currency), booking.amount_minor)


def pair_arrivals(arrivals: Sequence[Booking], candidates: Sequence[Booking]) -> dict[str, Booking]:
    """{arrival key: the row it probably is}: one to one, in the FULLEST pairing (rule 2, #1577).

    As many pairs as the window allows; of those, the smallest total distance in days; a likelier
    name breaks a tie. Nearest-first was not that: arrivals of 13 and 14 May against rows of 11 and
    13 May paired 13 with 13 and left the 14th over, where 13 with 11 and 14 with 13 both fit.

    Pure: the caller hands over only candidates inside the days the source covers (rule 3) and
    none a line of the source already stands for (rule 1); this decides and writes nothing. Each
    arrival meets only the candidates of its own currency and amount, never every row.
    """
    by_bucket: dict[tuple[str, int | None], list[Booking]] = {}
    for candidate in candidates:
        by_bucket.setdefault(_bucket(candidate), []).append(candidate)
    arriving: dict[tuple[str, int | None], list[Booking]] = {}
    for arrival in arrivals:
        bucket = _bucket(arrival)
        if bucket in by_bucket:
            arriving.setdefault(bucket, []).append(arrival)
    by_key = {candidate.key: candidate for candidate in candidates}
    matched: dict[str, Booking] = {}
    for bucket, bucket_arrivals in arriving.items():
        # A day outweighs every name in the bucket together, so the days decide and a name only
        # breaks a tie. The unlikeness is a ratio in whole thousandths, not money.
        day = _UNLIKENESS_STEPS * len(bucket_arrivals) + 1
        options: dict[str, list[tuple[int, str]]] = {}
        for arrival in bucket_arrivals:
            for candidate in by_bucket[bucket]:
                similarity = probable_match_similarity(arrival, candidate)
                if similarity is not None:
                    gap = abs((arrival.booking_date - candidate.booking_date).days)
                    unlikeness = round((1.0 - similarity) * _UNLIKENESS_STEPS)
                    options.setdefault(arrival.key, []).append((gap * day + unlikeness, candidate.key))
        for arrival_key, candidate_key in _fullest_pairing(options).items():
            matched[arrival_key] = by_key[candidate_key]
    return matched


def _fullest_pairing(options: dict[str, list[tuple[int, str]]]) -> dict[str, str]:
    """{arrival: candidate}: the most pairs `options` allows and, of those, the lowest total cost.

    `options` holds each arrival's (cost, candidate). Successive shortest augmenting paths: every
    round adds one pair along the cheapest path from an unpaired arrival to an unpaired candidate,
    handing earlier arrivals another candidate on the way where that is cheaper, so after each
    round the pairs cost the least that many pairs can; the rounds end when no pair can be added.
    Handing a candidate back earns its cost, so a step can be negative and the distances are
    found Bellman-Ford's way; the pairs held never form a cycle of negative cost, so it ends.
    """
    cost_of = {
        (arrival, candidate): cost for arrival, pairs in options.items() for cost, candidate in pairs
    }
    pair_of: dict[str, str] = {}
    holder_of: dict[str, str] = {}
    while True:
        reach = {arrival: 0 for arrival in options if arrival not in pair_of}
        reach_candidate: dict[str, int] = {}
        came_from: dict[str, str] = {}
        frontier = list(reach)
        while frontier:
            moved: list[str] = []
            for arrival in frontier:
                for cost, candidate in options[arrival]:
                    if pair_of.get(arrival) == candidate:
                        continue
                    distance = reach[arrival] + cost
                    known = reach_candidate.get(candidate)
                    if known is not None and known <= distance:
                        continue
                    reach_candidate[candidate] = distance
                    came_from[candidate] = arrival
                    holder = holder_of.get(candidate)
                    if holder is not None:
                        onward = distance - cost_of[(holder, candidate)]
                        if holder not in reach or onward < reach[holder]:
                            reach[holder] = onward
                            moved.append(holder)
            frontier = moved
        open_ends = sorted(candidate for candidate in reach_candidate if candidate not in holder_of)
        if not open_ends:
            return pair_of
        candidate = min(open_ends, key=reach_candidate.__getitem__)
        while True:
            arrival = came_from[candidate]
            previous = pair_of.get(arrival)
            pair_of[arrival] = candidate
            holder_of[candidate] = arrival
            if previous is None:
                break
            candidate = previous


_BOOKING_COLUMNS = (
    Transaction.id,
    Transaction.booking_date,
    Transaction.amount,
    Transaction.amount_minor,
    Transaction.currency,
    Transaction.counterparty_name,
    Transaction.counterparty_iban,
    Transaction.description,
)


async def probable_duplicates(
    db: AsyncSession,
    account_id: str,
    arrivals: Sequence[Booking],
    *,
    origin: str,
    covers: tuple[date, date],
    known_ids: Iterable[str] = (),
    known_hashes: Iterable[str] = (),
) -> dict[str, str]:
    """{arrival id: the id of the row on this account it probably is}, decided and not written.

    `known_ids` and `known_hashes` are the ids and source-line keys of the arriving source's own
    lines, written or skipped: a ledger row that carries one is the row that line stands for and
    never a candidate for another (rule 1). A sync compares with imported and hand-typed rows only,
    because two synced rows are two bank ids and the bank's id is the sync's certain key; and a row
    a synced booking already points at is taken (rule 2).
    """
    if not arrivals:
        return {}
    first, last = covers
    query = select(*_BOOKING_COLUMNS, Transaction.source_line_hash).where(
        Transaction.account_id == account_id,
        Transaction.duplicate_of_id.is_(None),
        Transaction.booking_date >= first,
        Transaction.booking_date <= last,
    )
    if origin == ORIGIN_SYNC:
        query = query.where(
            or_(
                Transaction.id.startswith("imp_", autoescape=True),
                Transaction.id.startswith("manual_", autoescape=True),
            )
        )
    skip_ids = {arrival.key for arrival in arrivals} | set(known_ids)
    skip_hashes = {key for key in known_hashes if key}
    candidates = [
        Booking.of(row)
        for row in (await db.execute(query)).all()
        if str(row.id) not in skip_ids and row.source_line_hash not in skip_hashes
    ]
    if origin == ORIGIN_SYNC and candidates:
        taken = await _taken_by_a_booking(db, [candidate.key for candidate in candidates])
        candidates = [candidate for candidate in candidates if candidate.key not in taken]
    return {key: match.key for key, match in pair_arrivals(arrivals, candidates).items()}


async def _taken_by_a_booking(
    db: AsyncSession, ids: Sequence[str], *, by_pending: bool = False
) -> set[str]:
    """Of these rows, the ones a synced BOOKED row already points at (rule 2). A pending row's
    pointer does not count: the booking that settles it takes its place. With `by_pending`, the
    other way round: the bookings a pending row was already settled into, which settle no other
    pending row (#1606)."""
    taken: set[str] = set()
    for start in range(0, len(ids), _LOOKUP_CHUNK):
        result = await db.execute(
            select(Transaction.id, Transaction.duplicate_of_id, Transaction.raw_payload).where(
                Transaction.duplicate_of_id.in_(list(ids[start : start + _LOOKUP_CHUNK])),
                Transaction.duplicate_of_id != Transaction.id,
            )
        )
        for txn_id, target, payload in result.all():
            if origin_of(str(txn_id)) == ORIGIN_SYNC and is_pending(payload) == by_pending:
                taken.add(str(target))
    return taken


async def mark_probable_duplicates(
    db: AsyncSession,
    account_id: str,
    rows: Sequence[Transaction],
    *,
    covers: tuple[date, date] | None = None,
    known_ids: Iterable[str] = (),
    known_hashes: Iterable[str] = (),
) -> dict[str, str]:
    """THE IMPORT'S DOOR: of the rows an import has just written (flushed, so they carry their
    ids), mark the ones that are probably a row this account already had as its duplicate.

    Returns {row id: survivor id}; its length is what the import reports. `covers` is the whole
    file's first and last day (rule 3), the arrivals' own when the caller has none.
    """
    visible = [row for row in rows if row.duplicate_of_id is None]
    span = covers or span_of(row.booking_date for row in visible)
    if not visible or span is None:
        return {}
    marks = await probable_duplicates(
        db,
        account_id,
        [Booking.of(row) for row in visible],
        origin=ORIGIN_IMPORT,
        covers=span,
        known_ids=known_ids,
        known_hashes=known_hashes,
    )
    by_id = {str(row.id): row for row in visible}
    for row_id, survivor_id in marks.items():
        by_id[row_id].duplicate_of_id = survivor_id
    return marks


@dataclass
class SyncArrivals:
    """What one sync delivered for one account, noted row by row as the pages are written: every
    id the bank listed, with its booking date (the days the sync covers, rule 3; a row the reader
    edited counts, though the sync does not rewrite it, #1606), and the new BOOKED ones, the only
    rows that can be a second copy of an imported one."""

    dates: dict[str, date] = field(default_factory=dict)
    new_booked: set[str] = field(default_factory=set)

    def note(self, txn_id: str, booking_date: date, *, is_new: bool, pending: bool) -> None:
        self.dates[txn_id] = booking_date
        if is_new and not pending:
            self.new_booked.add(txn_id)


@dataclass(frozen=True)
class SyncReconciled:
    """What the check did for one account: pending id -> the booking that replaced it, synced id ->
    the imported or hand-typed row it was marked a duplicate of, and the rows the bank no longer
    lists that no booking replaced, each hidden as its own survivor (#1606)."""

    settled: dict[str, str]
    marked: dict[str, str]
    retired: list[str] = field(default_factory=list)


async def reconcile_sync_arrivals(
    db: AsyncSession,
    account_id: str,
    arrivals: SyncArrivals,
    *,
    asked_from: date | None,
    listed_in_full: bool = True,
) -> SyncReconciled:
    """THE SYNC'S DOOR, run after the pages and before the account's checkpoint commit, on every
    run: the bank can stop listing a pending row in a run that brings nothing new (#1606).

    `asked_from` is the first day the bank was asked about: a pending row dated before it may
    simply not have been asked about, so it is never taken for settled or gone. `listed_in_full`
    is False when the pages stopped at a cap: a row missing from them may sit on a page that was
    not read, so none is hidden for want of a booking.
    """
    booked = await _visible_bookings(db, sorted(arrivals.new_booked))
    settled, retired = await _settle_pending(
        db, account_id, arrivals, asked_from=asked_from, listed_in_full=listed_in_full
    )
    if not booked:
        return SyncReconciled(settled=settled, marked={}, retired=retired)
    marked = await probable_duplicates(
        db,
        account_id,
        booked,
        origin=ORIGIN_SYNC,
        covers=(min(arrivals.dates.values()), max(arrivals.dates.values())),
    )
    took_over = set(settled.values())
    for row_id, survivor_id in list(marked.items()):
        # A booking that took a pending row over hands the reader's work to the row that stays (#1980),
        # and its move with the transfer mark, never to a typed row (#1388); else it gives the move back
        # (#1566), or stays unmarked while that would lift a loan above zero (#1952). The rest are new.
        taken_over = await db.get(Transaction, row_id) if row_id in took_over else None
        if taken_over is not None and await sync_would_lift_a_loan(db, taken_over, sign=-1):
            del marked[row_id]
            continue
        await db.execute(
            update(Transaction)
            .where(Transaction.id == row_id)
            .values(duplicate_of_id=survivor_id)
            .execution_options(synchronize_session=False)
        )
        survivor = await db.get(Transaction, survivor_id) if taken_over is not None else None
        if taken_over is None or survivor is None:
            continue
        was_a_transfer = survivor.is_internal_transfer
        await _hand_over(db, taken_over, survivor)
        if (
            survivor.is_internal_transfer
            and not was_a_transfer
            and origin_of(survivor_id) != ORIGIN_MANUAL
        ):
            await hand_over_move(db, taken_over, survivor)
        else:
            await reverse_manual_balance(db, taken_over, sign=-1)
    return SyncReconciled(settled=settled, marked=marked, retired=retired)


async def _visible_bookings(db: AsyncSession, ids: Sequence[str]) -> list[Booking]:
    bookings: list[Booking] = []
    for start in range(0, len(ids), _LOOKUP_CHUNK):
        result = await db.execute(
            select(*_BOOKING_COLUMNS).where(
                Transaction.id.in_(list(ids[start : start + _LOOKUP_CHUNK])),
                Transaction.duplicate_of_id.is_(None),
            )
        )
        bookings.extend(Booking.of(row) for row in result.all())
    return bookings


async def _settle_pending(
    db: AsyncSession,
    account_id: str,
    arrivals: SyncArrivals,
    *,
    asked_from: date | None,
    listed_in_full: bool,
) -> tuple[dict[str, str], list[str]]:
    """The rows the bank has not booked and no longer lists, each hidden (#1606): {pending id: the
    booked id that replaces it}, and the ids hidden as their own survivor.

    A candidate is a visible synced row whose status says the bank never booked it (pending, on
    hold, rejected, cancelled), dated on or after `asked_from`, that this run did NOT list: listed
    again, a pending row is still pending, a payment of its own. A row the reader put back after
    the sync hid it is theirs, and no candidate.

    A pending candidate is replaced by a visible synced booking of the account, whichever run
    brought it (a bank may list the booking a run before it drops the pending row), on the
    currency, the direction, the drift band, the pending window and the counterparty; one to one,
    the nearest amount first, and a booking that replaced a pending row in an earlier run replaces
    no other. The booking takes over the reader's hand on the candidate and what the candidate
    moved on a hand-kept account (`hand_over_move`, #1566). A candidate nothing replaces is hidden
    as its own survivor, when the pages were read in full: a hold the bank released, a reservation
    it booked for far less, a payment it did not carry out. It moved no money, so it gives back
    what it moved on a hand-kept account (#1566), and a row merged into it stays behind it.
    """
    query = select(Transaction).where(
        Transaction.account_id == account_id,
        Transaction.duplicate_of_id.is_(None),
        _status_among(PENDING_STATUSES | REFUSED_STATUSES),
    )
    if asked_from is not None:
        # balance:allow-unbounded-window: candidates for the settle check, not a figure; a pending row dated ahead is one of them
        query = query.where(Transaction.booking_date >= asked_from)
    candidates = {
        str(row.id): row
        for row in (await db.execute(query)).scalars().all()
        if str(row.id) not in arrivals.dates
        and origin_of(str(row.id)) == ORIGIN_SYNC
        and (is_pending(row.raw_payload) or is_refused(row.raw_payload))
        and not _hidden_by_sync(row.raw_payload)
    }
    if not candidates:
        return {}, []
    days = [row.booking_date for row in candidates.values()]
    bookings = await _synced_bookings(
        db,
        account_id,
        min(days) - timedelta(days=PENDING_WINDOW_DAYS),
        max(days) + timedelta(days=PENDING_WINDOW_DAYS),
    )
    settled = _replacements(
        {key: Booking.of(row) for key, row in candidates.items() if is_pending(row.raw_payload)},
        bookings,
    )
    standing: set[str] = set()
    for pending_id, booked_id in list(settled.items()):
        row = candidates[pending_id]
        replacement = await db.get(Transaction, booked_id)
        # It gives its move back below when the booking keeps its own or, filed by hand as no
        # transfer (`_hand_over`), takes none: not while that would take a loan above zero (#1952).
        if (
            replacement is not None
            and (
                replacement.moved_manual_account_id is not None
                or (
                    row.is_internal_transfer
                    and replacement.is_manual_override
                    and not replacement.is_internal_transfer
                )
            )
            and await sync_would_lift_a_loan(db, row, sign=-1, pot_only=True)
        ):
            del settled[pending_id]
            standing.add(pending_id)
            continue
        _hide_by_sync(row, booked_id, SETTLED)
        if replacement is not None:
            await _hand_over(db, row, replacement)
            if row.is_internal_transfer and not replacement.is_internal_transfer:
                # A BOOKING THE READER FILED AS NO TRANSFER TAKES NO MOVE EITHER (#1742): the mark
                # stayed behind (`_hand_over`), so the pending row gives its move back, as it does
                # in `hand_over_move` when the booking cannot take it.
                await reverse_pot_move(db, row, sign=-1)
                row.moved_manual_account_id = None
            else:
                # And what it moved on a hand-kept account (#1566): the booking carries one move,
                # the one it takes over or its own, and the transfer pass does not make a second.
                await hand_over_move(db, row, replacement)
        # A row merged into the pending one follows it to the booking, so no survivor is hidden.
        await db.execute(
            update(Transaction)
            .where(Transaction.duplicate_of_id == pending_id, Transaction.id != pending_id)
            .values(duplicate_of_id=booked_id)
            .execution_options(synchronize_session=False)
        )
    if not listed_in_full or asked_from is None:
        return settled, []
    retired: list[str] = []
    for pending_id, row in candidates.items():
        # It moved no money, so its move on a hand-kept account goes back (#1566), not while that
        # would take a loan above zero (#1952); listed again, it takes it again (`bring_back_...`).
        if pending_id in settled or pending_id in standing:
            continue
        if await sync_would_lift_a_loan(db, row, sign=-1):
            continue
        _hide_by_sync(row, pending_id, LAPSED)
        await reverse_manual_balance(db, row, sign=-1)
        retired.append(pending_id)
    return settled, retired


def _replacements(pending: dict[str, Booking], bookings: Sequence[Booking]) -> dict[str, str]:
    """{pending id: the booking that replaces it} (#1606), one to one: nearest amount, then day."""
    pairs: list[tuple[int, int, str, str]] = []
    for pending_id, row in pending.items():
        for booking in bookings:
            drift = replacement_drift(booking, row)
            if drift is not None:
                gap = abs((booking.booking_date - row.booking_date).days)
                pairs.append((drift, gap, booking.key, pending_id))
    pairs.sort()
    replaced: dict[str, str] = {}
    used: set[str] = set()
    for _drift, _gap, booked_id, pending_id in pairs:
        if booked_id not in used and pending_id not in replaced:
            used.add(booked_id)
            replaced[pending_id] = booked_id
    return replaced


def replacement_drift(booking: Booking, pending: Booking) -> int | None:
    """How far `booking` drifts from the `pending` row it may replace, in whole minor units; None
    when it may not replace it (#1606): outside the pending window, another currency, the other
    direction, the amount outside both the duplicate band and the drift share, or another
    counterparty.

    Exact (#1849): the drift and the band are integers of the pair's one currency, and the share,
    a fifth of the pending amount, is a ratio of them, so a drift of exactly a fifth is inside it.
    On floats it was inside or out by the values' binary noise.
    """
    b, p = booking.amount_minor, pending.amount_minor
    if (
        b is None
        or p is None
        or abs((booking.booking_date - pending.booking_date).days) > PENDING_WINDOW_DAYS
        or not same_currency(booking.currency, pending.currency)
        or b * p <= 0  # the same direction
    ):
        return None
    drift = abs(b - p)
    if not (
        within_duplicate_band_minor(b, p, pending.currency)
        or drift <= PENDING_DRIFT_SHARE * abs(p)
    ):
        return None
    if counterparty_similarity(booking, pending) < NAME_SIMILARITY_THRESHOLD:
        return None
    return drift


async def _synced_bookings(
    db: AsyncSession, account_id: str, low: date, high: date
) -> list[Booking]:
    """The account's visible synced bookings from `low` to `high`, less the ones a pending row was
    already settled into: a booking replaces one pending row, whichever run settled it (#1606)."""
    result = await db.execute(
        select(*_BOOKING_COLUMNS, Transaction.raw_payload).where(
            Transaction.account_id == account_id,
            Transaction.duplicate_of_id.is_(None),
            Transaction.booking_date >= low,
            Transaction.booking_date <= high,
        )
    )
    rows = [
        row
        for row in result.all()
        if origin_of(str(row.id)) == ORIGIN_SYNC
        and not is_pending(row.raw_payload)
        and not is_refused(row.raw_payload)
    ]
    taken = await _taken_by_a_booking(db, [str(row.id) for row in rows], by_pending=True)
    return [Booking.of(row) for row in rows if str(row.id) not in taken]


#: Statuses of a row the bank lists without having booked it: pending, on hold, refused, and a
#: scheduled payment such as a standing order dated ahead (ISO 20022 `SCHD`).
_NOT_BOOKED_STATUSES = PENDING_STATUSES | REFUSED_STATUSES | {"SCHD"}


async def latest_booked(db: AsyncSession, account_id: str, *, until: date) -> date | None:
    """The day of the newest synced row of `account_id` the bank booked, on or before `until`, or
    None: where an incremental sync takes up again, less the overlap. A hand-typed or imported row,
    one the bank has not booked (a scheduled standing order, a hold dated ahead) and any row dated
    after `until` say nothing about what the bank already sent; one such row dated ahead moved the
    window past every booking since the last sync, and those were never fetched (IMP-5). Hidden rows
    count, as they always did. The status filter is coarse, on the payload's text: a row it leaves
    out only widens the window, and a repeated row is upserted, not doubled."""
    result = await db.execute(
        select(func.max(Transaction.booking_date)).where(
            Transaction.account_id == account_id,
            Transaction.booking_date <= until,
            not_(Transaction.id.startswith("imp_", autoescape=True)),
            not_(Transaction.id.startswith("manual_", autoescape=True)),
            or_(Transaction.raw_payload.is_(None), not_(_status_among(_NOT_BOOKED_STATUSES))),
        )
    )
    return result.scalar_one_or_none()


async def oldest_unbooked(db: AsyncSession, account_id: str, *, since: date) -> date | None:
    """The day of the oldest visible synced row on or after `since` that the bank has not booked,
    or None (#1606). The sync asks the bank from there at the latest, so a hold the bank drops
    after newer bookings moved the overlap past its day is seen to go, not counted for good. A row
    the reader put back after the sync hid it is theirs and holds no window open."""
    result = await db.execute(
        select(Transaction.id, Transaction.booking_date, Transaction.raw_payload)
        .where(
            Transaction.account_id == account_id,
            Transaction.duplicate_of_id.is_(None),
            Transaction.booking_date >= since,  # balance:allow-unbounded-window: a hold dated ahead is still unbooked
            _status_among(PENDING_STATUSES | REFUSED_STATUSES),
        )
        .order_by(Transaction.booking_date)
    )
    for txn_id, booking_date, payload in result.all():
        if (
            origin_of(str(txn_id)) == ORIGIN_SYNC
            and (is_pending(payload) or is_refused(payload))
            and not _hidden_by_sync(payload)
        ):
            return booking_date
    return None


async def unbooked_debits(
    db: AsyncSession, *accounts: ColumnElement[bool]
) -> list[tuple[str | None, int | None, str | None]]:
    """(currency, minor units or None, counterparty IBAN) of each debit the bank lists and has not
    booked on the `accounts`: off the booked balance at once, the owner's decision of 4 October 2026
    (#2005). A visible synced row, pending or on hold, below zero, not hidden by the sync as gone,
    within the reach the sync still asks about; ONCE: not one whose booking is already here, by the
    pairing the sync settles it with (`_replacements`). A pending credit stays out."""
    return [stored for _row, stored in await _unbooked(db, *accounts)]


async def unbooked_debit_rows(db: AsyncSession, *accounts: ColumnElement[bool]) -> list[Booking]:
    """The rows `unbooked_debits` takes off the `accounts`, as `Booking`s with their days and parties
    (#2826, APP-7): one dated ahead pays its bill, which a reader of bills against the buffer then
    does not set aside a second time."""
    return [row for row, _stored in await _unbooked(db, *accounts)]


async def _unbooked(
    db: AsyncSession, *accounts: ColumnElement[bool]
) -> list[tuple[Booking, tuple[str | None, int | None, str | None]]]:
    """`unbooked_debits`' rows, each with what it reports of it."""
    from app.models.account import Account

    result = await db.execute(
        select(*_BOOKING_COLUMNS, Transaction.account_id, Transaction.raw_payload).where(
            Transaction.account_id.in_(select(Account.id).where(*accounts)),
            Transaction.duplicate_of_id.is_(None),
            or_(Transaction.amount_minor < 0, Transaction.amount_minor.is_(None)),
            _status_among(PENDING_STATUSES),
            Transaction.booking_date >= today_local() - timedelta(days=UNBOOKED_REACH_DAYS),  # balance:allow-unbounded-window: a hold dated ahead is still unbooked
        )
    )
    pending: dict[str, dict[str, Booking]] = {}
    stored: dict[str, tuple[str | None, int | None, str | None]] = {}
    for row in result.all():
        if (
            origin_of(str(row.id)) == ORIGIN_SYNC
            and is_pending(row.raw_payload)
            and not _hidden_by_sync(row.raw_payload)
        ):
            pending.setdefault(str(row.account_id), {})[str(row.id)] = Booking.of(row)
            stored[str(row.id)] = (row.currency, row.amount_minor, row.counterparty_iban)
    debits: list[tuple[Booking, tuple[str | None, int | None, str | None]]] = []
    for account_id, rows in pending.items():
        days = [row.booking_date for row in rows.values()]
        bookings = await _synced_bookings(
            db,
            account_id,
            min(days) - timedelta(days=PENDING_WINDOW_DAYS),
            max(days) + timedelta(days=PENDING_WINDOW_DAYS),
        )
        replaced = _replacements(rows, bookings)
        debits.extend((row, stored[key]) for key, row in rows.items() if key not in replaced)
    return debits


async def _hand_over(db: AsyncSession, hidden: Transaction, kept: Transaction) -> None:
    """What the reader put on a row the sync hides goes to the row that stays: the category they
    chose and whether it may be remembered, a note, tags, their own name for the party, a row left
    out of the totals, the transfer mark, a split and the receipts (#1980). Its own values stand.

    A split goes over only at the same amount to the cent (#1566), as its parts add up to the
    hidden amount. What the hidden row moved on a hand-kept account goes by `hand_over_move`.

    A row the reader filed by hand keeps its own transfer mark and totals as well (#1742).
    """
    filed_by_hand = kept.is_manual_override
    if hidden.is_manual_override and not kept.is_manual_override:
        kept.category_id = hidden.category_id
        kept.is_manual_override = True
        kept.is_locked_by_user = hidden.is_locked_by_user
        kept.memory_declined = hidden.memory_declined
    if hidden.notes and not kept.notes:
        kept.notes = hidden.notes
    if hidden.tags and not kept.tags:
        kept.tags = hidden.tags
    if hidden.counterparty_label and not kept.counterparty_label:
        kept.counterparty_label = hidden.counterparty_label
    if hidden.excluded_from_reports and not filed_by_hand:
        kept.excluded_from_reports = True
    if hidden.is_internal_transfer and not filed_by_hand:
        kept.is_internal_transfer = True
    if (
        hidden.splits
        and not kept.splits
        and same_amount_minor(hidden.amount_minor, kept.amount_minor)
    ):
        kept.splits = hidden.splits
    # Flushed first, so a receipt handed to this row earlier in the run is found on it.
    await db.flush()
    receipts = await db.execute(
        select(TransactionAttachment).where(TransactionAttachment.transaction_id == hidden.id)
    )
    for receipt in receipts.scalars().all():
        receipt.transaction = kept
