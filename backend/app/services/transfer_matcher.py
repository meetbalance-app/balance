"""
TrueFlow / internal-transfer matching algorithm.

Identifies internal transfers between own accounts and links them to each
other via ``matched_transfer_id``.  The algorithm is idempotent:
already-paired transactions are skipped; a debit an earlier run flagged one-sided (internal,
unlinked) is walked again after the unflagged ones, so its other leg pairs when it syncs a run
later (#2826, APP-14). Transactions with ``is_manual_override=True`` are inviolable.
A credit flagged one-sided is a candidate leg again, and a one-sided debit is walked again only when
what its walk reads changed (``one_sided_walk_key``, #2924).

Matching criteria (all must hold):
    A  amount < 0  (debit)  and  counterparty account resolves to an own account
         (``accounts.is_own_account=True``)
  B  amount == abs(A.amount)  (exact amount, in whole minor units of one currency)
  B  account.iban == A.counterparty_iban  (on the correct account)
  B  counterparty_iban == A.account.iban  (cross-reference matches)
  B  booking_date ∈ [A.booking_date, A.booking_date + T+N]  (time window)
  Both  unpaired: is_internal_transfer == False, or flagged one-sided and not linked (APP-14)
  Neither  is_manual_override == True

A payment service's funding (#1395, ADR-0036) is a pass of its own at the end: two rows of ONE
sign, linked one way — see ``_match_payment_service_funding``.

A card's monthly settlement (#1553, ADR-0037) is internal only when it pairs with the card's own row
of it; the one-sided pass never flags a payment to a settlement IBAN.

Two synced own accounts that carry no IBAN (American banks through SimpleFIN, #1795) pair in a pass
of their own, on the amount, the days and the words on both rows — see ``_match_without_iban``.

What the one-sided pass moves on a hand-kept account is taken back here as well, by every path that
hides or deletes a row (``reverse_manual_balance``), or handed to the row that replaces it
(``hand_over_move``); both read the pass's own bound, ``moves_count_from`` (#1566), and both
convert a row in another currency as the pass does (``_in_pot_currency``, #1574).

EXACT AMOUNTS (#1849, ADR-0045). Every amount the passes compare is a whole number of minor units
of the row's own currency: the `amount_minor` twin #1847's triggers write. Two legs are the same
amount when they are the same integer in one currency, and the integer is the lookup key itself, so
the three cent buckets the half-cent tolerance needed are gone; so is the tolerance, which stood for
float noise. That holds for a pair, a card's settlement, the pair without an IBAN, a payment
service's funding and the hand mark that blocks a one-sided transfer. A row whose twin is missing is
no amount and pairs with nothing. The tolerances that are not money stay, named as what they are:
the windows (days) and the name rules. There is no rate tolerance: two legs in two currencies are
never a pair (#1343). A pot moves by `Money` in its own currency (`_in_pot_currency`): the same
currency as it is, another converted once at the row's own day's rate and rounded once, a half away
from zero, and the balance it is moved from or back to is exact; the move is kept on the row
(`moved_manual_minor_units`, #1743), so a move taken back gives back exactly what it made, not the
row converted again at a rate published since. The amounts and balances of a pot move are read from the float the object
holds, by the twin's own rule (`_money`), because a balance this module moved, or a row whose
amount changed, is not flushed yet when the next step reads it; the balance is written to the float
column from the exact figure (`to_float_for_unconverted`), and its twin follows by trigger.
`test_transfer_matcher_parity.py` holds the exact decisions to the float ones they replaced.
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
from collections import defaultdict
from collections.abc import AsyncIterator, Iterable, Mapping, Sequence
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, cast

from sqlalchemy import (
    ColumnElement,
    CursorResult,
    Row,
    Select,
    Table,
    and_,
    bindparam,
    func,
    inspect,
    or_,
    select,
    text,
    update,
)
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased, defer, lazyload, noload
from sqlalchemy.orm.attributes import set_committed_value

from app.core.config import get_settings
from app.core.constants import CAT_INTERNAL, PAYMENT_SERVICE_KIND
from app.core.money import (
    Money,
    decimal_from_json,
    from_minor,
    minor_exponent,
    quote_from_rate,
    round_money,
    to_float_for_unconverted,
    to_minor,
)
from app.core.timezone import local_date_of
from app.models.account import Account
from app.models.money_minor_writer import restamp_sql
from app.models.transaction import Transaction
from app.schemas.account import loan_in_credit
from app.services import card_balance, exact_figures, fx, merchant_lookup
from app.services.base_currency import ECB_QUOTED

# Bulk scans here never touch the account/category relationships, the attachments
# collection or the raw_payload blob — defer/skip them so a large scan doesn't fan out
# per-row JOINs + selectin loads.
_LEAN_LOAD = (
    lazyload(Transaction.account),
    lazyload(Transaction.category),
    noload(Transaction.attachments),
    defer(Transaction.raw_payload),
)

# The two passes that walk every unmatched row hold this many of them at a time.
_WALK_BATCH = 500


async def _walk(session: AsyncSession, stmt: Select[tuple[Transaction]]) -> AsyncIterator[Transaction]:
    """The rows `stmt` selects, in the order it returns them, a batch at a time.

    A pass that loaded every unmatched row at once held them all until it ended, and the memory
    stayed with the process after the run: about 40 MiB of a rematch of 18,000 rows. The
    statement runs once, unchanged, so the same rows come in the same order, and only their ids
    are kept; each batch is read again by id when the walk reaches it, with the same options and
    yielded in the recorded order, not the order the `IN` query returns. Keep the statement whole:
    selecting only the id column may let SQLite take another index and so another order, and the
    order decides which of two equal debits takes a credit and which repayment a loan accepts.

    Only the row being walked is written by either pass (`_link` writes its other leg, a credit,
    which the debit walk does not hold), so this run changes no row before it is walked. Another
    connection's commit can: a batch reads the row as it is then, where the list kept the state
    of the start, and every write still goes through `_write_if`, which refuses a row the reader
    has marked meanwhile. A row deleted in between is not walked, so it takes no credit from
    another debit; the list's guarded write to it found nothing and wrote nothing."""
    ids = [row.id async for row in await session.stream_scalars(stmt.execution_options(yield_per=_WALK_BATCH))]
    async for row in _rows(session, ids):
        yield row


async def _rows(session: AsyncSession, ids: Sequence[str]) -> AsyncIterator[Transaction]:
    """The rows of `ids` in that order, a batch at a time, as `_walk` reads them."""
    for start in range(0, len(ids), _WALK_BATCH):
        batch = ids[start : start + _WALK_BATCH]
        rows = {
            row.id: row
            for row in (
                await session.execute(select(Transaction).where(Transaction.id.in_(batch)).options(*_LEAN_LOAD))
            ).scalars()
        }
        for row_id in batch:
            row = rows.get(row_id)
            if row is not None:
                yield row


# WHAT A ONE-SIDED DEBIT'S WALK READS (#2924, APP-14): its own fields, the candidate credits of its
# amount, the own accounts, the windows and this module's code. Walked again only when one of them
# changed, so a run no longer reads every one-sided debit of the ledger again.
_WALK_KEY_COLUMNS = (
    Transaction.id,
    Transaction.account_id,
    Transaction.booking_date,
    Transaction.currency,
    Transaction.amount_minor,
    Transaction.counterparty_iban,
    Transaction.counterparty_name,
    Transaction.description,
)
_CREDIT_KEY_FIELDS = (
    "id",
    "account_id",
    "booking_date",
    "currency",
    "counterparty_iban",
    "counterparty_name",
    "is_internal_transfer",
    "is_manual_override",
    "matched_transfer_id",
    "moved_manual_account_id",
)
try:
    _WALK_CODE = hashlib.blake2b(Path(__file__).read_bytes(), digest_size=16).digest()
except OSError:  # no source to read: a key no run can repeat, so every one-sided debit is walked
    _WALK_CODE = os.urandom(16)


def _digest(*parts: object) -> bytes:
    return hashlib.blake2b(repr(parts).encode(), digest_size=16).digest()


def _walk_key(context: bytes, bucket: bytes, row: Any) -> str:
    """The key of one walk of a one-sided debit: equal keys, equal candidates (`_WALK_KEY_COLUMNS`)."""
    own = tuple(getattr(row, column.key) for column in _WALK_KEY_COLUMNS)
    return hashlib.blake2b(context + bucket + repr(own).encode(), digest_size=16).hexdigest()


def _bucket_digest(credits: Iterable[Transaction]) -> bytes:
    """The candidate credits of one amount as a walk reads them, in id order."""
    return _digest(*sorted((tuple(getattr(c, f) for f in _CREDIT_KEY_FIELDS) for c in credits), key=lambda c: c[0]))

logger = logging.getLogger(__name__)

# HOW FAR APART A PAYMENT AND ITS FUNDING MAY BE BOOKED, either way (#1395, ADR-0036). Four is the
# owner's choice, after a count on production: a purchase on a Friday is funded on the Monday or the
# Tuesday. Its own number: the pair window's two days are too narrow for that.
PAYMENT_SERVICE_WINDOW_DAYS = 4

# HOW FAR APART A CARD'S SETTLEMENT AND THE CARD'S OWN ROW OF IT MAY BE BOOKED, either way (#1553,
# ADR-0037). PROVISIONAL until the owner's count on production. What was read: the statement
# announces the collection for "around" a date, and on the owner's statements the card booked it
# the day after that date; a date on a Friday puts the card's row on the Monday, three days on.
# Four holds that with a day to spare. Its own number, not the pair window's setting: two days
# misses the Monday.
CARD_SETTLEMENT_WINDOW_DAYS = 4

# HOW FAR A POT'S LEG THE READER TYPED AND THE BANK'S LEG OF IT MAY BE BOOKED APART, either way
# (#2826, APP-10): typed on a Friday, the bank books it on the Monday or the Tuesday, past the pair
# window's two days. Four, as a payment and its funding (`PAYMENT_SERVICE_WINDOW_DAYS`).
HAND_LEG_WINDOW_DAYS = 4


# Two letters, two check digits, then the account part: the shape an IBAN has, and a customer
# number (digits only) has not.
_IBAN_SHAPE = re.compile(r"[A-Z]{2}\d{2}[A-Z0-9]{11,30}")


def _normalize_iban(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = "".join(value.split()).upper()
    return normalized or None


def _normalize_name(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = " ".join(value.split()).strip().casefold()
    return normalized or None


def _normalize_alnum_upper(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = "".join(ch for ch in value.upper() if ch.isalnum())
    return normalized or None


def _resolve_target_accounts_from_text(
    *,
    counterparty_name: str | None,
    description: str | None,
    account_ibans: dict[str, str],
    account_names: dict[str, str | None],
) -> set[str]:
    """Resolve candidate own-account IDs from free-text transaction fields.

    This is a conservative fallback: callers should only use the result when
    it uniquely points to one own account.
    """
    resolved_ids: set[str] = set()

    merged_text = " ".join(part for part in [counterparty_name, description] if part)
    normalized_alnum = _normalize_alnum_upper(merged_text)
    normalized_name_text = _normalize_name(merged_text)

    if normalized_alnum is not None:
        for account_id, iban in account_ibans.items():
            if iban in normalized_alnum:
                resolved_ids.add(account_id)

    if normalized_name_text is not None:
        for account_id, account_name in account_names.items():
            # Short account names (e.g. "AB", "Savings") match counterparty
            # descriptions by accident far too often. Require at least 8
            # characters for the name fallback.
            if (
                account_name
                and len(account_name) >= 8
                and account_name in normalized_name_text
            ):
                resolved_ids.add(account_id)

    return resolved_ids


def _booked_by_hand(credit: Transaction) -> bool:
    """A credit the reader typed as a transfer and nothing links yet (#2826, APP-10): on a hand-kept
    pot, the pot's side of a transfer, whose balance the endpoint already moved, and no bank will
    book it. Linked, it is another transfer's leg."""
    return (
        credit.id.startswith("manual_")
        and credit.is_manual_override
        and credit.is_internal_transfer
        and credit.matched_transfer_id is None
    )


def _pair_hand_legs(
    waiting: list[tuple[Transaction, str]],
    credits_by_acct_amount: dict[tuple[str | None, int], list[Transaction]],
    *,
    reserved_ids: set[str],
    account_names: dict[str, str | None],
    moved: bool = False,
) -> list[tuple[Transaction, Transaction]]:
    """The debits the walk left without a credit, each with the hand-kept pot it names, paired with
    the pot's leg the reader typed by hand (#2826, APP-10), nearest day first over every pair.

    After the walk, so a credit in the pair window always wins. Within `HAND_LEG_WINDOW_DAYS`, in one
    currency, and never a hand row that names another account than the one the debit left: "cash"
    on the pot is a transfer of its own. Unpaired, the one-sided pass moved the pot a second time.
    With `moved`, a debit the one-sided pass moved the pot by is read at that move's own figure, in
    the pot's currency, as the hand row is (#2924): a pot in another currency pairs too.
    """
    options: list[tuple[int, date, str, str, Transaction, Transaction]] = []
    for debit, pot_id in waiting:
        by_move = moved and debit.moved_manual_minor_units is not None
        minor = debit.moved_manual_minor_units if by_move else debit.amount_minor
        if minor is None:
            continue
        own_name = _normalize_name(account_names.get(debit.account_id or ""))
        for credit in credits_by_acct_amount.get((pot_id, -minor), []):
            distance = abs((credit.booking_date - debit.booking_date).days)
            named = _normalize_name(credit.counterparty_name)
            if (
                credit.id not in reserved_ids
                and _booked_by_hand(credit)
                and distance <= HAND_LEG_WINDOW_DAYS
                and (by_move or _same_currency(credit, debit))
                and (named is None or named == own_name)
            ):
                options.append((distance, debit.booking_date, debit.id, credit.id, debit, credit))
    options.sort(key=lambda option: option[:4])
    pairs: list[tuple[Transaction, Transaction]] = []
    taken: set[str] = set()
    for *_, debit, credit in options:
        if debit.id in taken or credit.id in taken:
            continue
        taken.update((debit.id, credit.id))
        pairs.append((debit, credit))
    return pairs


def _same_currency(credit: Transaction, debit: Transaction) -> bool:
    """Two legs of one transfer are in one currency (#1343).

    The pair was found on the bare number: EUR -100 on a current account was linked to an unrelated
    USD +100 on an own dollar account, and that credit — real income — was then read as a transfer
    and left every income total. A transfer between two currencies is a conversion with a rate on
    it, and its legs do not share a figure anyway, so pairing only within one currency loses no real
    pair. A missing currency is read as EUR, the way the rest of this module reads it.
    """
    return _code(credit.currency) == _code(debit.currency)


def _code(currency: str | None) -> str:
    """A row's or an account's currency as one code: upper-cased, and EUR where it names none."""
    return (currency or "EUR").upper()


def _money(amount: float, currency: str | None) -> Money | None:
    """A money column's float as `Money` of `currency` (#1849): its shortest decimal onto the
    currency's grid, a half away from zero, the rule #1847's triggers write its twin by, so an
    amount on the grid is read exactly. Read from the float the object holds, not from its twin:
    the twin is written at a flush, and a balance this module moved, or a row built or changed in
    the session, has not been flushed when the next step reads it. None for a figure that is no
    finite number or a currency that is no ISO 4217 code: no move is made from it."""
    try:
        return round_money(decimal_from_json(amount), _code(currency))
    except (TypeError, ValueError):
        return None


_NO_RATE = "no exchange rate"


def _why_not_moved(pot: Account, *read: Transaction, balance_read: bool = True) -> str:
    """What a log line names when no move is made on `pot` (#2154): its currency, its balance or the
    amount of a row in `read` that cannot be read, before the exchange rate it blames otherwise."""
    try:
        minor_exponent(_code(pot.currency))
    except ValueError:
        return "the account's currency is not readable"
    if not balance_read:
        return "the balance is not readable"
    if any(_money(row.amount, row.currency) is None for row in read):
        return "the row's amount is not readable"
    return _NO_RATE


def _write(account: Account, balance: Money) -> None:
    """`balance` into the account's float column, the exact figure as the float the code not
    converted yet reads (#1849); the `balance_minor` twin follows at the flush (#1852)."""
    account.balance = to_float_for_unconverted(balance.amount)


async def _shift(session: AsyncSession, account: Account, amount: Money, sign: int) -> bool:
    """Move `account`'s balance by `sign` (1 or -1) times `amount`, in its currency: True if it moved.
    In SQL from the twin the database holds (#1994), so a move another request made since stands; a
    balance this session moved and has not flushed (the pass's, in a sync) moves in Python. The twin
    is then restamped by the triggers' own rule, so past the exact range it is NULL as theirs is."""
    state = inspect(account)
    if not state.persistent or state.attrs.balance.history.has_changes():
        held = _money(account.balance or 0.0, account.currency)
        if held is None:
            return False
        _write(account, _plus(held, amount, sign))
        return True
    scale = 10 ** minor_exponent(amount.currency)
    moved = cast(
        CursorResult[Any],
        await session.execute(
            update(Account)
            .where(Account.id == account.id, Account.balance_minor.is_not(None))
            .values(balance=(Account.balance_minor + sign * to_minor(amount)) / scale)
            .execution_options(synchronize_session=False)
        ),
    )
    if moved.rowcount == 1:
        for statement in restamp_sql("accounts", followers=False):
            await session.execute(text(statement), {"id": account.id})
    await session.refresh(account, ["balance", "balance_minor"])
    return moved.rowcount == 1


def moves_count_from(account: Account) -> date:
    """The first day a bank or imported row moves this hand-kept balance (#626, #627 rule B).

    The day the reader last stated the balance, else the day the account was made. The one-sided
    pass reads it when it moves a balance and `reverse_pot_move` when it takes a move back or puts
    it back (#1566), so the two agree about which moves are inside the figure the reader typed.

    `balance_as_of` IS ALREADY A LOCAL DATE and needs no conversion; the fallback does. `created_at`
    is naive UTC, `booking_date` is a local date, so the comparison has to convert. A bare `.date()`
    would put the boundary a day early for every account added in the last hours of a UTC day, the
    hour a person is most likely to be doing their finances.
    """
    return account.balance_as_of or local_date_of(account.created_at)


async def _in_pot_currency(session: AsyncSession, row: Transaction, pot: Account) -> Money | None:
    """`row`'s amount as it moves the hand-kept `pot`: in the pot's own currency (#1574). The same
    currency is not touched and reads no rate; another goes through EUR at the quotes of the
    booking's OWN day (#1642, `exact_figures.conversion_on`: the last ECB publication on or before
    it). It used the one rate the app held per currency, the latest, so a move taken back or put
    back a month later converted at that month's rate and left the difference in the pot. Every
    caller passes the row, so the pass, the take-back and the put-back convert one row at one rate.

    EXACT (#1849, ADR-0045): the amount is converted once, by the cross rate over the euro, and
    rounded once to the pot's own grid, a half away from zero (`fx.to_base` into the pot's
    currency). So a move is one figure, and taking it back or putting it back is the same figure. A
    rate typed without an ECB quote converts nothing here, as in every exact figure.

    ``None`` WHEN NO RATE CONVERTS IT, and every caller then leaves the pot as it stands rather than
    move it by a guess: the one-sided pass, `reverse_pot_move` and `hand_over_move` alike. So also
    for a pot whose currency has a price rather than an ECB quote (a coin), since the cross rate
    needs the pot's quote, and for an amount or a currency `_money` cannot read.
    """
    amount = _money(row.amount, row.currency)
    if amount is None:
        return None
    target = _code(pot.currency)
    if amount.currency == target:
        return amount
    day = await exact_figures.conversion_on(session, row.booking_date)
    try:
        return fx.to_base(amount, target, day.quotes, day.coin_prices)
    except ValueError:  # a pot currency that is no ISO 4217 code
        return None


async def moved_by(session: AsyncSession, row: Transaction, pot: Account) -> Money | None:
    """What the pass moved `pot` by from `row`, signed as `_in_pot_currency` gives it: the move the
    pass kept on the row (`moved_manual_minor_units`, #1743), else the row converted again at the
    rate that made the move (`_as_it_was_moved`). None where neither reads.

    ONE DAY, TWO RATES. `_in_pot_currency` takes the last publication on or before the row's day,
    and the ECB publishes a day's rate that afternoon: a transfer the pass reads on its own booking
    day moves the pot at the day before's rate, and converted again once the day's own was in, the
    take-back gave back another figure and the difference stayed in the pot (1010 where 1000 was
    right). The kept move is the figure itself, so the take-back, the put-back, the hand-over and
    the pot's list (`GET /accounts/{id}/movements`) give exactly that.
    """
    if row.moved_manual_minor_units is None:
        return await _as_it_was_moved(session, row, pot)
    try:
        return from_minor(row.moved_manual_minor_units, _code(pot.currency))
    except ValueError:  # a pot currency that is no ISO 4217 code
        return None


async def _as_it_was_moved(session: AsyncSession, row: Transaction, pot: Account) -> Money | None:
    """A move made before the column kept one, converted again at the rate that made it: the day's
    rates as the pass read them (`fx.rates_on`), a rate typed without an ECB quote included, so the
    pot gets back what it was moved by (1000, not 1090). The one place a typed rate is read, and
    only to undo what it did: a new move converts at the quotes alone (`_in_pot_currency`)."""
    amount = _money(row.amount, row.currency)
    if amount is None:
        return None
    target = _code(pot.currency)
    if amount.currency == target:
        return amount
    quotes: dict[str, Decimal] = {}
    prices: dict[str, Decimal] = {}
    for code, rate in (await fx.rates_on(session, row.booking_date)).items():
        quote = quote_from_rate(rate)
        if quote is not None:
            quotes[code] = quote
        else:
            prices[code] = decimal_from_json(rate)
    try:
        return fx.to_base(amount, target, quotes, prices)
    except ValueError:  # a pot currency that is no ISO 4217 code
        return None


async def reverse_manual_balance(session: AsyncSession, txn: Transaction, *, sign: int) -> None:
    """Adjust the manual balances a transaction moved, when it is hidden/restored or deleted.

    TWO THINGS MOVE A MANUAL BALANCE, and both are reversed here. A manual (cash) transaction moved
    its own account on creation (``create_manual_transaction`` does ``balance += amount``). A bank
    or imported row that the one-sided pass read as a transfer to a hand-kept account moved THAT
    account (``balance -= amount``, the account recorded in ``moved_manual_account_id``, #1196), and
    ``reverse_pot_move`` takes that half (#1340). Soft-hiding reverses (``sign=-1``); unhiding
    re-applies (``sign=+1``). Synced balances are bank-authoritative and never transaction-derived,
    so they are left untouched. Exact since #1849: a typed row is in its account's currency (the
    create route gives it that), so its amount is read on the account's grid and moves the balance.

    ONE STEP FOR EVERY PATH THAT HIDES OR DELETES A ROW (#1566): the routes, the double-import
    repair and its undo, the force resync that clears an account, and the sync's check that hides a
    pending row behind its booking, or on its own once the bank drops it (#1606), or a booking
    behind a statement row; or they hand the move over (``hand_over_move``). A row the reader typed
    by hand always counts (#627, rule B) and is reversed whatever its date.
    """
    if txn.id.startswith("manual_") and txn.account_id:
        account = await session.get(Account, txn.account_id)
        if account is not None and account.is_manual:
            typed = _money(txn.amount, account.currency)
            if typed is not None:
                await _shift(session, account, typed, sign)
    await reverse_pot_move(session, txn, sign=sign)


def _plus(balance: Money, amount: Money, sign: int) -> Money:
    """`balance` plus `sign` (1 or -1) times `amount`, both in one currency: exact, nothing rounds.
    A row typed by hand is read on its account's grid (`_money` with the account's currency), the
    currency the create route gave it, so the two always share one."""
    return from_minor(to_minor(balance) + sign * to_minor(amount), balance.currency)


async def would_lift_a_loan_into_credit(
    session: AsyncSession, txn: Transaction, *, sign: int, pot_only: bool = False
) -> bool:
    """True when `reverse_manual_balance(txn, sign=sign)` would take a hand-kept loan above zero,
    or its second half `reverse_pot_move` with `pot_only`, the step lowering the flag takes (#1952).

    THE OWNER'S DECISION OF 27 SEPTEMBER 2026 (#1574): a loan never goes above zero. A row taken
    away (`sign=-1`: hidden, merged or deleted) gives back what it moved, and a hidden row put back
    (`sign=+1`) makes its move again, on both halves that step takes: the account a row typed by
    hand is on, and the hand-kept account the one-sided pass moved by a bank or imported row. Each
    half is read the way the step reads it: a typed row whatever its date; the pass's move only
    from the day the balance was stated, in the pot's own currency, and not at all when no rate
    converts it. The one check (`loan_in_credit`) is then asked of every account the step would
    RAISE; it answers only for a hand-kept loan, so neither half asks again what kind of account
    it is on. A step that lowers a loan is never refused, not even on a loan already in credit.
    The routes ask before the row changes, on the balances the session holds, so the rows of one
    call are asked in turn; where one call takes several steps as one, `steps_would_lift_a_loan`.
    """
    # Whole minor units of each holder's own currency (#1849): the step's change, exactly.
    changes: defaultdict[Account, int] = defaultdict(int)
    await _add_changes(session, changes, txn, sign=sign, pot_only=pot_only)
    return _lifts_a_loan(changes)


async def steps_would_lift_a_loan(
    session: AsyncSession, steps: Iterable[tuple[Transaction, int]], *, gone: str | None = None
) -> bool:
    """`would_lift_a_loan_into_credit` of steps one call takes together (#2757): each `(row, sign)`
    read as that check reads it, their changes added up per account, and the one check asked of
    what the steps leave. A delete that takes a row away and puts the copies merged into it back
    is refused only when the whole of it raises a loan above zero, not when one step alone would
    while another gives it back. `gone`: an account the call deletes, whose balance nobody reads.
    """
    changes: defaultdict[Account, int] = defaultdict(int)
    for txn, sign in steps:
        await _add_changes(session, changes, txn, sign=sign, pot_only=False)
    return _lifts_a_loan({holder: change for holder, change in changes.items() if holder.id != gone})


async def _add_changes(
    session: AsyncSession, changes: defaultdict[Account, int], txn: Transaction, *, sign: int, pot_only: bool
) -> None:
    """Add to `changes` what `reverse_manual_balance(txn, sign=sign)` moves each balance by."""
    if not pot_only and txn.id.startswith("manual_") and txn.account_id:
        account = await session.get(Account, txn.account_id)
        typed = None if account is None else _money(txn.amount, account.currency)
        if account is not None and typed is not None:
            changes[account] += sign * to_minor(typed)
    if txn.moved_manual_account_id:
        moved = await session.get(Account, txn.moved_manual_account_id)
        if moved is not None and txn.booking_date >= moves_count_from(moved):
            amount = await moved_by(session, txn, moved)
            if amount is not None:
                # The pass took the amount off the pot (`balance - amount`): given back it is
                # added, put back it is taken off again.
                changes[moved] -= sign * to_minor(amount)


def _lifts_a_loan(changes: Mapping[Account, int]) -> bool:
    """True when a change in `changes` raises a hand-kept loan above zero."""
    for holder, change in changes.items():
        balance = _money(holder.balance, holder.currency)
        if change > 0 and balance is not None and loan_in_credit(
            is_manual=holder.is_manual,
            kind=holder.manual_account_kind,
            balance=from_minor(to_minor(balance) + change, balance.currency),
        ):
            return True
    return False


async def sync_would_lift_a_loan(
    session: AsyncSession, txn: Transaction, *, sign: int, pot_only: bool = False
) -> bool:
    """`would_lift_a_loan_into_credit` for a step the sync takes on its own (#1952): asking no one,
    it leaves the row and its move as they stand, and the log names the loan and the row."""
    if not await would_lift_a_loan_into_credit(session, txn, sign=sign, pot_only=pot_only):
        return False
    logger.warning(
        "Row and its move left as they stand (a hand-kept loan would end in credit): "
        "account=%s txn=%s",
        txn.moved_manual_account_id,
        txn.id,
    )
    return True


async def reverse_pot_move(session: AsyncSession, txn: Transaction, *, sign: int) -> bool:
    """The second half of `reverse_manual_balance`, on its own: the hand-kept account the one-sided
    pass moved by this row (``moved_manual_account_id``, #1196). Lowering the transfer flag needs
    this half alone (#1609): the row stays, and a hand-typed row's own move is not the flag's to
    undo.

    NOTHING FROM BEFORE THE DAY THE BALANCE WAS STATED (#1566). A move dated before
    ``moves_count_from`` is inside the figure the reader typed since; taking it back, or putting it
    back, would change their statement. Lowering the flag read this bound on its own (#1609);
    hiding, merging, undoing and restoring did not, and a pot restated at 1700 fell to 1200 when a
    row from before the restatement was hidden.

    IN THE POT'S OWN CURRENCY, AS THE PASS MOVED IT (#1574): by the move kept on the row, or one
    made before it kept one at the rate that made it (`moved_by`, #1743). False when no rate converts
    it any more or the pot's balance cannot be read; the pot is then left as it stands and the log
    names the row and the cause (#2117, #2154). Lowering the flag then keeps the row's record of the
    move, so the pot still lists what it holds. The paths that hide the row do not ask.
    """
    if txn.moved_manual_account_id:
        moved = await session.get(Account, txn.moved_manual_account_id)
        if moved is not None and moved.is_manual and txn.booking_date >= moves_count_from(moved):
            amount = await moved_by(session, txn, moved)
            # The matcher took the amount OFF the other side (`balance - amount`); hiding puts it
            # back, restoring takes it off again.
            if amount is None or not await _shift(session, moved, amount, -sign):
                logger.warning(
                    "Manual balance NOT moved back (%s): account=%s (%s) txn=%s (%s)",
                    _why_not_moved(moved, txn, balance_read=amount is None),
                    moved.id,
                    moved.currency,
                    txn.id,
                    txn.currency,
                )
                return False
    return True


async def hand_over_move(session: AsyncSession, source: Transaction, target: Transaction) -> None:
    """What `source` moved on a hand-kept account becomes `target`'s: one payment, one move (#1566).

    A pending row the bank books under a new id is the same payment (``same_booking``). Hidden
    behind its booking, it kept its move, and this pass moved the pot again for the booking. Now
    the booking carries the move and the pending row none: restoring the pending row puts a row
    back, not a second move, and the pass never moves a pot twice from one row. The pot takes only
    what the booking changed in the amount (a pending amount may move a cent or two when it
    books), and not even that for a move from before the day the balance was stated, which is
    inside the reader's figure.

    A BOOKING THAT MOVED A POT ITSELF keeps its own move, and the pending row gives its move back
    instead, as any hidden row does. A bank may list the booking a sync before it drops the pending
    row (#1606), and this pass read the booking while both stood: two listed rows, two moves, and
    one of them has to go when the pending row does.

    THE DIFFERENCE IN THE POT'S OWN CURRENCY (#1574): the booking's move converted as the pass
    converts one (`_in_pot_currency`), less the move the pending row made, as it kept it
    (`moved_by`, #1743), and the booking keeps its own; with no rate the pot keeps what it holds,
    the log names the row and why, and the booking still takes over the pending row's move as it was
    kept. AND NEVER A HAND-KEPT LOAN INTO CREDIT (#1574): a booking whose amount would take the loan
    above zero carries no move, and the pending row gives its move back, which leaves the loan
    where the pass leaves it when it meets such a booking on its own.
    """
    pot_id = source.moved_manual_account_id
    if pot_id is None:
        return
    if target.moved_manual_account_id is not None:
        await reverse_pot_move(session, source, sign=-1)
    else:
        # The move the booking carries from here: the pending row's, unless the pot takes the
        # booking's own below.
        kept = source.moved_manual_minor_units
        pot = await session.get(Account, pot_id)
        if pot is not None and pot.is_manual and source.booking_date >= moves_count_from(pot):
            # Each amount at its own row's day (#1642): the booking's move, less the move the
            # pending row made, so taking the booking back later gives back exactly what it holds.
            booked = await _in_pot_currency(session, target, pot)
            pending = await moved_by(session, source, pot)
            held = _money(pot.balance or 0.0, pot.currency)
            if booked is None or pending is None or held is None:
                # A pending row that keeps its move is not read again (`moved_by`).
                read = (target,) if source.moved_manual_minor_units is not None else (target, source)
                logger.warning(
                    "Manual balance difference NOT moved (%s): account=%s (%s) txn=%s (%s)",
                    _why_not_moved(pot, *read, balance_read=held is not None),
                    pot.id,
                    pot.currency,
                    target.id,
                    target.currency,
                )
            else:
                # `Account.balance` is NOT NULL with default 0.0 (models/account.py). The
                # difference of the two moves, each the figure the pass makes, so exact (#1849).
                balance = _plus(_plus(held, booked, -1), pending, 1)
                if loan_in_credit(
                    is_manual=pot.is_manual, kind=pot.manual_account_kind, balance=balance
                ):
                    await reverse_pot_move(session, source, sign=-1)
                    source.moved_manual_account_id = None
                    source.moved_manual_minor_units = None
                    return
                _write(pot, balance)
                kept = to_minor(booked)
        target.moved_manual_account_id = pot_id
        target.moved_manual_minor_units = kept
    source.moved_manual_account_id = None
    source.moved_manual_minor_units = None


# A pass's question of a row it marks, asked again as it writes: a filing by hand fails it (#1982).
_UNMARKED = (
    Transaction.is_manual_override.is_(False),
    Transaction.is_internal_transfer.is_(False),
    Transaction.duplicate_of_id.is_(None),
)
#: A debit a run flagged as a transfer without its other leg (#2826, APP-14): the matcher's own flag,
#: no link, no pot it moved.
_ONE_SIDED_ROW = (
    Transaction.is_manual_override.is_(False),
    Transaction.is_internal_transfer.is_(True),
    Transaction.matched_transfer_id.is_(None),
    Transaction.moved_manual_account_id.is_(None),
    Transaction.duplicate_of_id.is_(None),
)


async def _write_if(
    session: AsyncSession, row: Transaction, still: Sequence[ColumnElement[bool]], **values: Any
) -> bool:
    """Write `values` on `row` only while it still answers `still`, and say whether it did: a pass
    reads its rows a while before it writes them, and a flush asks nothing (#1982)."""
    table = cast(Table, Transaction.__table__)
    written = cast(
        CursorResult[Any],
        await session.execute(update(table).where(table.c.id == row.id, *still).values(values)),
    )
    if written.rowcount != 1:
        return False
    for key, value in values.items():
        set_committed_value(row, key, value)
    return True


def _linked_to() -> ColumnElement[bool]:
    """Whether a visible row links to this one as its other leg (#2826, APP-9): a credit a run linked
    its debit to is taken, also for the next run. One list of the linked ids, not a lookup per credit:
    `matched_transfer_id` has no index, and a correlated lookup read the table once per confirmed
    credit. The `IS NOT NULL` keeps a NULL out of the list, where it would make every `NOT IN` unknown.

    A PENDING ROW HIDDEN BEHIND ITS BOOKING STILL HOLDS ITS PAIR (#2904). The booking takes over the
    pending row's flag, not its link (`same_booking._hand_over`), so the pair's link stays on the
    hidden row. Read as visible linkers only, the credit that hidden row links to was free again, and
    a rent of the same amount was linked to it. So a row is taken too when a hidden row links to it
    whose booking holds the transfer flag, or when it is the booking of a hidden row that is paired:
    the mirror of the walk's rule for a debit that took over a paired pending row (#2826, APP-14)."""
    linking = aliased(Transaction)
    booking = aliased(Transaction)
    hidden = aliased(Transaction)
    return or_(
        Transaction.id.in_(
            select(linking.matched_transfer_id).where(
                linking.matched_transfer_id.is_not(None),
                or_(
                    linking.duplicate_of_id.is_(None),
                    linking.duplicate_of_id.in_(
                        select(booking.id).where(booking.is_internal_transfer.is_(True))
                    ),
                ),
            )
        ),
        Transaction.id.in_(
            select(hidden.duplicate_of_id).where(
                hidden.duplicate_of_id.is_not(None), hidden.matched_transfer_id.is_not(None)
            )
        ),
    )


async def _link(session: AsyncSession, debit: Transaction, credit: Transaction) -> bool:
    """Link a pair, both legs or neither, and say whether it did. A credit the reader marked as a
    transfer keeps their flags and any link they made; it gets one only when it has none. A debit or
    a credit an earlier run flagged one-sided is linked as it stands (#2924), and a debit keeps its
    flag when the credit fails."""
    was_one_sided = debit.is_internal_transfer
    if not await _write_if(
        session,
        debit,
        _ONE_SIDED_ROW if was_one_sided else _UNMARKED,
        is_internal_transfer=True,
        matched_transfer_id=credit.id,
    ):
        return False
    if not credit.is_manual_override:
        linked = await _write_if(
            session,
            credit,
            _ONE_SIDED_ROW if credit.is_internal_transfer else _UNMARKED,
            is_internal_transfer=True,
            matched_transfer_id=debit.id,
        )
    else:
        marked = (
            Transaction.is_manual_override.is_(True),
            Transaction.is_internal_transfer.is_(True),
            Transaction.duplicate_of_id.is_(None),
            Transaction.matched_transfer_id.is_not_distinct_from(credit.matched_transfer_id),
        )
        linked = await _write_if(
            session, credit, marked, matched_transfer_id=credit.matched_transfer_id or debit.id
        )
    if not linked:
        await _write_if(
            session,
            debit,
            (Transaction.matched_transfer_id == credit.id,),
            is_internal_transfer=was_one_sided,
            matched_transfer_id=None,
        )
    return linked


async def _lower_second_links(session: AsyncSession) -> int:
    """Take down every second link the matcher wrote to one credit, and say how many (#2859, item 2).

    Before APP-9 (#2826) a credit the reader confirmed stayed a candidate after a debit was linked
    to it, and the next run linked a second debit of the same amount to it: a rent to a stranger
    left spending as a transfer. APP-9 writes no new one; this lowers the ones a ledger holds. Of
    the visible debits that link to one visible credit, the one the credit links back to keeps its
    pair; with no link back, the nearest day, then the lowest id, unless the reader linked one of
    them by hand, whose link stands. Lowered only: a link the matcher wrote (not the reader's own
    row) on a row that moved no pot (giving a move back is the unlink endpoint's work). The freed
    debit is unmarked again, as step 1b leaves a payment, and the walk below reads it this run.

    A pending debit hidden behind its booking holds its pair (`_linked_to`, #2904), so it counts as
    a debit that links to the credit when its booking took its flag and links nowhere itself, one
    leg with that booking (#2924): a rent a run linked to that credit before the pending row was
    read as holding it is a second link and comes down. A hidden row itself is never written.
    """
    booking = aliased(Transaction)
    shown_or_held = or_(
        Transaction.duplicate_of_id.is_(None),
        Transaction.duplicate_of_id.in_(
            select(booking.id).where(booking.is_internal_transfer.is_(True), booking.matched_transfer_id.is_(None))
        ),
    )
    taken_twice = (
        select(Transaction.matched_transfer_id)
        .where(
            Transaction.matched_transfer_id.is_not(None),
            shown_or_held,
            Transaction.amount < 0,
        )
        .group_by(Transaction.matched_transfer_id)
        .having(func.count() > 1)
    )
    credits = (
        await session.execute(
            select(Transaction)
            .where(
                Transaction.id.in_(taken_twice),
                Transaction.amount > 0,
                Transaction.duplicate_of_id.is_(None),
            )
            .options(*_LEAN_LOAD)
        )
    ).scalars().all()
    if not credits:
        return 0
    linking: dict[str | None, list[Transaction]] = defaultdict(list)
    for row in (
        await session.execute(
            select(Transaction)
            .where(
                Transaction.matched_transfer_id.in_([credit.id for credit in credits]),
                shown_or_held,
                Transaction.amount < 0,
            )
            .options(*_LEAN_LOAD)
        )
    ).scalars():
        linking[row.matched_transfer_id].append(row)

    def leg(row: Transaction) -> str:
        return row.duplicate_of_id or row.id

    lowered = 0
    for credit in credits:
        rows = linking.get(credit.id, [])
        if len({leg(row) for row in rows}) < 2:
            continue
        keep: str | None
        if (back := next((row for row in rows if row.id == credit.matched_transfer_id), None)) is not None:
            keep = leg(back)
        elif any(row.is_manual_override for row in rows):
            keep = None
        else:
            keep = leg(min(rows, key=lambda row: (abs((row.booking_date - credit.booking_date).days), row.id)))
        for row in rows:
            if (
                leg(row) == keep
                or row.duplicate_of_id is not None
                or row.is_manual_override
                or row.moved_manual_account_id is not None
            ):
                continue
            values: dict[str, Any] = {"is_internal_transfer": False, "matched_transfer_id": None}
            if row.category_id == CAT_INTERNAL:
                values["category_id"] = None
            still = (
                Transaction.matched_transfer_id == credit.id,
                Transaction.is_manual_override.is_(False),
                Transaction.is_internal_transfer.is_(True),
                Transaction.moved_manual_account_id.is_(None),
                Transaction.duplicate_of_id.is_(None),
            )
            if await _write_if(session, row, still, **values):
                lowered += 1
                # The rows, never the amount (#1722).
                logger.info("Second link to one credit lowered: %s (credit %s)", row.id, credit.id)
    return lowered


#: Day ranges per read of the legs in near legs out: SQLite nests each OR a level deeper, to 1,000.
_RANGES_PER_READ = 100


def _days_near(legs: Iterable[Transaction]) -> list[tuple[date, date]]:
    """The days within `HAND_LEG_WINDOW_DAYS` of a leg's booking day, as disjoint ranges, oldest
    first: one range for legs a few days apart, one per leg for legs months apart."""
    window = timedelta(days=HAND_LEG_WINDOW_DAYS)
    ranges: list[tuple[date, date]] = []
    for day in sorted({leg.booking_date for leg in legs}):
        if ranges and day - window <= ranges[-1][1] + timedelta(days=1):
            ranges[-1] = (ranges[-1][0], day + window)
        else:
            ranges.append((day - window, day + window))
    return ranges


async def _hand_legs_out(
    session: AsyncSession,
    pot_ids: set[str],
    *,
    incoming: bool = False,
    near: Sequence[Transaction] | None = None,
) -> dict[tuple[str | None, int], list[Transaction]]:
    """The pots' legs out the reader typed by hand that no row links yet (#2859, item 1), keyed by
    pot and amount in whole minor units: a `manual_` row, the reader's own, internal, linked to
    nothing and nothing linked to it. Typed by hand, they are few, so one read takes them all.
    With `incoming`, the legs in on the accounts given, IBAN or not (#2924). With `near`, only the
    legs of the opposite amount of one of those legs within `HAND_LEG_WINDOW_DAYS` of its day
    (#2965, item 4): a cash move the rule holds back never links, so a read from the oldest leg
    on would grow with history; read near each leg, it grows with the legs that can pair."""
    by_pot_amount: dict[tuple[str | None, int], list[Transaction]] = defaultdict(list)
    if not pot_ids:
        return by_pot_amount
    if near is None:
        reads: list[tuple[ColumnElement[bool], ...]] = [()]
    else:
        minors = {-leg.amount_minor for leg in near if leg.amount_minor is not None}
        ranges = _days_near(leg for leg in near if leg.amount_minor is not None)
        reads = [
            (
                Transaction.amount_minor.in_(minors),
                or_(*(Transaction.booking_date.between(lo, hi) for lo, hi in ranges[at : at + _RANGES_PER_READ])),
            )
            for at in range(0, len(ranges), _RANGES_PER_READ)
        ]
    for bounds in reads:
        hand_rows = (
            await session.execute(
                select(Transaction)
                .where(
                    Transaction.account_id.in_(pot_ids),
                    Transaction.amount > 0 if incoming else Transaction.amount < 0,
                    *bounds,
                    Transaction.id.startswith("manual_", autoescape=True),
                    Transaction.is_manual_override.is_(True),
                    Transaction.is_internal_transfer.is_(True),
                    Transaction.matched_transfer_id.is_(None),
                    Transaction.duplicate_of_id.is_(None),
                    ~_linked_to(),
                )
                .options(*_LEAN_LOAD)
            )
        ).scalars().all()
        for hand in hand_rows:
            if hand.amount_minor is not None:
                by_pot_amount[(hand.account_id, hand.amount_minor)].append(hand)
    return by_pot_amount


def _pair_hand_legs_out(
    waiting: list[tuple[Transaction, str]],
    hand_legs: dict[tuple[str | None, int], list[Transaction]],
    *,
    reserved_ids: set[str],
    account_names: dict[str, str | None],
    moved: bool = False,
) -> list[tuple[Transaction, Transaction]]:
    """The credits no pair path took, each with the hand-kept pot it names, paired with the pot's
    leg out the reader typed by hand (#2859, item 1), nearest day first over every pair: the
    outgoing side of `_pair_hand_legs`, with its rules. Within `HAND_LEG_WINDOW_DAYS` either way, in
    one currency, and never a hand row that names another account than the one the credit reached.
    Each pair is (the hand row, the credit). With `moved`, as `_pair_hand_legs` reads it."""
    options: list[tuple[int, date, str, str, Transaction, Transaction]] = []
    for credit, pot_id in waiting:
        by_move = moved and credit.moved_manual_minor_units is not None
        minor = credit.moved_manual_minor_units if by_move else credit.amount_minor
        if minor is None:
            continue
        own_name = _normalize_name(account_names.get(credit.account_id or ""))
        for hand in hand_legs.get((pot_id, -minor), []):
            distance = abs((hand.booking_date - credit.booking_date).days)
            named = _normalize_name(hand.counterparty_name)
            if (
                hand.id not in reserved_ids
                and distance <= HAND_LEG_WINDOW_DAYS
                and (by_move or _same_currency(credit, hand))
                and (named is None or named == own_name)
            ):
                options.append((distance, credit.booking_date, credit.id, hand.id, hand, credit))
    options.sort(key=lambda option: option[:4])
    pairs: list[tuple[Transaction, Transaction]] = []
    taken: set[str] = set()
    for *_, hand, credit in options:
        if hand.id in taken or credit.id in taken:
            continue
        taken.update((hand.id, credit.id))
        pairs.append((hand, credit))
    return pairs


async def _link_hand_leg_out(session: AsyncSession, hand: Transaction, credit: Transaction) -> bool:
    """Link the bank's credit to the pot's leg out the reader typed, both legs or neither, and say
    whether it did. The hand row keeps the reader's flags and gains the link only while it has none."""
    if not await _write_if(
        session, credit, _UNMARKED, is_internal_transfer=True, matched_transfer_id=hand.id
    ):
        return False
    still_unlinked = (
        Transaction.is_manual_override.is_(True),
        Transaction.is_internal_transfer.is_(True),
        Transaction.duplicate_of_id.is_(None),
        Transaction.matched_transfer_id.is_(None),
    )
    if await _write_if(session, hand, still_unlinked, matched_transfer_id=credit.id):
        return True
    await _write_if(
        session,
        credit,
        (Transaction.matched_transfer_id == hand.id,),
        is_internal_transfer=False,
        matched_transfer_id=None,
    )
    return False


async def _links_out_to_read_again(
    session: AsyncSession, pot_ids: set[str], *, reserved_ids: set[str]
) -> list[tuple[Transaction, Transaction]]:
    """The pots' legs out typed by hand that 4c or 4d linked to a bank credit, each with that credit,
    while another hand-kept account holds an unlinked leg in of the amount within
    `HAND_LEG_WINDOW_DAYS` (#2965, item 2): a leg in typed after the run that linked them. Only a
    link the matcher wrote: the credit is a bank row the reader never marked, that links back and
    moved no pot. Typed by hand, the legs are few, so the reads are too."""
    linked = [
        hand
        for hand in (
            await session.execute(
                select(Transaction)
                .where(
                    Transaction.account_id.in_(pot_ids),
                    Transaction.amount < 0,
                    Transaction.id.startswith("manual_", autoescape=True),
                    Transaction.is_manual_override.is_(True),
                    Transaction.is_internal_transfer.is_(True),
                    Transaction.matched_transfer_id.is_not(None),
                    Transaction.duplicate_of_id.is_(None),
                )
                .options(*_LEAN_LOAD)
            )
        ).scalars()
        if hand.id not in reserved_ids and hand.amount_minor is not None
    ]
    if not linked:
        return []
    legs_in = [
        leg
        for legs in (await _hand_legs_out(session, pot_ids, incoming=True, near=linked)).values()
        for leg in legs
    ]
    hands = [
        hand
        for hand in linked
        if any(
            leg.amount_minor == -cast(int, hand.amount_minor)
            and leg.account_id != hand.account_id
            and abs((leg.booking_date - hand.booking_date).days) <= HAND_LEG_WINDOW_DAYS
            for leg in legs_in
        )
    ]
    if not hands:
        return []
    credits = {
        credit.id: credit
        for credit in (
            await session.execute(
                select(Transaction)
                .where(
                    Transaction.id.in_({cast(str, hand.matched_transfer_id) for hand in hands}),
                    Transaction.amount > 0,
                    ~Transaction.id.startswith("manual_", autoescape=True),
                    Transaction.is_manual_override.is_(False),
                    Transaction.is_internal_transfer.is_(True),
                    Transaction.moved_manual_account_id.is_(None),
                    Transaction.duplicate_of_id.is_(None),
                )
                .options(*_LEAN_LOAD)
            )
        ).scalars()
    }
    return [
        (hand, credit)
        for hand in hands
        if (credit := credits.get(cast(str, hand.matched_transfer_id))) is not None
        and credit.id not in reserved_ids
        and credit.matched_transfer_id == hand.id
        and credit.amount_minor == -cast(int, hand.amount_minor)
    ]


async def _free_hand_leg_out(session: AsyncSession, hand: Transaction, credit: Transaction) -> bool:
    """Take down a link `_links_out_to_read_again` returned, both legs or neither, and say whether it
    did: the credit is unmarked again, as before 4c linked it, so a pass after this one reads it in
    the same run; the hand row keeps the reader's flags. Each written only while it still stands as
    it was read."""
    if not await _write_if(
        session,
        credit,
        (
            Transaction.matched_transfer_id == hand.id,
            Transaction.is_manual_override.is_(False),
            Transaction.is_internal_transfer.is_(True),
            Transaction.moved_manual_account_id.is_(None),
            Transaction.duplicate_of_id.is_(None),
        ),
        is_internal_transfer=False,
        matched_transfer_id=None,
    ):
        return False
    if await _write_if(
        session,
        hand,
        (Transaction.matched_transfer_id == credit.id, Transaction.duplicate_of_id.is_(None)),
        matched_transfer_id=None,
    ):
        return True
    await _write_if(
        session,
        credit,
        (*_UNMARKED, Transaction.matched_transfer_id.is_(None)),
        is_internal_transfer=True,
        matched_transfer_id=hand.id,
    )
    return False


#: A row the one-sided pass flagged and moved a hand-kept pot by (#2904): its own flag, no link.
_ONE_SIDED_MOVE = (
    Transaction.is_manual_override.is_(False),
    Transaction.is_internal_transfer.is_(True),
    Transaction.matched_transfer_id.is_(None),
    Transaction.moved_manual_account_id.is_not(None),
    Transaction.duplicate_of_id.is_(None),
)


async def _cash_moves_out(
    session: AsyncSession,
    hand_legs_out: Mapping[tuple[str | None, int], list[Transaction]],
    waiting_debits: list[tuple[Transaction, str]],
    waiting_credits: list[tuple[Transaction, str]],
    *,
    holder_ids: set[str],
    own_account_ids: set[str],
    reserved_ids: set[str],
    account_names: dict[str, str | None],
) -> set[str]:
    """The pots' legs out that moved cash to another hand-kept account, with their legs in there:
    the ids of both, which no bank row may pair with (#2924). Paired with a credit the bank booked
    in the same days (4c, 4d), the pot moved once for two moves and read that credit too high.

    A leg in on another hand-kept account answers for a leg out: of its amount and currency within
    `HAND_LEG_WINDOW_DAYS`, unlinked, unreserved, the leg in naming no account or the pot and the
    leg out naming no account or the leg in's account, while no bank debit is the leg in's own: none
    the walk or 4a paired it with, none APP-10's rules would pair it with (unflagged, or moved by
    the one-sided pass). One leg in answers for one leg out: first a leg out naming its account,
    then one with a credit it could be the copy of (each rival pot's nearest leg, as the data cannot
    tell which pot's is the cash), then one with none; then the nearest day. A leg with no credit
    may wait on one that has not booked yet, so it never frees a pot's leg that has one: where the
    data cannot tell, a pot reads lower, the safe side. A pot's leg in keeps pairing (4a, 4d), which
    reads it lower too."""
    legs_out = [hand for legs in hand_legs_out.values() for hand in legs if hand.id not in reserved_ids]
    if not any(_normalize_name(hand.counterparty_name) is None for hand in legs_out):
        return set()
    legs_in: dict[int, list[Transaction]] = defaultdict(list)
    for (_holder, minor), legs in (await _hand_legs_out(session, holder_ids, incoming=True, near=legs_out)).items():
        legs_in[minor].extend(leg for leg in legs if leg.id not in reserved_ids)
    options: list[tuple[Transaction, Transaction]] = []
    for hand in legs_out:
        named_out = _normalize_name(hand.counterparty_name)
        pot_name = _normalize_name(account_names.get(hand.account_id or ""))
        for leg in legs_in.get(-cast(int, hand.amount_minor), []):
            named_in = _normalize_name(leg.counterparty_name)
            if (
                leg.account_id != hand.account_id
                and abs((leg.booking_date - hand.booking_date).days) <= HAND_LEG_WINDOW_DAYS
                and _same_currency(leg, hand)
                and (named_in is None or named_in == pot_name)
                and (named_out is None or named_out == _normalize_name(account_names.get(leg.account_id or "")))
            ):
                options.append((hand, leg))
    if not any(_normalize_name(hand.counterparty_name) is None for hand, _leg in options):
        return set()

    copies: dict[tuple[str | None, int], list[Transaction]] = defaultdict(list)
    for _hand, leg in options:
        if leg not in copies[(leg.account_id, cast(int, leg.amount_minor))]:
            copies[(leg.account_id, cast(int, leg.amount_minor))].append(leg)
    minors = {minor for _holder, minor in copies} | {-minor for _holder, minor in copies}
    # A credit is within the window of a leg out, which is within it of its leg in.
    lo = min(leg.booking_date for _hand, leg in options) - timedelta(days=2 * HAND_LEG_WINDOW_DAYS)
    hi = max(leg.booking_date for _hand, leg in options) + timedelta(days=2 * HAND_LEG_WINDOW_DAYS)
    moved = [
        row
        for row in (
            await session.execute(
                select(Transaction)
                .where(
                    *_ONE_SIDED_MOVE,
                    Transaction.account_id.in_(own_account_ids),
                    Transaction.moved_manual_account_id.in_(
                        {holder for holder, _minor in copies} | {hand.account_id for hand, _leg in options}
                    ),
                    or_(Transaction.amount_minor.in_(minors), Transaction.moved_manual_minor_units.in_(minors)),
                    Transaction.booking_date.between(lo, hi),
                    ~Transaction.id.startswith("manual_", autoescape=True),
                    ~_linked_to(),
                )
                .options(*_LEAN_LOAD)
            )
        ).scalars()
        if row.id not in reserved_ids
    ]

    # The legs in a bank debit pays, by APP-10's rules, one debit for one leg.
    banked = {
        leg.id
        for _debit, leg in _pair_hand_legs(
            [(debit, pot) for debit, pot in waiting_debits if debit.id not in reserved_ids],
            copies,
            reserved_ids=reserved_ids,
            account_names=account_names,
        )
    }
    banked.update(
        leg.id
        for _debit, leg in _pair_hand_legs(
            [(row, cast(str, row.moved_manual_account_id)) for row in moved if row.amount < 0],
            copies,
            reserved_ids=reserved_ids | banked,
            account_names=account_names,
            moved=True,
        )
    )

    def copy_of_a_credit(hand: Transaction) -> bool:
        """A bank credit 4c or 4d could pair this leg out with, by `_pair_hand_legs_out`'s rules."""
        named = _normalize_name(hand.counterparty_name)
        credits = [
            *(
                (credit, credit.amount_minor)
                for credit, pot in waiting_credits
                if pot == hand.account_id and _same_currency(credit, hand)
            ),
            *(
                (row, row.moved_manual_minor_units if row.moved_manual_minor_units is not None else row.amount_minor)
                for row in moved
                if row.amount > 0 and row.moved_manual_account_id == hand.account_id
            ),
        ]
        return any(
            credit.id not in reserved_ids
            and minor == -cast(int, hand.amount_minor)
            and abs((credit.booking_date - hand.booking_date).days) <= HAND_LEG_WINDOW_DAYS
            and (named is None or named == _normalize_name(account_names.get(credit.account_id or "")))
            for credit, minor in credits
        )

    def rank(hand: Transaction) -> int:
        if _normalize_name(hand.counterparty_name) is not None:
            return 0
        return 1 if copy_of_a_credit(hand) else 2

    ranked = sorted(
        (
            (rank(hand), abs((leg.booking_date - hand.booking_date).days), hand.booking_date, hand.id, leg.id),
            hand,
            leg,
        )
        for hand, leg in options
        if leg.id not in banked
    )
    taken: set[str] = set()
    for (order, *_), hand, leg in ranked:
        if hand.id in taken or leg.id in taken:
            continue
        if order != 1:
            taken.update((hand.id, leg.id))
            continue
        # Legs out on several pots, each with a credit it could be the copy of: the data cannot tell
        # which is the cash move, so each pot's nearest leg is (a pot reads low, never high).
        rivals = [(h, k) for (o, *_), h, k in ranked if o == 1 and k is leg and h.id not in taken]
        pots_seen: set[str | None] = set()
        for rival, _leg in rivals:
            if rival.account_id not in pots_seen:
                pots_seen.add(rival.account_id)
                taken.add(rival.id)
        taken.add(leg.id)
    return taken


async def _link_and_give_back(session: AsyncSession, row: Transaction, hand: Transaction) -> bool:
    """Link a bank row the one-sided pass moved a pot by to the pot's leg the reader typed by hand
    afterwards, give the pot that move back, and say whether it linked (#2904). The hand row moved
    the pot itself, so the pot counted the money twice; linking the legs by hand gives the move back
    the same way (#2273): once, converted as the pass made it, nothing from before the balance the
    reader last stated, never a hand-kept loan into credit. With no rate to convert it the pot keeps
    the move and the row its record of it. Both legs or neither, each written only while it still
    stands as it was read."""
    pot_id = row.moved_manual_account_id
    if pot_id is None or await would_lift_a_loan_into_credit(session, row, sign=-1, pot_only=True):
        return False
    if not await _write_if(
        session, row, (*_ONE_SIDED_MOVE, Transaction.moved_manual_account_id == pot_id), matched_transfer_id=hand.id
    ):
        return False
    still_unlinked = (
        Transaction.is_manual_override.is_(True),
        Transaction.is_internal_transfer.is_(True),
        Transaction.duplicate_of_id.is_(None),
        Transaction.matched_transfer_id.is_(None),
    )
    if not await _write_if(session, hand, still_unlinked, matched_transfer_id=row.id):
        await _write_if(session, row, (Transaction.matched_transfer_id == hand.id,), matched_transfer_id=None)
        return False
    if await reverse_pot_move(session, row, sign=-1):
        await _write_if(
            session,
            row,
            (Transaction.matched_transfer_id == hand.id, Transaction.moved_manual_account_id == pot_id),
            moved_manual_account_id=None,
            moved_manual_minor_units=None,
        )
    return True


async def match_internal_transfers(
    session: AsyncSession,
    *,
    timeframe_days: int | None = None,
    adjust_manual_balances: bool = True,
) -> int:
    """
    Scan all unmatched debit bookings to own accounts and link the
    corresponding credit booking on the counterparty account.

    Parameters
    ----------
    session:
        Active async database session (no autocommit expected).
    timeframe_days:
        Maximum booking-day delay between debit and credit.
        Default: ``settings.TRANSFER_MATCH_WINDOW_DAYS`` (2).

    Returns
    -------
    int
        Number of newly found matches (pairs count as 1, one-sided matches as 1, a payment
        service's funding link as 1).
    """
    settings = get_settings()
    window = timeframe_days if timeframe_days is not None else settings.TRANSFER_MATCH_WINDOW_DAYS

    # 1. All active own accounts (normalized IBAN + name index)
    iban_result = await session.execute(
        select(
            Account.id,
            Account.iban,
            Account.name,
            Account.is_manual,
            Account.settlement_iban,
            Account.manual_account_kind,
        )
        .where(
            Account.is_active.is_(True),
            Account.is_own_account.is_(True),
        )
        .order_by(Account.id)
    )
    iban_rows = iban_result.all()
    own_ibans: set[str] = set()
    iban_to_account_id: dict[str, str] = {}
    account_ibans: dict[str, str] = {}
    account_names: dict[str, str | None] = {}
    name_to_account_ids: dict[str, list[str]] = {}
    manual_account_ids: set[str] = set()
    # The KIND per account id, kept for the balance-adjust guard at the bottom of this function
    # (#594). It is read here and nowhere else: the row already carries it, and the alternative was
    # a second SELECT inside the one-sided loop — one per leg.
    account_kinds: dict[str, str | None] = {}
    # EVERY CARD A SETTLEMENT IBAN PAYS (#1553). Two cards from one issuer share one IBAN, and the
    # payment is now paired or it is spending, so the first card alone would leave the other card's
    # payment beside its purchases.
    settlement_card_ids: dict[str, set[str]] = defaultdict(set)
    for account_id, iban, account_name, is_manual, settlement_iban, account_kind in iban_rows:
        account_kinds[account_id] = account_kind
        if is_manual:
            manual_account_ids.add(account_id)
        # A CARD'S SETTLEMENT IBAN RESOLVES TO THE CARD (#410). The monthly payment leaves the
        # current account towards the ISSUER's collection account, so its counterparty is a party
        # the household does not hold and no rule below could ever resolve it — the two legs then
        # stood as two separate expenses. This is the one fact that was missing, and it is stated
        # by the reader rather than guessed from an amount. It is registered BEFORE the account's
        # own IBAN and never into `account_ibans`, because it identifies who to PAY the card, not
        # the card itself: using it as the debit-side cross-reference would compare a purchase
        # against the issuer instead of against the card.
        normalized_settlement = _normalize_iban(settlement_iban)
        # THE EFFECT FOLLOWS THE KIND (#416). The stored settlement IBAN is a fact about a CARD;
        # retyping the account away from card must stop it from classifying payments to that
        # counterparty as internal — otherwise the fact keeps working invisibly, because the
        # control that could clear it only renders on card rows (the state-owns-its-control
        # lesson, on the matcher this time). The COLUMN is deliberately kept: retyping back
        # restores the answered settlement instead of losing it, so the whole retype round-trip
        # stays live-recomputed and reversible — which is the designer's condition for a plain
        # consequence line instead of a confirmation dialog.
        if normalized_settlement and account_kind == "card":
            own_ibans.add(normalized_settlement)
            iban_to_account_id.setdefault(normalized_settlement, account_id)
            settlement_card_ids[normalized_settlement].add(account_id)
        normalized = _normalize_iban(iban)
        if not normalized:
            continue
        own_ibans.add(normalized)
        iban_to_account_id[normalized] = account_id
        account_ibans[account_id] = normalized

        normalized_name = _normalize_name(account_name)
        account_names[account_id] = normalized_name
        if normalized_name is None:
            continue
        name_to_account_ids.setdefault(normalized_name, []).append(account_id)

    own_account_ids = set(account_ibans.keys())
    # An IBAN the household holds is an account, not an issuer: it wins the index above, and here.
    for own_iban in account_ibans.values():
        settlement_card_ids.pop(own_iban, None)

    # A CARD'S NUMBER IS NEVER READ OUT OF A DESCRIPTION (#1552, the owner's decision of 25
    # September 2026). A hand-kept card made from an ICS statement carries the customer number
    # where an IBAN goes, and the text fallback below found it in any row whose description names
    # it: a payment to the issuer became a transfer to the card by the text alone, one-sided or
    # paired within the transfer window, where ADR-0037 pairs a settlement only through the card's
    # settlement IBAN. So the fallback skips a card's identifier that is no IBAN — that number, as
    # decided, and nothing wider: a card with a real IBAN is read as before. The names are read
    # as before too, and `account_ibans` keeps the card for the cross-reference.
    text_ibans = {
        account_id: iban
        for account_id, iban in account_ibans.items()
        if account_kinds.get(account_id) != card_balance.CARD_KIND or _IBAN_SHAPE.fullmatch(iban)
    }

    if not own_ibans:
        return 0

    # 1b. A SETTLEMENT FLAG WITHOUT ITS OTHER HALF COMES DOWN (#1553, ADR-0037). Until the owner's
    #     decision (a) of 25 September 2026 the one-sided pass below flagged every payment to a
    #     card's settlement IBAN, whether or not the card held a row of it. Such a payment is
    #     spending, as a bank row to PayPal with nothing beside it is (#1395). A row the reader
    #     marked keeps its mark and a paired row keeps its pair. Lowered before the pair path, so
    #     a payment freed here pairs in the same run when the card's row is there.
    settlement_lowered = 0
    if settlement_card_ids:
        flagged_alone = (
            await session.execute(
                select(Transaction)
                .where(
                    Transaction.is_internal_transfer.is_(True),
                    Transaction.is_manual_override.is_(False),
                    Transaction.matched_transfer_id.is_(None),
                    Transaction.duplicate_of_id.is_(None),
                    Transaction.counterparty_iban.is_not(None),
                )
                .options(*_LEAN_LOAD)
            )
        ).scalars().all()
        for row in flagged_alone:
            if _normalize_iban(row.counterparty_iban) not in settlement_card_ids:
                continue
            row.is_internal_transfer = False
            if row.category_id == CAT_INTERNAL:
                row.category_id = None
            settlement_lowered += 1
        if settlement_lowered:
            await session.flush()

    # 1c. A SECOND LINK TO ONE CREDIT COMES DOWN (#2859, item 2): written before APP-9, it kept a
    #     rent out of spending until the reader relinked it. Before the walk, so a debit freed here
    #     pairs in the same run when its own credit is there.
    await _lower_second_links(session)

    # 2. All unmatched debit bookings to own accounts, walked a batch at a time below
    debits = (
        select(Transaction)
        .where(
            Transaction.amount < 0,
            Transaction.is_internal_transfer.is_(False),
            Transaction.is_manual_override.is_(False),
            Transaction.duplicate_of_id.is_(None),
        )
        .options(*_LEAN_LOAD)
    )
    # And after them, a debit an earlier run flagged one-sided (#2826, APP-14): its other leg may
    # sync a run later, and unwalked it was never paired, so a credit with no counterparty stayed
    # income. Walked after the unflagged debits, it takes no credit one of them pairs with; not one
    # that moved a hand-kept pot, whose move is the transfer's other side. Nor a booking that took
    # over a pending row already paired (`same_booking._hand_over` hands on the flag, not the link):
    # the hidden pending row holds its pair, and walked, the booking took another credit.
    paired_pending = aliased(Transaction)
    one_sided_debits = (
        Transaction.amount < 0,
        *_ONE_SIDED_ROW,
        Transaction.id.not_in(
            select(paired_pending.duplicate_of_id).where(
                paired_pending.duplicate_of_id.is_not(None),
                paired_pending.matched_transfer_id.is_not(None),
            )
        ),
    )

    # Preload every candidate credit leg once and index it in memory, instead of issuing one
    # credit-lookup SELECT per debit (an O(debits) N+1). A credit leg is any own-account
    # positive-amount booking that is either unmatched-and-unlocked, or a manual override the user
    # already confirmed internal. Bucket by (account_id, amount in whole minor units) and by the
    # amount alone (for the reverse-cross-reference fallback): the twin is the key itself, so a
    # bucket holds exactly the credits of that amount (#1849), and the currency is checked inside it.
    # NOTE: the in-loop guard `candidate.is_internal_transfer and not candidate.is_manual_override`
    # (in the ranking loop below) is only redundant AS LONG AS this WHERE stands — edit one, and
    # the other goes live. Owner-confirmed rule (#170 Step-2): a credit is a candidate when it is
    # normal/unprocessed OR user-confirmed internal; the other two flag combos never match.
    # A confirmed credit only while no row links to it (#2826, APP-9): linked to its debit by one
    # run, it was a candidate again for the next, which linked a second debit of the same amount to
    # it. A link the reader made FROM the credit does not take it (`_link` keeps theirs). And a
    # credit an earlier run flagged one-sided, while nothing links to it (#2924): its debit may sync
    # a run later, and outside the pool the two stayed one-sided for good.
    credit_flag = (
        (Transaction.is_internal_transfer.is_(False) & Transaction.is_manual_override.is_(False))
        | (
            Transaction.is_internal_transfer.is_(True)
            & Transaction.is_manual_override.is_(True)
            & ~_linked_to()
        )
        | (and_(*_ONE_SIDED_ROW) & ~_linked_to())
    )
    credit_pool = (
        await session.execute(
            select(Transaction)
            .where(
                Transaction.account_id.in_(own_account_ids),
                Transaction.amount > 0,
                credit_flag,
                Transaction.duplicate_of_id.is_(None),
            )
            .options(*_LEAN_LOAD)
        )
    ).scalars().all()
    credits_by_acct_amount: dict[tuple[str | None, int], list[Transaction]] = defaultdict(list)
    credits_by_amount: dict[int, list[Transaction]] = defaultdict(list)
    for credit_txn in credit_pool:
        # A twin no trigger could write is no amount: such a row pairs with nothing.
        if credit_txn.amount_minor is None:
            continue
        credits_by_acct_amount[(credit_txn.account_id, credit_txn.amount_minor)].append(credit_txn)
        credits_by_amount[credit_txn.amount_minor].append(credit_txn)

    # Preload the manual-override "explicitly NOT internal" bookings that block a one-sided match,
    # indexed by account, currency and whole minor units (was one SELECT per one-sided txn in the
    # pass below). The currency is in the key: a figure in minor units means nothing without it, and
    # the same figure in another currency is not the same money (#1343, #1849).
    manual_block_by_key: dict[tuple[str | None, str, int], list[date]] = defaultdict(list)
    for block_acct, block_currency, block_minor, block_date in (
        await session.execute(
            select(
                Transaction.account_id,
                Transaction.currency,
                Transaction.amount_minor,
                Transaction.booking_date,
            ).where(
                Transaction.is_manual_override.is_(True),
                Transaction.is_internal_transfer.is_(False),
                Transaction.duplicate_of_id.is_(None),
                Transaction.amount_minor.is_not(None),
            )
        )
    ).all():
        manual_block_by_key[(block_acct, _code(block_currency), block_minor)].append(block_date)

    matched_pair_count = 0
    reserved_ids: set[str] = set()
    # The debits the walk paired with nothing that name one hand-kept pot (#2826, APP-10).
    hand_leg_waiting: list[tuple[Transaction, str]] = []
    # A debit that resolves to no own account (a stranger's IBAN, or none and no own name) finds a
    # credit only by the reverse cross-reference below. It waits until every debit that names an own
    # account has taken its credit (#2826, APP-8): first in the walk, a rent paid to a stranger took
    # the savings credit of the real transfer made the same day. Those that waited keep walk order.
    deferred: list[Transaction] = []

    # A one-sided debit is walked only when its key differs from the one it holds, and gets the key
    # when no credit of its amount went to a pair of this run (`_WALK_KEY_COLUMNS`): a pair changes
    # the flags a walk reads on the credit it takes.
    walk_context = _digest(_WALK_CODE, window, CARD_SETTLEMENT_WINDOW_DAYS, [tuple(r) for r in iban_rows])
    buckets: dict[int, bytes] = {}

    def walk_key(row: Any) -> str:
        minor = row.amount_minor
        if minor is not None and minor not in buckets:
            buckets[minor] = _bucket_digest(credits_by_amount.get(-minor, []))
        return _walk_key(walk_context, buckets.get(minor, b""), row)

    walk_keys: dict[str, str] = {}
    found_nothing: list[dict[str, str]] = []

    async def walked_then_deferred() -> AsyncIterator[tuple[Transaction, bool]]:
        async for row in _walk(session, debits):
            yield row, False
        listed = (
            await session.execute(
                select(*_WALK_KEY_COLUMNS, Transaction.one_sided_walk_key).where(*one_sided_debits)
            )
        ).all()
        async for row in _rows(session, [row.id for row in listed if row.one_sided_walk_key != walk_key(row)]):
            walk_keys[row.id] = walk_key(row)
            yield row, False
        for row in deferred:
            yield row, True

    async for debit, second_round in walked_then_deferred():
        if debit.id in reserved_ids:
            continue

        normalized_counterparty_iban = _normalize_iban(debit.counterparty_iban)
        normalized_counterparty_name = _normalize_name(debit.counterparty_name)

        settled_cards = settlement_card_ids.get(normalized_counterparty_iban or "", set())
        target_account_ids: set[str] = set(settled_cards)
        if not target_account_ids and normalized_counterparty_iban is not None:
            counterparty_account_id = iban_to_account_id.get(normalized_counterparty_iban)
            if counterparty_account_id is not None:
                target_account_ids.add(counterparty_account_id)

        # Fallback: some providers do not send a counterparty IBAN,
        # but do send an account name that matches an own account.
        # ONLY when they send none (#1625): an IBAN that is present and not ours names the party
        # the money went to, and an own account that shares that party's name is not it.
        if (
            not target_account_ids
            and normalized_counterparty_iban is None
            and normalized_counterparty_name is not None
        ):
            candidate_ids = name_to_account_ids.get(normalized_counterparty_name, [])
            if len(candidate_ids) == 1:
                target_account_ids.add(candidate_ids[0])
            elif len(candidate_ids) > 1:
                # R1 (owner-confirmed): never guess between same-named accounts — a silent
                # wrong match is worse than a visible missed match. Surface the skip.
                logger.info(
                    "transfer_matcher: name-fallback skipped for %s — %d own accounts share "
                    "the counterparty name (ambiguous)",
                    debit.id,
                    len(candidate_ids),
                )

        # Fallback: providers sometimes put the IBAN/account name only in free text.
        if not target_account_ids:
            text_candidate_ids = _resolve_target_accounts_from_text(
                counterparty_name=debit.counterparty_name,
                description=debit.description,
                account_ibans=text_ibans,
                account_names=account_names,
            )
            if len(text_candidate_ids) == 1:
                target_account_ids.update(text_candidate_ids)

        target_account_ids.discard(debit.account_id)

        # Fetch the debit account IBAN (needed for the cross-reference)
        debit_iban = account_ibans.get(debit.account_id)
        if debit_iban is None:
            continue

        debit_account_name = account_names.get(debit.account_id)

        # A twin no trigger could write is no amount, and no credit is the same amount as it.
        if debit.amount_minor is None:
            continue
        expected_minor = -debit.amount_minor
        reach = CARD_SETTLEMENT_WINDOW_DAYS if settled_cards else window
        window_start = debit.booking_date - timedelta(days=reach)
        window_end = debit.booking_date + timedelta(days=reach)

        # 3. Find a matching credit on the counterparty account.
        #    - Primarily via IBAN/name resolution of the debit counterparty
        #    - Fallback via reverse cross-reference (credit.counterparty_iban == debit_iban)
        #
        # Manual-override credits ARE included here if they already have
        # `is_internal_transfer=True`: the user has explicitly confirmed that
        # the credit side is internal, so the corresponding debit may be
        # linked to it. In that case we do not mutate the credit (see step 4)
        # because the user has already set it as desired.
        # The same amount is the same whole number of minor units of one currency (#1849): €10.00
        # and €10.01 are a cent apart and NOT paired, and an amount is on its currency's grid, so
        # there is no sub-cent drift for a tolerance to absorb.
        credit_candidates: list[Transaction]
        if target_account_ids:
            # Primary: credits on the resolved counterparty account(s), from the index.
            credit_candidates = [
                c
                for acct_id in target_account_ids
                for c in credits_by_acct_amount.get((acct_id, expected_minor), [])
                if c.id != debit.id
                and window_start <= c.booking_date <= window_end
                and _same_currency(c, debit)
            ]
        else:
            # Fallback: reverse cross-reference on any other own account.
            credit_candidates = [
                c
                for c in credits_by_amount.get(expected_minor, [])
                if c.account_id != debit.account_id
                and window_start <= c.booking_date <= window_end
                and _same_currency(c, debit)
                and c.counterparty_iban is not None
                and _normalize_iban(c.counterparty_iban) == debit_iban
                # A credit flagged one-sided waits for a debit that names nothing (#2924): a rent
                # to a stranger's IBAN, or a card payment that names only the shop, never takes it.
                and (
                    c.is_manual_override
                    or not c.is_internal_transfer
                    or (normalized_counterparty_iban is None and normalized_counterparty_name is None)
                )
            ]
            if credit_candidates and not second_round:
                deferred.append(debit)
                continue

        ranked_candidates: list[tuple[tuple[int, int, str], Transaction]] = []
        for candidate in credit_candidates:
            if candidate.id in reserved_ids:
                continue
            # An already-internal manual-override credit may be linked;
            # only a non-override candidate carrying the internal flag must
            # still be excluded here. Unreachable — but only as long as the
            # `credit_flag` WHERE that builds the credit pool (above) is
            # unchanged: relax that filter and this guard goes live. Kept as
            # the double safety net; its mutants are equivalent-while-the-
            # WHERE-holds (#170 Step-2 triage). A credit flagged one-sided
            # with no link and no pot it moved is in the pool (#2924).
            if (
                candidate.is_internal_transfer
                and not candidate.is_manual_override
                and (candidate.matched_transfer_id is not None or candidate.moved_manual_account_id is not None)
            ):  # pragma: no mutate
                continue

            candidate_counterparty_iban = _normalize_iban(candidate.counterparty_iban)
            if candidate_counterparty_iban is not None and candidate_counterparty_iban != debit_iban:
                # If the provider explicitly gives a counterparty IBAN, it must match.
                continue

            candidate_counterparty_name = _normalize_name(candidate.counterparty_name)

            if candidate_counterparty_iban == debit_iban:
                rank = 0
            elif candidate_counterparty_name and debit_account_name and candidate_counterparty_name == debit_account_name:
                rank = 1
            elif candidate_counterparty_iban is None:
                rank = 2
            else:
                # Unreachable: the guard ~20 lines up `continue`s any candidate whose
                # counterparty-IBAN is not None and != debit_iban, so by here it is either
                # == debit_iban (rank 0) or None (rank 1/2). A LOUD invariant, not a silent
                # rank — removing it would leave `rank` unbound if that guard is ever relaxed,
                # silently admitting a contradictory-counterparty-IBAN false match (triage K3).
                raise AssertionError("transfer_matcher: contradictory counterparty-IBAN reached candidate ranking")  # pragma: no mutate

            date_distance = abs((candidate.booking_date - debit.booking_date).days)
            ranked_candidates.append(((rank, date_distance, candidate.id), candidate))

        ranked_candidates.sort(key=lambda item: item[0])
        if len(ranked_candidates) > 1 and ranked_candidates[0][0][:2] == ranked_candidates[1][0][:2]:
            # K2 (owner-confirmed): a full rank+date-distance tie is decided by lowest id —
            # deterministic, but still a guess between equally plausible legs. Surface it,
            # mirroring the R1 don't-guess-silently decision.
            logger.info(
                "transfer_matcher: rank+date tie between %s and %s for debit %s — picking lowest id",
                ranked_candidates[0][1].id,
                ranked_candidates[1][1].id,
                debit.id,
            )
        credit = ranked_candidates[0][1] if ranked_candidates else None

        if credit is None:
            if len(target_account_ids) == 1 and (pot_id := next(iter(target_account_ids))) in manual_account_ids:
                hand_leg_waiting.append((debit, pot_id))
            elif debit.id in walk_keys and not any(c.id in reserved_ids for c in credits_by_amount.get(expected_minor, [])):
                found_nothing.append({"b_id": debit.id, "b_key": walk_keys[debit.id]})
            continue

        # 4. Link the pair. Two legs left unlinked wait for the next round, in every pass below too.
        reserved_ids.update((debit.id, credit.id))
        if not await _link(session, debit, credit):
            continue
        matched_pair_count += 1

        # The two rows, never the amount (#1722).
        logger.debug("Internal transfer linked: %s ↔ %s", debit.id, credit.id)

    if found_nothing:
        # Not a change of the row: `updated_at` stays, so nothing re-sorts it (`account_rematch`).
        table = cast(Table, Transaction.__table__)
        await session.execute(
            update(table)
            .where(table.c.id == bindparam("b_id"), *_ONE_SIDED_ROW)
            .values(one_sided_walk_key=bindparam("b_key"), updated_at=table.c.updated_at),
            found_nothing,
        )

    # 4a. A pot's leg the reader typed by hand, and the bank's leg of it a weekend later (#2826, APP-10).
    for debit, credit in _pair_hand_legs(
        hand_leg_waiting,
        credits_by_acct_amount,
        reserved_ids=reserved_ids,
        account_names=account_names,
    ):
        reserved_ids.update((debit.id, credit.id))
        if not await _link(session, debit, credit):
            continue
        matched_pair_count += 1
        logger.debug("Internal transfer linked to a leg typed by hand: %s ↔ %s", debit.id, credit.id)

    # 4b. Two own accounts that carry no IBAN (#1795): the pair path above needs one somewhere.
    matched_pair_count += await _match_without_iban(
        session, iban_rows=iban_rows, window=window, reserved_ids=reserved_ids
    )

    def named_account(row: Transaction) -> str | None:
        """The one own account a row's counterparty names, other than the row's own: the one-sided
        pass's rule (step 5), read by the pass that pairs a pot's leg out typed by hand too."""
        counterparty_iban = _normalize_iban(row.counterparty_iban)
        if counterparty_iban is not None:
            named = iban_to_account_id.get(counterparty_iban)
        else:
            named = None
            # The name is read only when there is no counterparty IBAN (#1625), for the reason the
            # free-text fallback below gives: a present-but-non-own IBAN means external. A payment
            # to a stranger's IBAN under the name of a hand-kept pot moved that pot's balance.
            counterparty_name = _normalize_name(row.counterparty_name)
            if counterparty_name is not None:
                candidate_ids = name_to_account_ids.get(counterparty_name, [])
                if len(candidate_ids) == 1:
                    named = candidate_ids[0]
            # Free-text matching is a fallback ONLY when there is no counterparty
            # IBAN. A present-but-non-own counterparty IBAN means the transaction
            # is external (e.g. a SEPA direct debit from NS whose description merely
            # contains the account-holder's own name) — fuzzy text matching there
            # produces false internal transfers.
            if named is None:
                text_candidate_ids = _resolve_target_accounts_from_text(
                    counterparty_name=row.counterparty_name,
                    description=row.description,
                    account_ibans=text_ibans,
                    account_names=account_names,
                )
                if len(text_candidate_ids) == 1:
                    named = next(iter(text_candidate_ids))
        return None if named == row.account_id else named

    # 4c. A pot's leg OUT the reader typed by hand, and the bank's credit of it (#2859, item 1): the
    # walk reads unmarked debits only, so the hand row is no debit of it, and unpaired, the one-sided
    # pass below moved the pot a second time by the credit. After every pair path, so a debit the
    # bank booked takes its credit first. Only a credit that pass would move a pot by.
    holder_ids = {pot for pot in manual_account_ids if account_kinds.get(pot) != card_balance.CARD_KIND}
    hand_legs_out = await _hand_legs_out(session, holder_ids)
    hand_amounts_out = {-minor for _pot, minor in hand_legs_out}
    waiting_credits: list[tuple[Transaction, str]] = []
    for credit_txn in credit_pool if hand_legs_out else ():
        if (
            credit_txn.amount_minor not in hand_amounts_out
            or credit_txn.id in reserved_ids
            or credit_txn.is_manual_override
            or credit_txn.is_internal_transfer
            or credit_txn.id.startswith("manual_")
            or credit_txn.moved_manual_account_id is not None
            or _normalize_iban(credit_txn.counterparty_iban) in settlement_card_ids
        ):
            continue
        if (pot_id := named_account(credit_txn)) is not None:
            waiting_credits.append((credit_txn, pot_id))
    # A cash move to another hand-kept account is no bank row's copy: 4c and 4d leave it (#2924).
    # A leg 4c or 4d linked before the leg in was typed is read as if the two were free (#2965, item
    # 2), so the rule decides as it would have with every leg typed before the run: a leg it takes
    # comes off its credit, which a second leg of the pot may pair with below, or the one-sided pass
    # moves the pot by. Only in a run that moves pots: freed in one that does not (a reset's), the
    # credit would be flagged one-sided with no move, and no later run reads it again.
    linked_out = [
        (hand, credit)
        for hand, credit in (
            await _links_out_to_read_again(session, holder_ids, reserved_ids=reserved_ids)
            if adjust_manual_balances
            else ()
        )
        if credit.account_id in own_account_ids
        and _normalize_iban(credit.counterparty_iban) not in settlement_card_ids
        and named_account(credit) == hand.account_id
    ]
    rule_legs_out: dict[tuple[str | None, int], list[Transaction]] = defaultdict(list)
    for key, legs in hand_legs_out.items():
        rule_legs_out[key].extend(legs)
    for hand, _credit in linked_out:
        rule_legs_out[(hand.account_id, cast(int, hand.amount_minor))].append(hand)
    cash_moves = await _cash_moves_out(
        session,
        rule_legs_out,
        hand_leg_waiting,
        [*waiting_credits, *((credit, cast(str, hand.account_id)) for hand, credit in linked_out)],
        holder_ids=holder_ids,
        own_account_ids=own_account_ids,
        reserved_ids=reserved_ids,
        account_names=account_names,
    )
    reserved_ids.update(cash_moves)
    for hand, credit in linked_out:
        if hand.id in cash_moves and await _free_hand_leg_out(session, hand, credit):
            waiting_credits.append((credit, cast(str, hand.account_id)))
            # The rows, never the amount (#1722).
            logger.debug("Leg out typed by hand freed for a cash move: %s (credit %s)", hand.id, credit.id)
    for hand, credit in _pair_hand_legs_out(
        waiting_credits, hand_legs_out, reserved_ids=reserved_ids, account_names=account_names
    ):
        reserved_ids.update((hand.id, credit.id))
        if not await _link_hand_leg_out(session, hand, credit):
            continue
        matched_pair_count += 1
        logger.debug("Internal transfer linked to a leg out typed by hand: %s ↔ %s", hand.id, credit.id)

    # 4d. THE BANK'S LEG BOOKED BEFORE THE ONE TYPED BY HAND (#2904). 4a and 4c pair a hand row typed
    # before the bank's leg syncs. Synced first, the bank's leg was flagged one-sided by the pass
    # below and moved the pot, and the reader's hand row then moved it again: a pot of 1,000 that
    # paid out 100 read 800. Such a row, still unlinked and moved by the pot a hand leg of its amount
    # waits on, is paired with that hand leg by the same rules, and the pot gets the move back. Read
    # at the move's own figure, in the pot's currency, so a pot in another currency pairs (#2924).
    hand_legs_in: dict[tuple[str | None, int], list[Transaction]] = {
        key: [credit for credit in credits if _booked_by_hand(credit)]
        for key, credits in credits_by_acct_amount.items()
        if key[0] in manual_account_ids and account_kinds.get(key[0]) != card_balance.CARD_KIND
    }
    hand_minors = {
        (pot, minor)
        for legs in (hand_legs_out, hand_legs_in)
        for (pot, minor), rows in legs.items()
        if any(row.id not in reserved_ids for row in rows)
    }
    if hand_minors:
        moved_rows = (
            await session.execute(
                select(Transaction)
                .where(
                    *_ONE_SIDED_MOVE,
                    Transaction.account_id.in_(own_account_ids),
                    Transaction.moved_manual_account_id.in_({pot for pot, _minor in hand_minors}),
                    or_(
                        Transaction.amount_minor.in_({-minor for _pot, minor in hand_minors}),
                        Transaction.moved_manual_minor_units.in_({-minor for _pot, minor in hand_minors}),
                    ),
                    ~Transaction.id.startswith("manual_", autoescape=True),
                    ~_linked_to(),
                )
                .options(*_LEAN_LOAD)
            )
        ).scalars().all()
        moved_out = [(row, cast(str, row.moved_manual_account_id)) for row in moved_rows if row.amount > 0]
        moved_in = [(row, cast(str, row.moved_manual_account_id)) for row in moved_rows if row.amount < 0]
        later_pairs = [
            *_pair_hand_legs_out(
                moved_out, hand_legs_out, reserved_ids=reserved_ids, account_names=account_names, moved=True
            ),
            *(
                (credit, debit)
                for debit, credit in _pair_hand_legs(
                    moved_in, hand_legs_in, reserved_ids=reserved_ids, account_names=account_names, moved=True
                )
            ),
        ]
        for hand, bank_row in later_pairs:
            if hand.id in reserved_ids or bank_row.id in reserved_ids:
                continue
            reserved_ids.update((hand.id, bank_row.id))
            if not await _link_and_give_back(session, bank_row, hand):
                continue
            matched_pair_count += 1
            logger.debug("Internal transfer linked to a leg typed by hand later: %s ↔ %s", hand.id, bank_row.id)

    # 5. One-sided transfers to own accounts:
    #    if the counterparty account is marked as "own", the transaction is
    #    classified as internal, even without a perfect counterpart.
    matched_one_sided_count = 0
    manual_balance_adjustments = 0
    if own_ibans or name_to_account_ids:
        one_sided_txns = (
            select(Transaction)
            .where(
                Transaction.is_internal_transfer.is_(False),
                Transaction.is_manual_override.is_(False),
                Transaction.duplicate_of_id.is_(None),
            )
            .options(*_LEAN_LOAD)
        )

        async for txn in _walk(session, one_sided_txns):
            if txn.account_id not in own_account_ids or txn.id in reserved_ids:
                continue

            # A PAYMENT TO A CARD'S ISSUER IS NEVER A TRANSFER ON ITS OWN (#1553, ADR-0037): the
            # pair path above found the card's row of it, or it is spending.
            if _normalize_iban(txn.counterparty_iban) in settlement_card_ids:
                continue

            target_account_id = named_account(txn)

            if target_account_id is None or target_account_id == txn.account_id:
                continue

            # Respect manual overrides on the opposite side: only skip if the
            # other side was explicitly set to NOT-internal by the user
            # (is_manual_override=True and is_internal_transfer=False). A
            # manual override that instead CONFIRMS it is internal
            # (is_internal_transfer=True) must not prevent us from still
            # correctly flagging the one-sided debit.
            block_lo = txn.booking_date - timedelta(days=window)
            block_hi = txn.booking_date + timedelta(days=window)
            # The block is the mirrored amount in whole minor units of the row's own currency, the
            # pairing path's rule (#1849): until then a band of half a cent over three cent buckets,
            # which also let the same figure in another currency block. A row without a twin has
            # no amount for a block to mirror.
            if txn.amount_minor is not None and any(
                block_lo <= block_date <= block_hi
                for block_date in manual_block_by_key.get(
                    (target_account_id, _code(txn.currency), -txn.amount_minor), []
                )
            ):
                continue

            # If the counterparty account is a manual account, adjust the balance automatically.
            # WHAT COMES FROM OUTSIDE COUNTS FROM THE DAY THE BALANCE WAS STATED (#627, rule B):
            # a sync row and an imported one alike, the date bound below keeping a statement the
            # reader already folded into the figure from counting twice. What the reader books by
            # hand always counts (endpoints/transactions.py).
            #
            # AND ONLY FROM THE DAY THE ACCOUNT EXISTED. The form that captures this balance
            # promises "Today's balance. Later transactions count from here."
            # (`accountsPanel.balanceHint`), and without a bound the pass kept that promise for
            # nobody: the candidate scan above has NO date filter, so the first run after a
            # manual account was added folded every historical transfer into it into the number
            # the reader had just typed — silently, once per transaction, on the one figure the
            # reader is the authority on, and from there into Safe to spend and net worth.
            #
            # CLASSIFICATION BELOW IS DELIBERATELY UNTOUCHED BY THE DATE. A transfer to an account
            # you own is internal whatever its date; only the BALANCE is bounded.
            #
            # THE ANCHOR IS THE DAY THE BALANCE WAS STATED, not the day the account was made
            # (#626). Those were the same thing until the reader restates the balance, which is
            # not a narrow case — it is how a hand-kept account is kept at all. A transfer booked
            # between the two, still unflagged at the moment of the restatement, used to be
            # subtracted from a figure that already contained it: once, silently, with no
            # adjustment row and no alert. `balance_as_of` carries the day; NULL falls back to
            # `created_at`, so an install that has never restated anything behaves exactly as
            # before.
            #
            # AND NEVER ON A CARD (#594). A payment INTO a card settles a debt; it is not money
            # arriving, and subtracting it moved a hand-kept card's balance UP by the amount
            # repaid. The refusal in `card_balance` exempts a manual card because "a human who
            # typed the number is the authority", so the kind guard belongs here, not there.
            #
            # A CARD'S BALANCE IS SIMPLY NOT DERIVABLE FROM THE PAYING SIDE, and that is the honest
            # position rather than a gap left open: what is owed depends on the purchases, and on a
            # card nothing syncs those never arrive. So the figure stays the one the reader stated,
            # and saying that the spending is missing is a job for the screen, not for this sum.
            #
            # AND NEVER FROM A ROW THE READER TYPED (#1388, the owner's decision (b) of 24 September
            # 2026). Since a hand-typed row without a category is no longer locked, this pass reads
            # it too. It is still a move between own accounts, flagged above, but the reader stated
            # both figures, and retyping the row's amount does not follow a move made here: the
            # other balance would keep the old amount. So a `manual_` row moves no other balance.
            #
            # AND NEVER TWICE FROM ONE ROW (#1566). A row that carries a move has made it, or took
            # it over from the pending row it replaced (`hand_over_move`), or kept it when a
            # lowered flag gave the pot back (#1609): one payment, one move.
            move: tuple[Account, Money, Money] | None = None
            if (
                target_account_id in manual_account_ids
                and account_kinds.get(target_account_id) != card_balance.CARD_KIND
                and not txn.id.startswith("manual_")
                and txn.moved_manual_account_id is None
            ):
                target_account = await session.get(Account, target_account_id)
                if target_account is not None and (
                    # The day the balance was stated: the one bound the reversal reads too (#1566).
                    txn.booking_date >= moves_count_from(target_account)
                    # Nor after the last day it was open: a closed pot stands (#1078, #2172).
                    and (
                        target_account.closed_on is None
                        or txn.booking_date <= target_account.closed_on
                    )
                ):
                    # IN THE POT'S OWN CURRENCY (#1574), at the rates of the row's own booking day
                    # (`_in_pot_currency`, as the take-back and the hand-over convert, #1642),
                    # rounded once to the pot's grid (#1849). With no rate the pot is not moved by
                    # a guess, and while the ECB quotes both currencies the row is NOT MARKED YET
                    # (#1984): no later pass reads a marked row. A currency it never quotes (the
                    # dirham) has no rate to wait for: that row is a transfer, the pot as stated.
                    moved = await _in_pot_currency(session, txn, target_account)
                    held = _money(target_account.balance, target_account.currency)
                    if moved is None or held is None:
                        cause = _why_not_moved(target_account, txn, balance_read=held is not None)
                        if {_code(txn.currency), _code(target_account.currency)} <= (
                            ECB_QUOTED | {fx.ECB_PIVOT}
                        ):
                            logger.warning(
                                "Transfer NOT marked yet (%s): account=%s (%s) txn=%s (%s)",
                                "no exchange rate moves the manual balance"
                                if cause == _NO_RATE
                                else cause,
                                target_account_id,
                                target_account.currency,
                                txn.id,
                                txn.currency,
                            )
                            continue
                        logger.warning(
                            "Manual balance NOT moved (%s): account=%s (%s) txn=%s (%s)",
                            "the ECB publishes no rate for it" if cause == _NO_RATE else cause,
                            target_account_id,
                            target_account.currency,
                            txn.id,
                            txn.currency,
                        )
                    elif adjust_manual_balances:
                        new_balance = _plus(held, moved, -1)
                        if loan_in_credit(
                            is_manual=target_account.is_manual,
                            kind=account_kinds.get(target_account_id),
                            balance=new_balance,
                        ):
                            # A HAND-KEPT LOAN NEVER ENDS IN CREDIT (#1574), the one check the
                            # create route, PATCH and a typed or moved row make. A repayment larger
                            # than what the reader stated is still a transfer; the balance stands.
                            logger.info(
                                "Manual balance NOT moved (a hand-kept loan would end in credit): "
                                "account=%s txn=%s",
                                target_account_id,
                                txn.id,
                            )
                        else:
                            move = (target_account, new_balance, moved)

            # WHICH ACCOUNT THIS ROW MOVED (#1196), and by how much (#1743): the pot's list reads
            # both, and a take-back gives back this figure. Only a row written moves it (#1982).
            moves = (
                {}
                if move is None
                else {
                    "moved_manual_account_id": target_account_id,
                    "moved_manual_minor_units": to_minor(move[2]),
                }
            )
            if not await _write_if(
                session, txn, _UNMARKED, is_internal_transfer=True, matched_transfer_id=None, **moves
            ):
                continue
            if move is not None:
                pot, balance_after, _moved = move
                _write(pot, balance_after)
                # WHO STATED THIS NUMBER (#594): not a person, and `TRANSFERS` is in
                # `COUNTABLE_BALANCE_SOURCES`, as a real movement of a real balance.
                pot.balance_source = card_balance.TRANSFERS
                manual_balance_adjustments += 1
                # The row and the account, never an amount: a log line carries none.
                logger.debug("Manual balance updated: account=%s txn=%s", pot.id, txn.id)
            matched_one_sided_count += 1

    if matched_one_sided_count:
        await session.flush()

    # 6. A payment service's funding (#1395), read off the account rows above. A service funds
    #    nothing of its own, so every account of the kind is off the funding side; only a LINKED
    #    one proves a payment.
    service_channels: dict[str, str | None] = {}
    funding_account_ids = set(own_account_ids)
    for account_id, _iban, account_name, is_manual, _settlement, account_kind in iban_rows:
        if account_kind != PAYMENT_SERVICE_KIND:
            continue
        funding_account_ids.discard(account_id)
        if not is_manual:
            service_channels[account_id] = merchant_lookup.payment_channel_named(account_name)
    funding_count, funding_lowered = await _match_payment_service_funding(
        session, service_channels=service_channels, funding_account_ids=funding_account_ids
    )

    total_matched = matched_pair_count + matched_one_sided_count + funding_count
    logger.info(
        "match_internal_transfers: %d total (pairs=%d, one_sided=%d, funding=%d, funding_lowered=%d, "
        "settlement_lowered=%d, manual_balance_updates=%d, window=%d d).",
        total_matched,
        matched_pair_count,
        matched_one_sided_count,
        funding_count,
        funding_lowered,
        settlement_lowered,
        manual_balance_adjustments,
        window,
    )
    return total_matched


async def _match_without_iban(
    session: AsyncSession,
    *,
    iban_rows: Sequence[Row[Any]],
    window: int,
    reserved_ids: set[str],
) -> int:
    """Pair a transfer between two synced own accounts that carry no IBAN (#1795). Returns the pairs.

    American bank data, through SimpleFIN Bridge, names no IBAN on either side: a checking row
    paying the card and the card's row of that payment share no key the pair path can read, and
    stood as spending on one account and income on the other. What they do share is the amount, the
    currency, a few days, and words: both legs of a move say so in the bank's own text. So a debit
    and a credit pair here when their accounts are two different synced own accounts without an
    IBAN (not a payment service, which has its own pass), neither row names a counterparty IBAN,
    the amounts agree to the cent, the days lie within the window (a card's four when the credit
    lands on a card), both rows are booked, and BOTH rows say "transfer" or "payment" in their own
    words. Each must have exactly one such partner: two candidates is a guess, and a silent wrong
    pair is worse than a visible missed one (R1).
    """
    from app.services.same_booking import PENDING_STATUSES

    kinds: dict[str, str | None] = {}
    for account_id, iban, _name, is_manual, _settlement, account_kind in iban_rows:
        normalized = _normalize_iban(iban)
        if is_manual or account_kind == PAYMENT_SERVICE_KIND:
            continue
        if normalized is not None and _IBAN_SHAPE.fullmatch(normalized):
            continue
        kinds[account_id] = account_kind
    if len(kinds) < 2:
        return 0

    # A pending row is replaced by its booking under another id (`same_booking`), which would leave
    # the pair pointing at a hidden row: the booking pairs when it arrives.
    booked = func.coalesce(Transaction.raw_payload["status"].as_string(), "").not_in(
        sorted(PENDING_STATUSES)
    )
    unnamed = (
        Transaction.account_id.in_(kinds),
        Transaction.counterparty_iban.is_(None),
        Transaction.duplicate_of_id.is_(None),
        booked,
    )
    debits = [
        row
        for row in (
            await session.execute(
                select(Transaction)
                .where(
                    *unnamed,
                    Transaction.amount < 0,
                    Transaction.is_internal_transfer.is_(False),
                    Transaction.is_manual_override.is_(False),
                )
                .options(*_LEAN_LOAD)
            )
        ).scalars().all()
        if row.id not in reserved_ids and _says_transfer(row)
    ]
    if not debits:
        return 0
    # The pair path's own rule for a credit leg: unprocessed, or confirmed internal by the reader
    # while no row links to it (#2826, APP-9).
    credit_flag = (
        (Transaction.is_internal_transfer.is_(False) & Transaction.is_manual_override.is_(False))
        | (
            Transaction.is_internal_transfer.is_(True)
            & Transaction.is_manual_override.is_(True)
            & ~_linked_to()
        )
    )
    # Keyed by the twin, whole minor units (#1849): a bucket holds exactly the credits of that amount.
    credits_by_amount: dict[int, list[Transaction]] = defaultdict(list)
    for row in (
        await session.execute(
            select(Transaction)
            .where(*unnamed, Transaction.amount > 0, credit_flag)
            .options(*_LEAN_LOAD)
        )
    ).scalars().all():
        if row.id not in reserved_ids and row.amount_minor is not None and _says_transfer(row):
            credits_by_amount[row.amount_minor].append(row)

    partners: dict[str, list[Transaction]] = {}
    claimed_by: dict[str, int] = defaultdict(int)
    for debit in debits:
        found = [
            credit
            for credit in (
                [] if debit.amount_minor is None else credits_by_amount.get(-debit.amount_minor, [])
            )
            if credit.account_id != debit.account_id
            and _same_currency(credit, debit)
            and abs((credit.booking_date - debit.booking_date).days)
            <= (
                CARD_SETTLEMENT_WINDOW_DAYS
                if kinds.get(credit.account_id or "") == card_balance.CARD_KIND
                else window
            )
        ]
        partners[debit.id] = found
        for credit in found:
            claimed_by[credit.id] += 1

    paired = 0
    for debit in debits:
        found = partners[debit.id]
        if not found:
            continue
        if len(found) > 1 or claimed_by[found[0].id] > 1:
            logger.info(
                "transfer_matcher: no pair without an IBAN for %s — more than one candidate", debit.id
            )
            continue
        credit = found[0]
        reserved_ids.update((debit.id, credit.id))
        if not await _link(session, debit, credit):
            continue
        paired += 1
        # The two rows, never the amount (#1722).
        logger.debug("Internal transfer linked without an IBAN: %s ↔ %s", debit.id, credit.id)
    return paired


# The words a bank writes on a move between two own accounts, on either leg: "Online Transfer to
# SAV", "CHASE CREDIT CRD AUTOPAY", "AMEX EPAYMENT ACH PMT", "AUTOMATIC PAYMENT - THANK YOU".
_TRANSFER_WORDS = re.compile(
    r"\b(?:transfer|xfer|trnsfr|payments?|pymt|pmt|ccpymt|autopay|auto[- ]pay|e-?pay(?:ment)?"
    r"|thank you)\b",
    re.IGNORECASE,
)


def _says_transfer(row: Transaction) -> bool:
    """The row's own text calls it a transfer or a payment (`_match_without_iban`)."""
    return bool(_TRANSFER_WORDS.search(" ".join(filter(None, (row.counterparty_name, row.description)))))


async def _match_payment_service_funding(
    session: AsyncSession,
    *,
    service_channels: dict[str, str | None],
    funding_account_ids: set[str],
) -> tuple[int, int]:
    """Link the bank row that funds a payment service's row, and lower a link that lost its proof.

    THE DEFECT (#1395). A purchase paid through PayPal arrives twice: on the PayPal account as a
    debit to the shop, and on the bank a day or so later as a debit of the same amount to "PayPal
    Europe S.a r.l." — the money that paid for it. Both are debits, the pair path joins a debit to
    a CREDIT, and so both counted as spending: 73 purchases on the owner's ledger.

    THE RULE (owner, 23 and 24 September 2026; ADR-0036). The service's row is the spend, because it
    names the shop, and nothing here writes it — so a category the reader chose on it stands. The
    bank row that funds it is the transfer: flagged internal and linked ONE way, to the service's
    row. Every pair the matcher or the reader makes joins a debit to a credit, so a link between two
    rows of one sign IS a funding link, with no column of its own; the reconciliation reads it as
    paired, and the list can say which account the money went to. Refunds are the mirror image: the
    service's credit counts, the money it sends back to the bank does not.

    WHAT PROVES A FUNDING ROW — all of it:
      * the service is an active, own, LINKED account of the kind (``service_channels``). A hand-kept
        account's rows are outside the cashflow scope, so taking its funding out as well would leave
        the purchase in no figure at all;
      * the service's row counts: not internal, not hidden as a duplicate, not left out of the
        totals by the reader;
      * the bank row is on an own account that is not a payment service, is not filed or marked by
        hand (the matcher's standing rule, provisional here until the owner's count), and has the
        same currency and the same signed amount in whole minor units (#1849; until then within
        ``MONEY_EPSILON``) and a date within the window;
      * its counterparty IS a payment channel, and the one the service's name names when the name
        names one — an account called PayPal is never funded by a Tikkie of the same amount. A name
        that names no channel is paired on the channel alone: the kind is the reader's statement,
        and the owner ruled that the name does not decide.

    One to one, nearest date first, over the whole ledger. A bank row with nothing beside it is not
    touched: the service's feed reaches back less far than the bank's, and an older payment is real
    spending.

    A FLAG WHOSE PROOF IS GONE COMES DOWN, which the rest of this module never does. A bank row is
    funding only while its service row counts; once that row is hidden, marked internal or left out,
    or its account is no longer a linked payment service, the bank row stands alone and is spending
    again — handed back to the categoriser, not left under ``cat_internal``. Lowered first, so a row
    freed here can be linked in the same run to a service row that does count.

    Returns (links made, links lowered).
    """
    # 1. Re-read every funding link: keep what still stands on a counting row, lower the rest.
    proof = aliased(Transaction)
    linked = (
        await session.execute(
            select(
                Transaction,
                proof.id,
                proof.account_id,
                proof.is_internal_transfer,
                proof.duplicate_of_id,
                proof.excluded_from_reports,
            )
            .join(proof, proof.id == Transaction.matched_transfer_id)
            .where(
                Transaction.is_internal_transfer.is_(True),
                Transaction.is_manual_override.is_(False),
                or_(
                    and_(Transaction.amount < 0, proof.amount < 0),
                    and_(Transaction.amount > 0, proof.amount > 0),
                ),
            )
            .options(*_LEAN_LOAD)
        )
    ).all()
    proven: set[str] = set()
    lowered = 0
    for funding, proof_id, proof_account_id, proof_internal, proof_hidden_as, proof_left_out in linked:
        if (
            proof_account_id in service_channels
            and not proof_internal
            and proof_hidden_as is None
            and not proof_left_out
        ):
            proven.add(proof_id)
            continue
        funding.is_internal_transfer = False
        funding.matched_transfer_id = None
        if funding.category_id == CAT_INTERNAL:
            funding.category_id = None
        lowered += 1
    if lowered:
        await session.flush()
    if not service_channels:
        return 0, lowered

    # 2. The service rows still open, indexed by currency and signed amount in whole minor units
    #    (#1849): a bucket holds exactly the rows of that amount and direction. A row of zero, or
    #    without a twin, funds nothing.
    service_rows = (
        await session.execute(
            select(Transaction)
            .where(
                Transaction.account_id.in_(list(service_channels)),
                Transaction.is_internal_transfer.is_(False),
                Transaction.duplicate_of_id.is_(None),
                Transaction.excluded_from_reports.is_(False),
            )
            .options(*_LEAN_LOAD)
        )
    ).scalars().all()
    open_rows: dict[tuple[str, int], list[Transaction]] = defaultdict(list)
    for row in service_rows:
        if row.id in proven or not row.amount_minor:
            continue
        open_rows[(_code(row.currency), row.amount_minor)].append(row)
    if not open_rows:
        return 0, lowered

    # 3. The bank rows that could fund one, inside the window around the open rows.
    days = [row.booking_date for rows in open_rows.values() for row in rows]
    reach = timedelta(days=PAYMENT_SERVICE_WINDOW_DAYS)
    candidates = (
        await session.execute(
            select(Transaction)
            .where(
                Transaction.account_id.in_(funding_account_ids),
                Transaction.is_internal_transfer.is_(False),
                Transaction.is_manual_override.is_(False),
                Transaction.duplicate_of_id.is_(None),
                Transaction.counterparty_name.is_not(None),
                Transaction.booking_date >= min(days) - reach,
                Transaction.booking_date <= max(days) + reach,
            )
            .options(*_LEAN_LOAD)
        )
    ).scalars().all()

    # 4. Every plausible (service row, bank row) edge, with its distance in days.
    edges: list[tuple[int, str, str, Transaction]] = []
    for bank_row in candidates:
        if not bank_row.amount_minor:
            continue
        near = [
            row
            for row in open_rows.get((_code(bank_row.currency), bank_row.amount_minor), [])
            if abs((row.booking_date - bank_row.booking_date).days) <= PAYMENT_SERVICE_WINDOW_DAYS
        ]
        if not near:
            continue
        # The one regex in the pass, read only for a row that already matches on amount and date.
        channel = merchant_lookup.payment_channel(bank_row.counterparty_name)
        if channel is None:
            continue
        for row in near:
            named = service_channels.get(row.account_id or "")
            if named is not None and named != channel:
                continue
            distance = abs((row.booking_date - bank_row.booking_date).days)
            edges.append((distance, row.id, bank_row.id, bank_row))

    # 5. One to one, nearest date first. A tie at the nearest distance is said, not hidden (R1, K2).
    edges.sort(key=lambda edge: (edge[0], edge[1], edge[2]))
    distances: dict[str, list[int]] = defaultdict(list)
    for distance, row_id, _bank_id, _bank_row in edges:
        distances[row_id].append(distance)
    ties = sum(1 for seen in distances.values() if seen.count(min(seen)) > 1)
    if ties:
        logger.info(
            "transfer_matcher: %d payment-service row(s) had two funding candidates at the same "
            "distance — picking the lowest id",
            ties,
        )
    taken: set[str] = set()
    linked_count = 0
    for _distance, row_id, bank_id, bank_row in edges:
        if row_id in taken or bank_id in taken:
            continue
        bank_row.is_internal_transfer = True
        bank_row.matched_transfer_id = row_id
        taken.update((row_id, bank_id))
        linked_count += 1
        logger.debug("Payment-service funding linked: %s → %s", bank_id, row_id)
    if linked_count:
        await session.flush()
    return linked_count, lowered
