"""
Sync service — orchestrates data flow from the Enable Banking API
into the local SQLite database.

Design notes:
- All DB writes use SQLAlchemy ``merge()`` for idempotent upserts.
- ``is_manual_override = True`` transactions are never touched by sync, except a pending row
  the reader filed, whose booking still lands (IMP-4).
- After each sync, internal-transfer matching and recategorization are executed.
- A module-level flag prevents overlapping sync runs.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import delete, func, or_, select, text, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.core.config import get_settings
from app.core.money import decimal_from_json, to_float_for_unconverted
from app.core.timezone import today_local
from app.models.account import Account
from app.models.account_balance_snapshot import AccountBalanceSnapshot
from app.models.app_setting import AppSetting
from app.models.enable_banking_session import EnableBankingSessionAccount
from app.models.money_minor_writer import restamp_sql
from app.models.net_worth_snapshot import NetWorthSnapshot
from app.models.transaction import Transaction
from app.schemas.dashboard import SyncStatus
from app.services import card_balance
from app.services.categorization_ml import retrain_if_new_feedback
from app.services.database_backup import copy_database_aside, database_file, require_room
from app.services.duplicate_pairs import moved_its_balance
from app.services.enable_banking import EnableBankingClient, EnableBankingError
from app.services.same_booking import (
    HIDDEN_BY_SYNC_KEY,
    UNBOOKED_REACH_DAYS,
    SyncArrivals,
    bring_back_if_hidden_by_sync,
    is_pending,
    is_refused,
    latest_booked,
    oldest_unbooked,
    reconcile_sync_arrivals,
)
from app.services.session_store import (
    get_session_accounts,
    load_sessions_db,
    upsert_session_db,
)
from app.services.sync_history import first_seen_ended
from app.services.transfer_matcher import (
    match_internal_transfers,
    reverse_manual_balance,
    sync_would_lift_a_loan,
)

logger = logging.getLogger(__name__)

# Module-level sync state (simple, no Redis needed for a single-instance app)
_is_syncing: bool = False
_last_sync_at: datetime | None = None
_accounts_synced: int = 0
_expiry_date: date | None = None
_phase: str | None = None
_progress_message: str | None = None
_current_account_id: str | None = None
_current_account_name: str | None = None
_current_date_from: date | None = None
_current_date_to: date | None = None
_accounts_total: int = 0
_transactions_synced: int = 0
# Rows this run hid as probably the same booking as an imported or hand-typed row (#1455): the
# count the activity log's `sync.ran` line carries, so the reader is told rather than asked.
_marked_duplicate: int = 0
# Which account the run is on while it fetches transactions, 1-based (#1195). The menu row shows
# it as "3 of 7" and fills its groove to that fraction; the English progress message that carried
# the same figure is never shown (#1187), so the number needs a field of its own.
_current_account_index: int | None = None
_last_error: str | None = None
_account_errors: dict[str, str] = {}
# Each account's gaps a refused window left (#1988): {account id: [[first day, first day listed]]}.
LISTING_GAPS_KEY = "sync.listing_gaps"
# A statement's rows further apart than this leave a hole the import does not fill (#1988).
STATEMENT_HOLE_DAYS = 14
_sync_state_lock = asyncio.Lock()


from app.services.sepa_remittance import refine_counterparty_name
from app.services.sync_extractors import (
    _days_until_expiry,
    _effective_history_days,
    _extract_balance_from_account_payload,
    _extract_balance_from_transactions,
    _extract_best_balance,
    _extract_city_from_transaction_payload,
    _extract_iban_from_account_payload,
    _extract_iban_from_party_account,
    _extract_identification_hashes,
    _extract_remittance_text,
    _is_uuid_fallback,
    _normalize_iban,
    _parse_expiry_date,
    _resolve_token_status,
    _resolve_transaction_window,
)


def _set_progress(
    *,
    phase: str,
    message: str,
    account_id: str | None = None,
    account_name: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    accounts_total: int | None = None,
    transactions_synced: int | None = None,
    account_index: int | None = None,
) -> None:
    global _phase, _progress_message, _current_account_id, _current_account_name
    global _current_date_from, _current_date_to, _accounts_total, _transactions_synced
    global _current_account_index

    _phase = phase
    _progress_message = message
    # Not sticky, unlike the two counters above: a phase that does not name an account is not on
    # one, and the row's groove has its own answer for those (#1195).
    _current_account_index = account_index
    _current_account_id = account_id
    _current_account_name = account_name
    _current_date_from = date_from
    _current_date_to = date_to
    if accounts_total is not None:
        _accounts_total = accounts_total
    if transactions_synced is not None:
        _transactions_synced = transactions_synced




def get_sync_status() -> SyncStatus:
    """Return current sync state without hitting the database."""
    days = _days_until_expiry(_expiry_date)
    return SyncStatus(
        status=_resolve_token_status(days),
        days_until_expiry=days,
        expiry_date=_expiry_date,
        last_sync_at=_last_sync_at,
        accounts_synced=_accounts_synced,
        is_syncing=_is_syncing,
        phase=_phase,
        progress_message=_progress_message,
        current_account_id=_current_account_id,
        current_account_name=_current_account_name,
        current_date_from=_current_date_from,
        current_date_to=_current_date_to,
        accounts_total=_accounts_total,
        current_account_index=_current_account_index if _is_syncing else None,
        transactions_synced=_transactions_synced,
        marked_duplicate=_marked_duplicate,
        last_error=_last_error,
        account_errors=dict(_account_errors),
    )


class SyncBusyError(RuntimeError):
    """A sync holds the slot (#1022): a force-sync asked for it while the scheduled run, a
    triggered run or another force-sync was already writing the same rows."""


class AccountClosedError(RuntimeError):
    """A force-sync asked for an account the reader closed (#1078, F21), which no sync reads."""


async def reserve_sync_run(*, phase: str = "queued", message: str = "Sync scheduled") -> bool:
    """Atomically reserve a sync slot.

    Returns True if reservation succeeded, False if a sync is already running.
    """
    global _is_syncing, _accounts_synced, _accounts_total, _transactions_synced
    global _phase, _progress_message, _current_account_id, _current_account_name
    global _current_date_from, _current_date_to, _last_error, _account_errors
    global _marked_duplicate

    async with _sync_state_lock:
        if _is_syncing:
            return False

        _is_syncing = True
        _accounts_synced = 0
        _accounts_total = 0
        _transactions_synced = 0
        _marked_duplicate = 0
        _phase = phase
        _progress_message = message
        _current_account_id = None
        _current_account_name = None
        _current_date_from = None
        _current_date_to = None
        _last_error = None
        _account_errors = {}
        return True


def _record_account_error(account_id: str | None, message: str) -> None:
    """Store a per-account error so `/sync/status` can expose it."""
    if not account_id:
        return
    _account_errors[account_id] = _kept(message)


def _kept(message: str) -> str:
    return message if len(message) <= 500 else (message[:497] + "…")


def _stored_gaps(row: AppSetting | None) -> dict:
    try:
        stored = json.loads(row.value) if row is not None else {}
    except ValueError:
        return {}
    return stored if isinstance(stored, dict) else {}


def _gaps_of(stored: dict, account_id: str) -> list[tuple[date, date]]:
    try:
        return sorted((date.fromisoformat(start), date.fromisoformat(end)) for start, end in stored[account_id])
    except (KeyError, TypeError, ValueError):
        return []


def _gap_sentence(start: date, end: date) -> str:
    return (
        f"the bank refused the window from {start} and listed transactions from {end} only; the "
        "bookings before that day were not fetched, a gap in the history that a later sync does not fill."
    )


def _gap_note(gaps: list[tuple[date, date]]) -> str | None:
    return _kept("transactions_missing: " + " Also, ".join(_gap_sentence(*gap) for gap in gaps)) if gaps else None


def _store_gaps(
    session: AsyncSession, row: AppSetting | None, stored: dict, account_id: str, gaps: list[tuple[date, date]]
) -> None:
    if gaps:
        stored[account_id] = [[start.isoformat(), end.isoformat()] for start, end in gaps]
    else:
        stored.pop(account_id, None)
    value = json.dumps(stored, sort_keys=True)
    if row is None and stored:
        session.add(AppSetting(key=LISTING_GAPS_KEY, value=value))
    elif row is not None and row.value != value:
        row.value = value


async def _listing_note(
    session: AsyncSession,
    account_id: str,
    asked_from: date,
    listed_from: date,
    truncated_at: str | None,
    unreadable: int,
    without_id: int,
    *,
    reset_kept: bool = False,
) -> str | None:
    """The account's note when the bank's listing left transactions out, or None (#1711, #1776).

    Its kind is `transactions_missing`, not `incomplete_sync`: that headline says the next run
    tries again, which only a rolled-back account gets. The next run asks from the latest booking
    minus the overlap, so an unreadable row is asked about again only while it stays inside that
    window, and a gap never: it is stored (#1988), read afresh, and noted behind this run's own note
    until a full listing or a statement fills it. Gaps, cap and rows share one note (#1972); a reset
    that deleted nothing (`reset_kept`) says so first, where the 500-character cap cannot cut it.
    """
    row = await session.get(AppSetting, LISTING_GAPS_KEY, populate_existing=True)
    stored = _stored_gaps(row)
    gaps = _gaps_of(stored, account_id)
    if truncated_at is None:
        gaps = [(start, min(end, asked_from)) for start, end in gaps if start < asked_from]
    if listed_from > asked_from:
        # A GAP, NOT A RETRY (#1711): the bank refused the window and listed from a later day.
        gaps.append((asked_from, listed_from))
    merged: list[tuple[date, date]] = []
    for start, end in sorted(gaps):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    _store_gaps(session, row, stored, account_id, merged)
    beside_gaps = (truncated_at is not None and listed_from == asked_from) or unreadable or without_id
    if not beside_gaps and account_id in _account_errors:
        return None
    kept_all = "the reset deleted nothing: no stored transaction can be told to be one without an id."
    parts = [kept_all] if reset_kept else []
    parts += [_gap_sentence(start, end) for start, end in merged]
    if truncated_at is not None and listed_from == asked_from:
        parts.append(
            f"transaction history truncated at {truncated_at}; oldest "
            "transactions were not fetched. Retry with a narrower date range."
        )
    if unreadable or without_id:
        # A count, never the rows: an amount or a name has no place in the status.
        sent = " and ".join(
            f"{count} transaction(s) without {what}"
            for count, what in ((unreadable, "a readable amount or date"), (without_id, "an id"))
            if count
        )
        parts.append(f"the bank sent {sent}; they were not written.")
    return ("transactions_missing: " + " Also, ".join(parts)) if parts else None


async def listing_gap_notes(session: AsyncSession) -> dict[str, str]:
    """{account id: the note its stored gaps alone make}: it stays on the account, never a warning (#1988)."""
    stored = _stored_gaps(await session.get(AppSetting, LISTING_GAPS_KEY))
    notes = {account_id: _gap_note(_gaps_of(stored, account_id)) for account_id in stored}
    return {account_id: note for account_id, note in notes.items() if note}


async def note_listing_gaps(session: AsyncSession) -> None:
    """Note the stored gaps on each synced account without a note: at the start, after a reload (#1988)."""
    notes = await listing_gap_notes(session)
    if not notes:
        return
    kept = await session.execute(select(Account.id).where(Account.id.in_(list(notes)), Account.is_manual.is_(False)))
    for account_id in kept.scalars():
        _account_errors.setdefault(account_id, notes[account_id])


async def fill_listing_gaps(session: AsyncSession, account_id: str, days: list[date]) -> None:
    """Take the days a statement's rows cover off its gaps; the account's rows extend each block one step (#1988)."""
    row = await session.get(AppSetting, LISTING_GAPS_KEY)
    stored = _stored_gaps(row)
    gaps = before = _gaps_of(stored, account_id)
    if not gaps or not days:
        return
    hole = timedelta(days=STATEMENT_HOLE_DAYS)
    held = (
        await session.execute(
            select(Transaction.booking_date)
            .distinct()
            .where(
                Transaction.account_id == account_id,
                Transaction.duplicate_of_id.is_(None),
                Transaction.booking_date.between(min(days) - hole, max(days) + hole),
            )
        )
    ).scalars().all()
    blocks: list[tuple[date, date]] = []
    for day in sorted(set(days)):
        if blocks and day - blocks[-1][1] <= hole:
            blocks[-1] = (blocks[-1][0], day)
        else:
            blocks.append((day, day))
    for first, last in blocks:
        low = min((day for day in held if first - hole <= day < first), default=first)
        after = max((day for day in held if last < day <= last + hole), default=last) + timedelta(days=1)
        pieces = (((start, min(end, low)), (max(start, after), end)) for start, end in gaps)
        gaps = [(s, e) for pair in pieces for s, e in pair if s < e]
    if gaps == before:
        return
    _store_gaps(session, row, stored, account_id, gaps)
    await session.flush()
    if _account_errors.get(account_id) == _gap_note(before):
        del _account_errors[account_id]
        if note := _gap_note(gaps):
            _account_errors[account_id] = note


def _without_id(rows: list[dict]) -> int:
    """The rows carrying none of the ids `_upsert_transactions` keys a row on: it skips them."""
    return sum(1 for raw in rows if not (raw.get("id") or raw.get("entry_reference") or raw.get("transaction_id")))


def _session_valid_until(session_data: dict) -> str | None:
    access = session_data.get("access")
    nested = access.get("valid_until") if isinstance(access, dict) else None
    return nested or session_data.get("valid_until")


def _session_lapsed(session_data: dict) -> bool:
    """The stored consent end lies before today (#1043): the provider refuses every call for it."""
    parsed = _parse_expiry_date(_session_valid_until(session_data))
    return parsed is not None and parsed < today_local()


async def _record_lapsed_accounts(session: AsyncSession, lapsed_sessions: list[dict], live_ids: set[str]) -> None:
    """`session_expired: …` on every account of a lapsed session (#1043), or of one the bank no longer
    authorizes (#1972) — under the id the account row keeps (a re-link keeps the first uid, #1103),
    or under the entry's uid when no row exists; never on one a live session brought this run."""
    rows = (await session.execute(select(Account.id, Account.iban).where(Account.is_manual.is_(False)))).all()
    by_iban = {_normalize_iban(iban): account_id for account_id, iban in rows if iban}
    for session_data in lapsed_sessions:
        aspsp = session_data.get("aspsp")
        bank = (aspsp.get("name") if isinstance(aspsp, dict) else None) or "the bank"
        until = str(_session_valid_until(session_data) or "?")[:10]
        how = (
            f"lapsed on {until}"
            if _session_lapsed(session_data)
            else f"is {session_data.get('status')}, not AUTHORIZED"
        )
        for entry in get_session_accounts(session_data):
            uid = str(entry.get("uid") or "")
            account_id = by_iban.get(_normalize_iban(entry.get("iban")), uid)
            if account_id not in live_ids:
                _record_account_error(account_id, f"session_expired: consent for {bank} {how}; link the bank again")




# Savings-name hints for the account-type seeding fallback (best-effort, multi-lingual). Only used
# when Enable Banking omits cash_account_type; a miss just leaves the account untyped (null).
# ISO 20022 cash-account types that mean money OWED (#1021): a loan, a mortgage, an overdraft.
# Until 21 September 2026 every code that was not SVGS or CARD became `checking`, so a bank's loan
# account counted as an asset and as spendable buffer without a word.
_DEBT_CASH_ACCOUNT_TYPES = frozenset({"LOAN", "MGLD", "ODFT"})

_SAVINGS_NAME_HINTS = (
    "saving", "spaar", "sparen", "sparkont", "sparbuch", "sparekont", "opsparing", "sparande",
    "épargne", "epargne", "risparmi", "ahorro", "poupan", "oszczędno", "oszczednos",
    "spořic", "sporic", "megtakarít", "säästö", "saasto", "taupom",
    "uzkrāj", "uzkraj", "спест",
)

# The card equivalent, which did not exist while the savings list covered 22 languages (#410). A
# bank that omits `cash_account_type` seeded NULL, and NULL is folded into spendable money by
# `buffer._buffer_conditions` — so the buffer fix arrived through the front door and left through
# the back for exactly the providers that send no ISO code.
#
# EVERY ENTRY IS CREDIT-QUALIFIED, AND THE ASYMMETRY IS THE REASON. A miss leaves an account
# untyped, which is where it already was. A FALSE POSITIVE types a current account as a card, and
# that is now expensive: it drops out of the buffer, it is filed as a liability on the statement,
# and if its balance is positive — which a current account's is — the sign rule (block 1) withholds
# net worth entirely. So no bare word for "card" appears here: "kaart", "karte", "kort" and "card"
# all name debit products at least as often as credit ones.
_CARD_NAME_HINTS = (
    # en · nl
    "credit card", "creditcard", "kredietkaart",
    # de · lv · cs · sk · sl · hr
    "kreditkart", "kredītkart", "kreditní kart", "kreditni kart", "kreditná kart", "kreditna kart",
    # sv · da · nb
    "kreditkort", "kredittkort",
    # fr · es · it · pt · ro
    "carte de crédit", "carte de credit", "tarjeta de créd", "tarjeta de cred",
    "carta di credito", "cartão de créd", "cartao de cred", "card de credit",
    # fi · et · lt · pl · hu
    "luottokort", "krediitkaart", "kredito kortel", "kredytow",
    "hitelkárty", "hitelkarty", "hitelkártya", "hitelkartya",
    # el · bg
    "πιστωτικ", "кредитна карт",
)

# Issuer brands that are credit-only IN PRACTICE, kept apart because they are only usable with the
# guard below: a card scheme's name also appears on debit products (Visa Debit, Mastercard Debit,
# Maestro), and those sit on a current account. "ICS Visa" — the name in the issue — is why this
# exists at all: it says nothing about credit except through the brand.
_CARD_BRAND_HINTS = ("visa", "mastercard", "american express", "amex", "diners")
_DEBIT_MARKERS = (
    "debit", "debet", "maestro", "v pay", "vpay", "bancontact", "girocard",
    "betaalpas", "bankkaart", "bankpas", "betaalrek",
)


def _seed_account_kind(raw: dict, name: str) -> str | None:
    """The kind alone — a thin accessor over :func:`_seed_account_kind_with_source`.

    ONE IMPLEMENTATION, TWO READINGS. Most callers want only the kind and read better saying so;
    the sync also needs to record HOW the kind was decided (#413). Deriving the source in a second
    function that mirrors these branches is the drift this file has been bitten by before — a hint
    added to one list and not the other, and the two disagree in silence. So the branching lives in
    exactly one place and this returns its first half.
    """
    return _seed_account_kind_with_source(raw, name)[0]


def _seed_account_kind_with_source(raw: dict, name: str) -> tuple[str | None, str | None]:
    """The kind, and how it was decided: ``"bank"``, ``"name"``, or ``None`` when neither fired.

    THE SOURCE IS RECORDED BECAUSE THE ERROR IS NOT SYMMETRIC (#413). A card standing as a payment
    account is counted as money the reader can spend — a wrong answer to the most important
    question the app asks. A payment account standing as a card falls outside spendable and sorts
    last: annoying, not untrue. One side costs money, the other costs a click. So the reader has to
    be able to see when the kind was GUESSED from a name rather than stated by the bank, because
    the guessed ones are exactly the ones worth checking.

    ``"user"`` is not returned here — a hand-set kind never passes through this function. It is
    written where the choice is made, in the accounts endpoint.

    Best-effort savings/checking type for a freshly-synced account (savings tile).

    Precedence: Enable Banking ``cash_account_type`` (ISO 20022: ``SVGS`` -> savings, ``CARD`` ->
    card, ``LOAN``/``MGLD``/``ODFT`` -> debt (#1021), any other code -> checking) -> account-name
    heuristic (savings, then card, then a card BRAND with no debit marker beside it) -> ``None``.

    THE NAME HEURISTIC HAD NO CARD HALF (#410), which is how the buffer fix was bypassed through
    the front door: a bank that sends no ``cash_account_type`` seeded ``None``, and NULL is folded
    into spendable money. Savings is tried first because the two lists cannot both be right about
    the same name, and a savings account is never a card.

    ``CARD`` IS NOT A FLAVOUR OF CHECKING, which is why it gets its own value rather than folding
    into the default branch. Everything downstream that asks "is this money I can spend" tests
    ``!= "savings"``, so a card seeded as checking would have had its balance counted as buffer —
    and a card balance is what you already OWE. It is excluded in ``buffer.py`` and in the
    assistant's payment-account filter for that reason (#126). The caller only applies this to a NULL
    ``manual_account_kind``, so a user's choice (or an earlier seed) is never overwritten — the
    sticky-override invariant.
    """
    cat = str(raw.get("cash_account_type") or "").strip().upper()
    if cat == "SVGS":
        return "savings", "bank"
    if cat == "CARD":
        return "card", "bank"
    if cat in _DEBT_CASH_ACCOUNT_TYPES:
        return "debt", "bank"
    if cat:
        return "checking", "bank"
    lowered = (name or "").lower()
    if any(hint in lowered for hint in _SAVINGS_NAME_HINTS):
        return "savings", "name"
    if any(hint in lowered for hint in _CARD_NAME_HINTS):
        return "card", "name"
    # A brand name only decides when nothing in the name says debit. "ICS Visa" is a credit card;
    # "Visa Debit" is a current account with a card attached to it, and typing the second one as a
    # card would take a reader's own money out of their buffer and out of net worth.
    if any(brand in lowered for brand in _CARD_BRAND_HINTS) and not any(
        marker in lowered for marker in _DEBIT_MARKERS
    ):
        return "card", "name"
    return None, None


def _session_entry_to_raw(
    account_data: dict,
    session_data: dict,
    account_payload: dict | None = None,
    *,
    iban: str | None,
    name: str | None,
) -> dict:
    """Assemble the account dict ``_upsert_accounts`` consumes from a session entry.

    Extracted so the assembly itself is testable. It was inline, and it silently omitted
    ``cash_account_type`` — the ONLY key ``_seed_account_kind`` reads for its first and most
    reliable precedence step. The reader was correct and unit-tested; nothing ever built the
    input it reads, so the Enable Banking branch was unreachable and only the account-name
    heuristic could fire. Every synced account came out NULL-typed, and every consumer folds
    NULL into "not savings" (``buffer.py``, ``report_planner``), so a synced savings account
    counted as liquid.

    The tests missed it because they called ``_upsert_accounts`` with a hand-built dict that
    already contained the key, which asserts the reader and skips the wiring.

    ``cash_account_type`` is taken from the freshly-fetched ``/accounts/{uid}/details`` payload
    when there is one, else from the session entry's own ``raw`` — an opaque account has no
    useful ``raw``, which is exactly when the details call happens.
    """
    entry_raw = account_data.get("raw") or {}
    cash_account_type = (account_payload or {}).get("cash_account_type") or entry_raw.get(
        "cash_account_type"
    )
    uid = account_data["uid"]
    return {
        "id": uid,
        "uid": uid,
        "name": name or account_data.get("product") or iban or uid,
        "iban": iban,
        "currency": account_data.get("currency", "EUR"),
        "cash_account_type": cash_account_type,
        # The key that survives a re-link (#1179): from /details when it was fetched, else from
        # the session entry — the callback stores it for every account.
        "identification_hash": (
            (account_payload or {}).get("identification_hash") or entry_raw.get("identification_hash")
        ),
        "consent_expiry_date": (
            session_data.get("access", {}).get("valid_until") or session_data.get("valid_until")
        ),
    }


async def _find_existing_by_id(session: AsyncSession, account_id: str) -> Account | None:
    for pending in session.new:
        if isinstance(pending, Account) and pending.id == account_id:
            return pending

    for loaded in session.identity_map.values():
        if isinstance(loaded, Account) and loaded.id == account_id:
            return loaded

    return await session.get(Account, account_id)


async def _find_canonical_by_iban(
    session: AsyncSession, api_iban: str, account_id: str
) -> Account | None:
    for pending in session.new:
        if isinstance(pending, Account) and pending.id != account_id and pending.iban == api_iban:
            return pending

    for loaded in session.identity_map.values():
        if isinstance(loaded, Account) and loaded.id != account_id and loaded.iban == api_iban:
            return loaded

    canonical_result = await session.execute(
        select(Account).where(
            Account.iban == api_iban,
            Account.id != account_id,
        )
    )
    return canonical_result.scalar_one_or_none()


async def _find_canonical_by_hash(
    session: AsyncSession, ident_hash: str, account_id: str
) -> Account | None:
    """The row an earlier consent created for an account that has no IBAN to match on
    (PayPal identifies by e-mail), found through what that consent's session entry stored:
    `identification_hash` is the key Enable Banking keeps stable across consents, the
    callback stores it for every entry, and a consent the next one closed keeps its rows
    (#1179). An active row first, then the oldest, so a duplicate an earlier run made is
    folded into the row that holds the history."""
    entry_rows = (
        await session.execute(
            select(EnableBankingSessionAccount.uid, EnableBankingSessionAccount.account_id).where(
                EnableBankingSessionAccount.raw_payload["identification_hash"].as_string()
                == ident_hash,
                EnableBankingSessionAccount.uid != account_id,
            )
        )
    ).all()
    candidates: list[Account] = []
    for entry_uid, entry_account_id in entry_rows:
        for candidate_id in {entry_uid, entry_account_id or entry_uid}:
            found = await _find_existing_by_id(session, candidate_id)
            if found is not None and found.id != account_id and found not in candidates:
                candidates.append(found)
    if not candidates:
        return None
    candidates.sort(key=lambda acc: (not acc.is_active, acc.created_at or datetime.max))
    return candidates[0]


async def _entry_rows(
    session: AsyncSession, raw: dict, account_id: str, api_iban: str
) -> tuple[Account | None, Account | None]:
    """The row the listed id names, and the row an earlier consent made for the same account, which
    the run settles on when there is one: `_upsert_accounts` asks it, and the balance call (#1078)."""
    existing = await _find_existing_by_id(session, account_id)
    if api_iban and not _is_uuid_fallback(api_iban):
        return existing, await _find_canonical_by_iban(session, api_iban, account_id)
    if raw.get("identification_hash"):
        ident_hash = str(raw["identification_hash"])
        return existing, await _find_canonical_by_hash(session, ident_hash, account_id)
    return existing, None


async def _upsert_accounts(
    session: AsyncSession,
    raw_accounts: list[dict],
    *,
    live_uids: dict[str, str] | None = None,
    prefer_uids: set[str] | frozenset[str] = frozenset(),
) -> list[Account]:
    """
    Upsert accounts from API response into the database.
    Returns the list of Account ORM objects.

    `live_uids`, when given, is filled with the uid each returned row was listed under THIS
    run, keyed by the id the row keeps (#1103, #1179): a re-link issues a new uid for the same
    account, the row keeps its id, and every later call for it must use the new uid. When two
    entries land on one row, a uid in `prefer_uids` (its balance call succeeded) wins.
    """
    results: list[Account] = []
    seen_ids: set[str] = set()

    def _append_once(account: Account) -> None:
        if account.id in seen_ids:
            return
        seen_ids.add(account.id)
        results.append(account)

    def _note_live(account: Account, uid: str) -> None:
        if live_uids is None:
            return
        if account.id not in live_uids or uid in prefer_uids:
            live_uids[account.id] = uid

    for raw in raw_accounts:
        # `uid` is the primary account identifier in Enable Banking.
        account_id = raw.get("id") or raw.get("uid")
        if not account_id:
            continue
        api_iban = _normalize_iban(raw.get("identification", {}).get("iban") or raw.get("iban")) or account_id
        api_name = raw.get("name") or raw.get("product") or api_iban

        # `canonical_by_iban` also carries the match by identification hash: same role, same
        # handling below — the row an earlier consent created for this account (#1179).
        existing, canonical_by_iban = await _entry_rows(session, raw, account_id, api_iban)

        settled = canonical_by_iban or existing
        # A CLOSED ACCOUNT KEEPS THE BALANCE IT CLOSED ON (#1078, F21): no sync reads it any more.
        closed = settled is not None and settled.closed_on is not None
        latest_balance = float(raw["balance"]) if "balance" in raw and not closed else None

        # CASE 3 OF THE SIGN RULE, NAMED FOR THE OPERATOR (#410). `_extract_best_balance` has
        # already applied a credit/debit indicator if the provider sent one, so a POSITIVE figure
        # still standing here on a card is a sign nobody established. It is stored verbatim on
        # purpose — refusing means refusing to GUESS, not inventing a zero — and
        # `card_balance.measured_money` keeps a reader from adding it up. This line is the only
        # place the fact is stated before any response reaches a reader.
        if latest_balance is not None:
            kind = (
                settled.manual_account_kind if settled is not None else None
            ) or _seed_account_kind(raw, api_name)
            if card_balance.is_unverified(
                latest_balance,
                kind,
                is_manual=bool(settled.is_manual) if settled is not None else False,
                # This branch only runs when a balance ARRIVED, so the source is 'provider' by
                # construction; the warning is about the card SIGN, not about provenance.
                source="provider",
            ):
                card_balance.warn_sign_unestablished(account_id)

        if existing is not None:
            if canonical_by_iban is not None:
                if latest_balance is not None:
                    canonical_by_iban.balance = latest_balance
                    canonical_by_iban.balance_source = "provider"
                    canonical_by_iban.balance_as_of = today_local()
                # `last_synced` is written after this account's transaction phase (#1093), not here.
                canonical_by_iban.is_active = True
                if _is_uuid_fallback(canonical_by_iban.name) and not _is_uuid_fallback(api_name):
                    canonical_by_iban.name = api_name

                # Hide technical duplicates on opaque UID as separate accounts.
                if _is_uuid_fallback(existing.iban):
                    existing.is_active = False

                _note_live(canonical_by_iban, account_id)
                _append_once(canonical_by_iban)
                continue

            # Always refresh the balance. NOT `last_synced` (#1093): that column means the
            # transaction phase of this account finished, and it is written there — inside the
            # per-account transaction, so a failed account keeps the stamp it had.
            if latest_balance is not None:
                existing.balance = latest_balance
                existing.balance_source = "provider"
                existing.balance_as_of = today_local()
            existing.is_active = True
            # Only overwrite IBAN/name when the current value is still a UUID fallback
            # so user-defined names are preserved.
            if _is_uuid_fallback(existing.iban) and not _is_uuid_fallback(api_iban):
                existing.iban = api_iban
            if _is_uuid_fallback(existing.name) and not _is_uuid_fallback(api_name):
                existing.name = api_name
            # Seed the type only when still untyped, so a user-set kind is never overwritten.
            # The SOURCE travels with it (#413): written together, or a later reader cannot tell a
            # guessed kind from a stated one — and the guessed ones are the only ones worth
            # checking, because a card standing as a payment account counts as spendable money.
            if existing.manual_account_kind is None:
                existing.manual_account_kind, existing.account_kind_source = (
                    _seed_account_kind_with_source(raw, api_name)
                )
            _note_live(existing, account_id)
            _append_once(existing)
        else:
            if canonical_by_iban is not None:
                if latest_balance is not None:
                    canonical_by_iban.balance = latest_balance
                    canonical_by_iban.balance_source = "provider"
                    canonical_by_iban.balance_as_of = today_local()
                # `last_synced` is written after this account's transaction phase (#1093), not here.
                canonical_by_iban.is_active = True
                if _is_uuid_fallback(canonical_by_iban.name) and not _is_uuid_fallback(api_name):
                    canonical_by_iban.name = api_name
                _note_live(canonical_by_iban, account_id)
                _append_once(canonical_by_iban)
                continue

            seeded_kind, seeded_source = _seed_account_kind_with_source(raw, api_name)
            account = Account(
                id=account_id,
                iban=api_iban,
                name=api_name,
                # THE PLACEHOLDER, AND THE COLUMN THAT SAYS SO (#412). `balance` is NOT NULL, so a
                # provider that stated nothing still needs a value written here — but `0.0` reads
                # exactly like a bank saying "you hold nothing", and every total then sums a figure
                # nobody stated. `balance_source` carries the difference; `card_balance` refuses it
                # at every fold. `absent` is written HERE AND ONLY HERE: on an update a missing
                # balance means today's fetch failed and the stored figure is still a real, if
                # stale, measurement.
                balance=latest_balance if latest_balance is not None else 0.0,
                balance_source="provider" if latest_balance is not None else card_balance.ABSENT,
                # NULL when nobody stated it, for the same reason `balance_source` says `absent`
                # there: a placeholder is not a measurement, so it anchors nothing (#626).
                balance_as_of=today_local() if latest_balance is not None else None,
                currency=raw.get("currency", "EUR"),
                # No stamp yet: `last_synced` is written when this account's transactions
                # have been fetched (#1093), and a first fetch that fails leaves it NULL.
                last_synced=None,
                is_active=True,
                # Seed a best-effort savings/checking type so a synced savings account is
                # counted by the savings tile without manual action. A new account is
                # untyped, so this is its initial value (a user can override it afterwards;
                # it is never re-seeded).
                manual_account_kind=seeded_kind,
                account_kind_source=seeded_source,
            )
            session.add(account)
            _note_live(account, account_id)
            _append_once(account)

    # Keep the earliest expiry over all accounts so warnings align with the
    # first consent that expires.
    global _expiry_date
    earliest_expiry: date | None = None
    for raw in raw_accounts:
        expiry_raw = raw.get("consent_expiry_date") or raw.get("expiry_date")
        parsed = _parse_expiry_date(expiry_raw)
        if parsed and (earliest_expiry is None or parsed < earliest_expiry):
            earliest_expiry = parsed
    if earliest_expiry is not None:
        _expiry_date = earliest_expiry

    return results


def _amount_of(raw: dict) -> tuple[float, str] | None:
    """`_amount_of_exact` as the float the sync computes with (ADR-0003 until #1849), through the
    money core's one conversion (#1848); None as well for a figure past what a float holds, which
    `float()` made an infinity and the finite check refused."""
    exact = _amount_of_exact(raw)
    if exact is None:
        return None
    try:
        return to_float_for_unconverted(exact[0]), exact[1]
    except ValueError:
        return None


def _amount_of_exact(raw: dict) -> tuple[Decimal, str] | None:
    """The row's amount (as the bank signs it, before the indicator) and currency, read into a
    `Decimal`, exactly (#1848), or None when it has no readable amount: none at all, null, not a
    number, not finite (#1776). An amount the bank left out used to read as 0.0, and was written as
    a booking of nothing."""
    # Enable Banking amount lives in transaction_amount.amount (nested)
    raw_amount = raw.get("transaction_amount") or raw.get("amount", {})
    if isinstance(raw_amount, dict):
        amount, currency = raw_amount.get("amount"), raw_amount.get("currency", "EUR")
    else:
        amount, currency = raw_amount, raw.get("currency", "EUR")
    try:
        return decimal_from_json(amount), currency
    except (TypeError, ValueError):
        return None


def _listed_day(raw: dict) -> date | None:
    """The day `_upsert_transactions` files the row on (booking, then value, then payment date),
    or None when it has none it can read."""
    day = raw.get("booking_date") or raw.get("value_date") or raw.get("transaction_date")
    try:
        return date.fromisoformat(str(day)[:10]) if day else None
    except ValueError:
        return None


async def _upsert_transactions(
    session: AsyncSession,
    account_id: str,
    raw_transactions: list[dict],
    *,
    source_account_iban: str | None = None,
    source_account_name: str | None = None,
    arrivals: SyncArrivals | None = None,
    unreadable: set[str] | None = None,
) -> int:
    """
    Upsert transactions for a single account.
    Skips transactions with ``is_manual_override = True``, unless the stored row is pending: its
    booking then lands with the reader's category and override kept (IMP-4).
    Returns the number of NEW rows: ones not stored before this call (#1390). A row the bank
    sends again, changed or not, is merged and not counted, so the overlap window every
    incremental sync re-reads does not come back as new transactions on every run.
    ``arrivals``, when given, is told every row written with its booking date and whether it is a
    new booking: what the check after the pages reads (#1455, ``same_booking``). A row the reader
    edited is told too, though not written: the bank still lists it (#1606). A payment the bank did
    not carry out (``RJCT``, ``CNCL``) is neither written nor told.
    A row without a readable amount or date is not written either (#1776): its id goes into
    ``unreadable``, when given, and a stored row under that id is told to ``arrivals`` as listed,
    so the check does not take it for one the bank stopped listing.
    """
    count = 0
    seen_txn_ids: set[str] = set()
    resolved_source_account_iban = _normalize_iban(source_account_iban)
    resolved_source_account_name = source_account_name

    if resolved_source_account_iban is None or resolved_source_account_name is None:
        source_account = await session.get(Account, account_id)
        if source_account is not None:
            if resolved_source_account_iban is None:
                resolved_source_account_iban = _normalize_iban(source_account.iban)
            if resolved_source_account_name is None:
                resolved_source_account_name = source_account.name

    # Preload all existing transactions referenced by this batch in one query
    # (both the raw IDs and their account-namespaced variants), so the per-row
    # lookup below is O(1) instead of scanning ``session.new`` +
    # ``session.identity_map`` for every incoming transaction. Loading the rows
    # warms the identity map, so ``session.get`` resolves them without a query.
    candidate_ids: set[str] = set()
    for raw in raw_transactions:
        candidate = raw.get("id") or raw.get("entry_reference") or raw.get("transaction_id")
        if not candidate:
            continue
        candidate = str(candidate)
        candidate_ids.add(candidate)
        candidate_ids.add(f"{account_id}:{candidate}")
    if candidate_ids:
        await session.execute(
            select(Transaction).where(Transaction.id.in_(candidate_ids))
        )

    async def _find_existing(txn_id: str) -> Transaction | None:
        # Newly added (not-yet-flushed) rows are not in the identity map, so they
        # are checked explicitly to preserve within-batch dedup visibility.
        for pending in session.new:
            if isinstance(pending, Transaction) and pending.id == txn_id:
                return pending

        # Resolves from the identity map (warmed above) without a query; only
        # falls back to the DB for IDs not seen in the preload.
        return await session.get(Transaction, txn_id)

    def _listed_unreadably(txn_id: str, existing: Transaction | None, raw: dict) -> None:
        # Not written, and not gone either (#1776): the bank still lists the row, only not in a
        # form this can read, so a pending row skipped here is not hidden as no longer listed.
        if unreadable is not None:
            unreadable.add(txn_id)
        if existing is not None and arrivals is not None:
            arrivals.note(txn_id, existing.booking_date, is_new=False, pending=is_pending(raw))

    for raw in raw_transactions:
        # Enable Banking uses 'entry_reference' or 'transaction_id' as ID
        raw_txn_id = (
            raw.get("id")
            or raw.get("entry_reference")
            or raw.get("transaction_id")
        )
        if not raw_txn_id:
            # The id is what is missing, so the line names the account and nothing of the row (#1390);
            # the caller counts it in the account's note (`_without_id`, #1972).
            logger.warning("Skipping transaction without an id: account=%s", account_id)
            continue
        raw_txn_id = str(raw_txn_id)

        txn_id = raw_txn_id
        existing = await _find_existing(txn_id)

        # Some providers deliver IDs that are not globally unique across accounts.
        # Namespace only on account collision so existing IDs stay stable.
        if existing is not None and existing.account_id not in (None, account_id):
            txn_id = f"{account_id}:{raw_txn_id}"
            existing = await _find_existing(txn_id)
            logger.info(
                "Transaction ID collision detected, using namespaced ID: raw=%s account=%s resolved=%s",
                raw_txn_id,
                account_id,
                txn_id,
            )

        if txn_id in seen_txn_ids:
            continue
        seen_txn_ids.add(txn_id)

        # A payment the bank did not carry out, rejected or cancelled, is not a transaction (#1606).
        # It is not written, and a row stored under its id (the pending row it was) is then one the
        # bank no longer lists, which the check after the pages hides.
        if is_refused(raw):
            logger.info(
                "Skipping a transaction the bank did not carry out: account=%s txn=%s",
                account_id,
                txn_id,
            )
            continue

        # Listed again, a row the sync hid because the bank had stopped listing it stands again
        # (#1606) with the move it gave back (#1566). A row the reader hid stays hidden; one a loan
        # keeps hidden (#1952) keeps the sync's note in the context below, so the next run asks.
        still_hidden = (
            await bring_back_if_hidden_by_sync(session, existing) if existing is not None else None
        )

        # Check if this transaction already exists and has a manual override. A row the reader
        # filed while the bank still listed it pending is the exception (IMP-4): its booking under
        # the same id carries the bank's facts (amount, dates, status), which are not the reader's
        # to keep; frozen, the row kept the pending amount and stood as unbooked for good. Below,
        # it is written with the reader's category and override kept.
        if (
            existing is not None
            and existing.is_manual_override
            and not is_pending(existing.raw_payload)
        ):
            # Still listed (#1606): the check after the pages must not take a row the reader
            # edited for one the bank stopped listing.
            if arrivals is not None:
                arrivals.note(txn_id, existing.booking_date, is_new=False, pending=is_pending(raw))
            continue

        readable = _amount_of(raw)
        if readable is None:
            # Never log raw_amount's content: it's untrusted EB payload data (usually a
            # dict), and a %r-repr of it survives redact_sensitive_text's regexes (a
            # single-quoted `'amount': '...'` shape doesn't match the field:value or
            # "field":value patterns they look for). Log its shape, not its value.
            logger.warning(
                "Skipping transaction without a readable amount: account=%s txn=%s "
                "raw_amount_type=%s",
                account_id,
                txn_id,
                type(raw.get("transaction_amount") or raw.get("amount")).__name__,
            )
            _listed_unreadably(txn_id, existing, raw)
            continue
        amount_val, currency = readable

        # Debit = negative, credit = positive (PSD2 standard). Item 2.6 — always
        # derive the sign from the indicator, regardless of the current sign of
        # the provider amount (a DBIT with an already-negative amount or a CRDT
        # with a negative amount was previously not corrected).
        credit_debit = raw.get("credit_debit_indicator", "").upper()
        if credit_debit == "DBIT":
            amount_val = -abs(amount_val)
        elif credit_debit == "CRDT":
            amount_val = abs(amount_val)

        # Counterparty info
        creditor = raw.get("creditor", {}) or {}
        debtor = raw.get("debtor", {}) or {}
        counterparty = creditor if credit_debit == "DBIT" else debtor

        # remittance_information can be a list of strings OR dicts.
        # Keep all relevant lines, not just the first.
        remittance_raw = raw.get("remittance_information", []) or []
        remittance_text = _extract_remittance_text(remittance_raw)

        creditor_account = raw.get("creditor_account")
        debtor_account = raw.get("debtor_account")
        preferred_counterparty_account = creditor_account if credit_debit == "DBIT" else debtor_account
        secondary_counterparty_account = debtor_account if credit_debit == "DBIT" else creditor_account

        raw_counterparty_iban = raw.get("counterparty_iban")
        if not isinstance(raw_counterparty_iban, str):
            raw_counterparty_iban = None

        counterparty_name = (
            raw.get("counterparty_name")
            or counterparty.get("name")
            or remittance_text
        )
        counterparty_iban = (
            raw_counterparty_iban
            or _extract_iban_from_party_account(preferred_counterparty_account if isinstance(preferred_counterparty_account, dict) else None)
            or _extract_iban_from_party_account(secondary_counterparty_account if isinstance(secondary_counterparty_account, dict) else None)
            or _extract_iban_from_party_account(creditor.get("creditor_account") if isinstance(creditor, dict) else None)
            or _extract_iban_from_party_account(debtor.get("debtor_account") if isinstance(debtor, dict) else None)
        )
        counterparty_iban = _normalize_iban(counterparty_iban)

        # Description
        description = (
            raw.get("description")
            or raw.get("reference_number")
            or remittance_text
        )
        # original_description: raw source text, stored once on the first sync.
        # Never overwritten so there is always an unedited reference text.
        original_description_raw = (
            raw.get("description")
            or raw.get("reference_number")
            or remittance_text
        )

        # #9: recover the full, clean counterparty name from the structured SEPA remittance —
        # the un-truncated `Naam:` field and, for iDEAL/Wero P2P, the real person with the
        # "via <bank> Betaalverzoek" tag stripped. The biggest lever on the uncategorised
        # tail. Falls back to the name above when there is no structured `Naam:`.
        counterparty_name = refine_counterparty_name(
            counterparty_name, remittance_raw, description
        )

        booking_date_raw = (
            raw.get("booking_date") or raw.get("value_date") or raw.get("transaction_date")
        )
        value_date_raw = (
            raw.get("value_date") or raw.get("booking_date") or raw.get("transaction_date")
        )

        if not booking_date_raw:
            logger.warning(
                "Skipping transaction without booking/value date: account=%s txn=%s",
                account_id,
                txn_id,
            )
            _listed_unreadably(txn_id, existing, raw)
            continue

        try:
            booking_date_parsed = date.fromisoformat(str(booking_date_raw)[:10])
        except ValueError:
            logger.warning(
                "Skipping transaction with invalid booking date: account=%s txn=%s booking=%r",
                account_id,
                txn_id,
                booking_date_raw,
            )
            _listed_unreadably(txn_id, existing, raw)
            continue

        value_date_parsed = None
        if value_date_raw:
            try:
                value_date_parsed = date.fromisoformat(str(value_date_raw)[:10])
            except ValueError:
                # Item 2.7 — do not silently mask parse errors; log for traceability.
                logger.warning(
                    "Could not parse value_date, falling back to None: account=%s txn=%s value_date=%r",
                    account_id,
                    txn_id,
                    value_date_raw,
                )
                value_date_parsed = None

        # transaction_date: actual moment of payment (may be weekend).
        # booking_date is the authoritative bank-clearing date.
        _raw_txn_date = raw.get("transaction_date")
        transaction_date_parsed: date | None = None
        if isinstance(_raw_txn_date, str) and len(_raw_txn_date) >= 10:
            with contextlib.suppress(ValueError):
                transaction_date_parsed = date.fromisoformat(_raw_txn_date[:10])

        city = _extract_city_from_transaction_payload(raw)
        raw_payload = {
            **raw,
            **({"city": city} if city else {}),
            "_balance_sync_context": {
                "source_account_id": account_id,
                "source_account_iban": resolved_source_account_iban,
                "source_account_name": resolved_source_account_name,
                "raw_transaction_id": raw_txn_id,
                "stored_transaction_id": txn_id,
                "counterparty_iban": counterparty_iban,
                "counterparty_name": counterparty_name,
                "credit_debit_indicator": credit_debit or None,
                **({HIDDEN_BY_SYNC_KEY: still_hidden} if still_hidden else {}),
            },
        }

        from app.services.recurring_expenses import extract_sepa_mandate_ref

        txn = Transaction(
            id=txn_id,
            account_id=account_id,
            booking_date=booking_date_parsed,
            value_date=value_date_parsed,
            transaction_date=transaction_date_parsed,
            amount=amount_val,
            # SQLite does not enforce VARCHAR(n): a provider value wider than the column
            # is stored as-is. Cap every provider-supplied string here — an EB
            # counterparty account can carry a non-IBAN `other.identification`, and a
            # currency code is not guaranteed to be 3 characters.
            currency=currency[:3] if isinstance(currency, str) and currency else "EUR",
            counterparty_name=counterparty_name[:255] if counterparty_name else counterparty_name,
            counterparty_iban=counterparty_iban[:34] if counterparty_iban else counterparty_iban,
            description=description[:500] if description else description,
            original_description=original_description_raw,
            raw_payload=raw_payload,
            sepa_mandate_ref=extract_sepa_mandate_ref(raw_payload),
            category_id=raw.get("category_id"),
            is_manual_override=False,
            is_internal_transfer=False,
            matched_transfer_id=None,
        )

        # Preserve internal-transfer status so sync reruns do not double-process.
        if existing is not None:
            txn.is_internal_transfer = existing.is_internal_transfer
            txn.matched_transfer_id = existing.matched_transfer_id
            # A REPEATED ROW IS NOT A NEW ROW (#1184). The provider sends no category, so the
            # transient object carried None here and the merge wiped the stored verdict on
            # every re-fetch, to be re-derived in the categorisation phase: an install's whole
            # history stood uncategorised for the length of a sync. The verdict stands until
            # a rule or the reader changes it.
            if txn.category_id is None:
                txn.category_id = existing.category_id
            if existing.is_manual_override:
                # Filed by hand while pending (IMP-4): the reader's category and override stand,
                # as do their note, label, lock and split, which this row does not carry.
                txn.category_id = existing.category_id
                txn.is_manual_override = True
            # Keep the original description if it was already set earlier (never overwrite).
            if existing.original_description is not None:
                txn.original_description = existing.original_description

        # What this run delivered, for the check after the pages (#1455): the days it covers, and
        # which rows are new bookings rather than a repeat or a pending one.
        if arrivals is not None:
            arrivals.note(txn_id, booking_date_parsed, is_new=existing is None, pending=is_pending(raw))
        await session.merge(txn)
        if existing is None:
            count += 1

    return count


async def compute_net_worth_eur(session: AsyncSession) -> float | None:
    """Current total net worth in EUR: active account balances + investments + crypto +
    manual assets − manual liabilities, each FX-converted. The single source of truth for
    "net worth right now" — used both to record the daily snapshot and to read the live
    value, so today's figure is consistent with the historical snapshot series.
    """
    from app.services.net_worth import compute_net_worth_traced

    # One net-worth composition, not two: delegate to the traced implementation (the single
    # source of truth) and return only its value, so there is no second one to drift from it.
    # ``None`` when a currency the figure folds has no rate. The one caller that PERSISTS this —
    # the daily snapshot below — skips the day on that None and asks nothing wider (#1626); the
    # read callers get the absence and print the dash.
    value, _trace = await compute_net_worth_traced(session)
    return value


async def record_net_worth_snapshot(session: AsyncSession) -> None:
    """
    Sum all active account balances (and investments), converted to EUR,
    and upsert a daily snapshot.
    Idempotent: running multiple times on the same day updates the value.

    REFUSES to record when a currency the figure folds has no loaded rate (#166). The
    figure is then withheld, and this row PERSISTS: NetWorthSnapshot has no flags column, so a
    degraded value written here is replayed as fact by every later history read. A trace
    flag cannot reach a number already stored.

    Same contract as `crypto_service.sync_wallet`: skip and keep the last good state
    rather than write a known-wrong one. The next sync records correctly once a rate loads.
    """
    # THE FIGURE'S OWN REFUSAL IS THE GATE (#1626). This refused first on every held currency
    # without a rate (`fx_health.currencies_valued_without_a_rate`): every row of every account,
    # closed accounts and old bookings included. Net worth folds active balances, investments and
    # assets only, and a code the ECB never publishes (AED, VND and the like) never gets a rate, so
    # one such booking on a closed account stopped the history from that night on, for good, while
    # the dashboard showed the figure. `compute_net_worth_eur` is None exactly when a currency IT
    # folds has no rate (or a card balance has no sign), and its trace names the currency on the
    # dashboard the same day.
    total = await compute_net_worth_eur(session)
    if total is None:
        logger.warning(
            "Net-worth snapshot skipped: the figure is withheld (a currency it folds has no EUR "
            "rate, or a card balance has no sign) — recording would persist a guess as history."
        )
        return
    today = today_local()

    # Per-account rows (id + balance) for the per-account sparkline snapshots below.
    # The kind comes along because a snapshot is HISTORY: an unverified card balance written here
    # is replayed as fact by every later read, exactly as the docstring above says about a 1:1 FX
    # estimate. The skip uses `card_balance.is_unverified`: a NaN in
    # `AccountBalanceSnapshot.balance` (also NOT NULL) fails at COMMIT and takes the whole sync
    # transaction with it, and `balance or 0.0` below would not absorb it either, because NaN is
    # truthy.
    active_accounts = [
        row
        for row in (await session.execute(
            select(
                Account.id,
                Account.balance,
                Account.currency,
                Account.manual_account_kind,
                Account.is_manual,
                Account.balance_source,
            ).where(Account.is_active.is_(True))
        )).all()
        if not card_balance.is_unverified(row[1], row[3], is_manual=row[4], source=row[5])
    ]

    # Find existing snapshot for today
    existing = await session.execute(
        select(NetWorthSnapshot).where(NetWorthSnapshot.snapshot_date == today)
    )
    snapshot = existing.scalar_one_or_none()

    if snapshot is None:
        snapshot = NetWorthSnapshot(snapshot_date=today, total_balance=total)
        session.add(snapshot)
    else:
        snapshot.total_balance = total

    # Per-account snapshots (back the per-account balance sparklines).
    existing_per_account = await session.execute(
        select(AccountBalanceSnapshot).where(
            AccountBalanceSnapshot.snapshot_date == today
        )
    )
    by_account = {row.account_id: row for row in existing_per_account.scalars().all()}
    for account_id, balance, _currency, _kind, _is_manual, _source in active_accounts:
        row = by_account.get(account_id)
        if row is None:
            session.add(
                AccountBalanceSnapshot(
                    account_id=account_id,
                    snapshot_date=today,
                    # nan-ok: `Account.balance` is NOT NULL with default 0.0 (models/account.py); `0.0 or 0.0` is 0.0 and a NaN is truthy and passes (#744)
                    balance=balance or 0.0,
                )
            )
        else:
            # nan-ok: same column, same rule — nothing absent can reach this line (#744)
            row.balance = balance or 0.0

    # Bootstrap history for accounts that have (almost) no snapshots yet, so the
    # sparkline is populated immediately instead of only filling up over time.
    # Flush first so today's just-added rows are visible to the queries below
    # (the session runs with autoflush disabled).
    await session.flush()
    counts = await session.execute(
        select(
            AccountBalanceSnapshot.account_id, func.count()
        ).group_by(AccountBalanceSnapshot.account_id)
    )
    count_map: dict[str, int] = dict(counts.all())
    need_backfill = [
        account_id
        for account_id, _balance, _currency, _kind, _is_manual, _source in active_accounts
        if count_map.get(account_id, 0) < 2
    ]
    if need_backfill:
        await backfill_account_balance_snapshots(session, account_ids=need_backfill)


async def backfill_account_balance_snapshots(
    session: AsyncSession,
    *,
    account_ids: list[str] | None = None,
    days: int = 90,
) -> int:
    """Reconstruct historical daily balance snapshots from transactions.

    Works backward from each account's current balance: the balance at the end
    of day ``D`` equals the current balance minus every transaction booked after
    ``D``. Fills the last ``days`` days. Existing snapshots are never overwritten,
    so this is safe to run repeatedly and complements the live daily recording.
    Accounts without transactions (e.g. manual accounts) get a flat line at their
    current balance, which is the honest reconstruction. A booking in another
    currency than the account's ends the walk: its day is the last one written
    (#1559).

    Returns the number of snapshot rows created.
    """
    today = today_local()
    start = today - timedelta(days=days)

    acc_query = select(
        Account.id,
        Account.balance,
        Account.currency,
        Account.manual_account_kind,
        Account.is_manual,
        Account.balance_source,
    ).where(Account.is_active.is_(True))
    if account_ids is not None:
        acc_query = acc_query.where(Account.id.in_(account_ids))
    # An unverified card balance is not a starting point to walk backwards from (#410): every
    # reconstructed day would inherit its unestablished sign, and ninety wrong days read exactly
    # like ninety measured ones. This function is also reached from startup and from `force_sync`,
    # so the skip lives here rather than relying on the caller above having returned early.
    accounts = [
        (account_id, balance, (currency or "EUR").upper())
        for account_id, balance, currency, kind, is_manual, source in (await session.execute(acc_query)).all()
        if not card_balance.is_unverified(balance, kind, is_manual=is_manual, source=source)
    ]

    account_id_list = [account_id for account_id, _balance, _currency in accounts]
    currency_by_account = {account_id: currency for account_id, _balance, currency in accounts}

    # Fetch existing snapshot dates and transactions for all accounts in two
    # grouped queries, then bucket by account_id, instead of issuing two queries
    # per account (2K round-trips for K accounts on first sync).
    existing_dates_by_account: dict[str, set[date]] = {}
    day_delta_by_account: dict[str, dict[date, float]] = {}
    foreign_days_by_account: dict[str, set[date]] = {}
    if account_id_list:
        existing_rows = await session.execute(
            select(
                AccountBalanceSnapshot.account_id, AccountBalanceSnapshot.snapshot_date
            ).where(
                AccountBalanceSnapshot.account_id.in_(account_id_list),
                AccountBalanceSnapshot.snapshot_date >= start,
            )
        )
        for acc_id, snapshot_date in existing_rows.all():
            existing_dates_by_account.setdefault(acc_id, set()).add(snapshot_date)

        tx_rows = await session.execute(
            select(
                Transaction.account_id,
                Transaction.booking_date,
                Transaction.amount,
                Transaction.currency,
            ).where(
                Transaction.account_id.in_(account_id_list),
                Transaction.booking_date > start,
                # A soft-merged duplicate keeps its amount, so counting it here
                # subtracts it a second time and shifts EVERY earlier day in the
                # backwards walk, not just its own (ADR-0013). But a bank row the
                # reader HID is its own survivor, and the bank's balance still
                # holds it: the third walk takes the predicate the other two do
                # since #1345, or every snapshot before a hidden row is off by it.
                moved_its_balance(),
            )
        )
        for acc_id, booking_date, amount, currency in tx_rows.all():
            if (currency or "EUR").upper() != currency_by_account[acc_id]:
                # A BOOKING IN ANOTHER CURRENCY ENDS THE WALK (#1559). Taken off raw it added two
                # currencies, twenty dollars as twenty euros on every day before it, and what it
                # moved in this account's own currency was the bank's rate of its day, which is not
                # on file. So its day is the last one written; the net-worth history and the
                # transaction list's running balance stop at the same booking.
                foreign_days_by_account.setdefault(acc_id, set()).add(booking_date)
                continue
            day_delta = day_delta_by_account.setdefault(acc_id, {})
            # nan-ok: `Transaction.amount` is NOT NULL (models/transaction.py); defensive, absorbs nothing (#744)
            day_delta[booking_date] = day_delta.get(booking_date, 0.0) + (amount or 0.0)

    created = 0
    for account_id, current_balance, _currency in accounts:
        existing_dates = existing_dates_by_account.get(account_id, set())
        day_delta = day_delta_by_account.get(account_id, {})
        foreign_days = foreign_days_by_account.get(account_id, set())

        # balance_end_of_day(D-1) = balance_end_of_day(D) - (amounts booked on D)
        # nan-ok: `Account.balance` is NOT NULL with default 0.0 (models/account.py) — the walk starts from a stated figure, never from an absent one (#744)
        balance = current_balance or 0.0
        day = today
        while day >= start:
            if day not in existing_dates:
                session.add(
                    AccountBalanceSnapshot(
                        account_id=account_id,
                        snapshot_date=day,
                        balance=balance,
                    )
                )
                created += 1
            if day in foreign_days:
                break
            balance -= day_delta.get(day, 0.0)
            day -= timedelta(days=1)

    return created







# The per-account page buffer (#419). Pages are held in RAM so that no HTTPS await happens with
# the SQLite write lock open. MEASURED on this box's own stored payloads on 2026-08-19 (n=3278
# real Enable Banking transactions, `_balance_sync_context` and `city` removed): one raw
# transaction is ~1.0 kB of JSON and ~5.6 kB as a parsed dict tree, so this cap is a ~53 MB
# ceiling. It sits ABOVE the largest full account history on record here (6 689 transactions,
# ~36 MB) so it never fires on a legitimate backfill, and at ~5% of the RAM of the smallest
# supported box (README.md: 1 GB). Re-measure with
#   SELECT AVG(LENGTH(raw_payload)) FROM transactions
# if a new provider's payloads look fatter.
#
# NOT IN `enable_banking.py`: the client's own wrapper feeds `force_sync_account`, which DELETES
# the account's rows before refetching them — a cap applied there would silently truncate a
# refetch of data it had just deleted. The cap belongs to the buffer, and the buffer lives here.
_MAX_BUFFERED_TRANSACTIONS = 10_000
_RAW_TRANSACTION_BYTES = 5_600  # measured, above; used only for the log line


async def sync_all_accounts(session: AsyncSession, *, sync_reserved: bool = False) -> SyncStatus:
    """
    Full sync cycle:
    1. Fetch accounts from API → upsert to DB
    2. For each account, fetch transactions (history backfill + incremental overlap) → upsert to DB
    3. Record daily net-worth snapshot
    4. Run Phase 3 stubs (match transfers + categorize)

    Sets module-level state flags and returns the resulting :class:`SyncStatus`.
    Concurrent calls are rejected immediately (returns current status with
    ``is_syncing=True``).
    """
    global _is_syncing, _last_sync_at, _accounts_synced
    global _phase, _progress_message, _current_account_id, _current_account_name
    global _current_date_from, _current_date_to, _accounts_total, _transactions_synced
    global _last_error
    global _marked_duplicate

    if not sync_reserved:
        reserved = await reserve_sync_run(
            phase="session",
            message="Fetching linked sessions",
        )
        if not reserved:
            logger.warning("sync_all_accounts: already running, skipping.")
            return get_sync_status()
    else:
        _phase = "session"
        _progress_message = "Fetching linked sessions"
        _last_error = None

    settings = get_settings()

    try:
        # Load all stored sessions (one per linked bank consent).
        all_sessions = await load_sessions_db(
            session,
            fallback_file=settings.ENABLE_BANKING_SESSION_FILE,
        )
        if not all_sessions:
            raise EnableBankingError(
                "No Enable Banking sessions found. "
                "Go to GET /api/v1/sync/connect to link an account."
            )

        global _expiry_date
        # A SESSION PAST ITS OWN valid_until IS NOT SPOKEN TO (#1043): its first page threw, booked as
        # an interruption or a provider error, and "Sync failed" went out every six hours. It is
        # skipped with one log line; its accounts and its date are handled after the upsert, below.
        lapsed_sessions = [s for s in all_sessions if _session_lapsed(s)]
        ended_sessions: list[dict] = []
        if lapsed_sessions:
            logger.warning(
                "Skipping %d lapsed session(s), valid_until in the past: %s — link the bank again.",
                len(lapsed_sessions),
                ", ".join(str(s.get("session_id")) for s in lapsed_sessions),
            )
            all_sessions = [s for s in all_sessions if not _session_lapsed(s)]
        raw_accounts: list[dict] = []
        skipped_opaque_uids: set[str] = set()
        provider_balance_uids: set[str] = set()
        provider_balance_ibans: set[str] = set()
        # A refused /balances per uid, as the note it becomes (#1399); moved onto the id the row
        # keeps once `_upsert_accounts` has said which row that is.
        balance_failed_uids: dict[str, str] = {}

        _set_progress(phase="accounts", message="Loading account metadata")

        hash_alias_map: dict[str, dict[str, str]] = {}
        for session_data in all_sessions:
            for account_entry in get_session_accounts(session_data):
                iban = account_entry.get("iban")
                if not iban or _is_uuid_fallback(iban):
                    continue
                account_raw = account_entry.get("raw")
                for ident_hash in _extract_identification_hashes(account_raw):
                    hash_alias_map[ident_hash] = {
                        "iban": iban,
                        "name": account_entry.get("name") or "",
                        "currency": account_entry.get("currency") or "EUR",
                    }

        any_closed = (
            await session.scalar(select(Account.id).where(Account.closed_on.is_not(None)).limit(1))
        ) is not None
        async with EnableBankingClient() as client:
            for session_data in all_sessions:
                if not get_session_accounts(session_data):
                    logger.warning(
                        "Session %s has no accounts, skipping.",
                        session_data.get("session_id"),
                    )
                    continue

                # Refresh session expiry.
                session_id = session_data.get("session_id")
                ended_status: str | None = None
                try:
                    refreshed = await client.get_session(session_id)
                    original_accounts = session_data.get("accounts", [])
                    session_data.update(refreshed)
                    refreshed_accounts = refreshed.get("accounts", [])
                    if refreshed_accounts and all(isinstance(a, str) for a in refreshed_accounts):
                        session_data["accounts"] = original_accounts
                    elif (
                        original_accounts
                        and isinstance(refreshed_accounts, list)
                        and len(refreshed_accounts) > len(original_accounts)
                    ):
                        # Some providers return all accounts here instead of only
                        # the account linked to this session. Keep the local
                        # session scope in that case.
                        session_data["accounts"] = original_accounts
                    await upsert_session_db(session, session_data)
                    # GRENS 1 OF 3 (#419). `upsert_session_db` FLUSHES, which is where SQLite
                    # takes the write lock, and everything below here is network: /details,
                    # /balances, then account #1's pagination. The flush stays in `session_store`;
                    # the boundary belongs to the caller that knows what comes next.
                    await session.commit()
                    expiry_raw = (
                        refreshed.get("access", {}).get("valid_until")
                        or refreshed.get("valid_until")
                    )
                    parsed = _parse_expiry_date(expiry_raw)
                    # Keep the earliest expiry date over all sessions.
                    if parsed and (_expiry_date is None or parsed < _expiry_date):
                        _expiry_date = parsed
                    status = refreshed.get("status")
                    if status and str(status).upper() != "AUTHORIZED":
                        ended_status = str(status)
                except EnableBankingError as exc:
                    # Non-fatal: continue syncing accounts, but record WHY the expiry refresh failed.
                    logger.warning(
                        "Could not refresh session %s expiry: status=%s code=%s",
                        session_id, getattr(exc, "status_code", "?"), getattr(exc, "error_code", "?"),
                    )
                if ended_status is not None:
                    # A SESSION THE BANK NO LONGER AUTHORIZES IS NOT SPOKEN TO (#1972), as a lapsed one
                    # is not: every call is refused, and its first page read as an interruption.
                    logger.warning(
                        "Skipping session %s: status %s, not AUTHORIZED — link the bank again.",
                        session_id, ended_status,
                    )
                    ended_sessions.append(session_data)
                    continue

                account_entries = get_session_accounts(session_data)
                # Set when /details resolved an entry the row stored without an IBAN (#1176);
                # the session is then persisted again after its accounts, below.
                session_entries_resolved = False

                for account_data in account_entries:
                    uid = account_data["uid"]
                    account_iban = account_data.get("iban")
                    account_name = account_data.get("name")
                    account_raw = account_data.get("raw")

                    if not account_iban or _is_uuid_fallback(account_iban):
                        for ident_hash in _extract_identification_hashes(account_raw):
                            alias = hash_alias_map.get(ident_hash)
                            if alias is None:
                                continue
                            account_iban = alias.get("iban") or account_iban
                            account_name = account_name or alias.get("name") or uid
                            if alias.get("currency"):
                                account_data["currency"] = alias["currency"]
                            break

                    # Fallback: some sessions only contain UID/hash metadata.
                    # Kept in scope past the try: it is also the best source of
                    # `cash_account_type` for an opaque account, whose session entry has none.
                    account_payload: dict | None = None
                    if not account_iban or _is_uuid_fallback(account_iban):
                        try:
                            account_payload = await client._get(f"/accounts/{uid}/details")
                            extracted_iban = _extract_iban_from_account_payload(account_payload)
                            if extracted_iban:
                                account_iban = extracted_iban
                            fetched_name = account_payload.get("name") or account_payload.get("product") or account_payload.get("owner_name")
                            if fetched_name and not _is_uuid_fallback(fetched_name):
                                account_name = fetched_name
                            elif not account_name or _is_uuid_fallback(account_name):
                                account_name = fetched_name or account_name

                            extracted_balance = _extract_balance_from_account_payload(account_payload)
                            if extracted_balance is not None:
                                account_data["balance"] = extracted_balance[0]
                                if extracted_balance[1]:
                                    account_data["currency"] = extracted_balance[1]
                        except EnableBankingError as exc:
                            # Opaque account couldn't be enriched — log why so it's clear
                            # which account is unidentifiable and whether consent lapsed.
                            logger.warning(
                                "Could not fetch details for account %s: status=%s code=%s",
                                uid, getattr(exc, "status_code", "?"), getattr(exc, "error_code", "?"),
                            )
                        # WRITTEN BACK ONTO THE SESSION ENTRY (#1176). The callback stored this
                        # entry without an IBAN, so every run resolved it again through /details
                        # and nothing outside the run ever learned it: the panel showed the uid
                        # and "never synced", counted the stored account as missing, and
                        # `force_sync_account` could not find it. The entry's `raw` IS the dict
                        # the session store re-reads, so the IBAN and name land on the row when
                        # the session is persisted again below.
                        if (
                            account_payload is not None
                            and account_iban
                            and not _is_uuid_fallback(account_iban)
                            and isinstance(account_data.get("raw"), dict)
                        ):
                            entry_raw = account_data["raw"]
                            account_id_block = entry_raw.get("account_id")
                            if not isinstance(account_id_block, dict):
                                account_id_block = {}
                            account_id_block["iban"] = account_iban
                            entry_raw["account_id"] = account_id_block
                            if account_name and not _is_uuid_fallback(account_name) and account_name != uid:
                                entry_raw["name"] = account_name
                            session_entries_resolved = True

                    has_usable_iban = bool(account_iban and not _is_uuid_fallback(account_iban))
                    has_usable_name = bool(
                        account_name
                        and not _is_uuid_fallback(account_name)
                        and account_name != uid
                    )
                    if not has_usable_iban and not has_usable_name:
                        skipped_opaque_uids.add(uid)
                        logger.info(
                            "Skipping opaque account without usable metadata: uid=%s session=%s",
                            uid,
                            session_data.get("session_id"),
                        )
                        continue

                    raw: dict = _session_entry_to_raw(
                        account_data,
                        session_data,
                        account_payload,
                        iban=account_iban,
                        name=account_name,
                    )

                    # Fetch balances; not a closed account's (#1078, F21): no sync reads it.
                    if any_closed:
                        listed_row, earlier_row = await _entry_rows(
                            session, raw, uid, _normalize_iban(raw.get("iban")) or uid
                        )
                        settled_row = earlier_row or listed_row
                        if settled_row is not None and settled_row.closed_on is not None:
                            raw_accounts.append(raw)
                            continue
                    try:
                        balances = await client.get_balances(uid)
                        best_balance = _extract_best_balance(balances)
                        if best_balance is not None:
                            raw["balance"] = best_balance[0]
                            if best_balance[1]:
                                raw["currency"] = best_balance[1]
                            provider_balance_uids.add(uid)
                            normalized_provider_iban = _normalize_iban(raw.get("iban"))
                            if normalized_provider_iban and not _is_uuid_fallback(normalized_provider_iban):
                                provider_balance_ibans.add(normalized_provider_iban)
                        elif "balance" in account_data:
                            raw["balance"] = float(account_data["balance"])
                        else:
                            # AN ANSWER WITHOUT A READABLE AMOUNT STATES NO FIGURE EITHER (#1776):
                            # the row keeps the last one with its date, as after a refusal, and the
                            # status says so instead of nothing.
                            unread_at = datetime.now(tz=UTC).strftime("%Y-%m-%dT%H:%MZ")
                            balance_failed_uids[uid] = (
                                f"balance_unavailable: no readable amount in the answer at {unread_at}"
                            )
                    except EnableBankingError as e:
                        # Status and code only, as the /details warning above (#1399): the
                        # message can quote the bank's response body.
                        refusal = f"status={e.status_code} code={e.error_code}"
                        logger.warning("Could not fetch balances for %s: %s", uid, refusal)
                        if "balance" in account_data:
                            raw["balance"] = float(account_data["balance"])
                        else:
                            # Nothing stated a figure this run (/details would have, just above),
                            # so the row keeps the last one. The minute is part of the note:
                            # `_account_errors` carries no time of its own.
                            refused_at = datetime.now(tz=UTC).strftime("%Y-%m-%dT%H:%MZ")
                            balance_failed_uids[uid] = f"balance_unavailable: {refusal} at {refused_at}"

                    raw_accounts.append(raw)

                if session_entries_resolved:
                    await upsert_session_db(session, session_data)
                    await session.commit()

            # The uid each row was listed under this run, by the id the row keeps (#1103, #1179).
            live_uids: dict[str, str] = {}
            accounts = await _upsert_accounts(
                session, raw_accounts, live_uids=live_uids, prefer_uids=provider_balance_uids
            )
            # GRENS 2 OF 3 (#419): a commit, not a flush, which would hold the lock into account #1's
            # pagination; and the per-account `rollback()` below must not discard the new accounts
            # the transactions of the others point at (`PRAGMA foreign_keys = ON`).
            await session.commit()
            live_ids = {a.id for a in accounts}
            # Nor its bookings (#1078, F21): a closed account is listed, and from here on not read.
            accounts = [a for a in accounts if a.closed_on is None]
            _accounts_total = len(accounts)
            # The lapsed and ended sessions' accounts are noted once the live ones are known: a re-link
            # moved one to a live session, which synced it (#1177, #1972). Their dates count towards
            # the header's expiry (#1043), an ended one's the stored day it was first seen (#1973).
            await _record_lapsed_accounts(session, lapsed_sessions + ended_sessions, live_ids)
            lapse_dates = [_parse_expiry_date(_session_valid_until(s)) for s in lapsed_sessions]
            ended_on = await first_seen_ended(
                session,
                [str(s.get("session_id")) for s in ended_sessions],
                today_local(),
                known={str(s.get("session_id")) for s in all_sessions},
            )
            lapse_dates += list(ended_on.values())
            for lapsed_on in lapse_dates:
                if lapsed_on and (_expiry_date is None or lapsed_on < _expiry_date):
                    _expiry_date = lapsed_on

            # Provider balances are authoritative; use transaction-based running
            # balances only as a fallback for accounts without a usable
            # balance response.
            accounts_with_provider_balance: set[str] = set()
            for account in accounts:
                if (
                    account.id in provider_balance_uids
                    or live_uids.get(account.id) in provider_balance_uids
                ):
                    accounts_with_provider_balance.add(account.id)
                    continue

                normalized_account_iban = _normalize_iban(account.iban)
                if (
                    normalized_account_iban
                    and not _is_uuid_fallback(normalized_account_iban)
                    and normalized_account_iban in provider_balance_ibans
                ):
                    accounts_with_provider_balance.add(account.id)

            # THE REFUSED BALANCE, BY THE ROW'S OWN ID (#1399). `_account_errors` is keyed by the
            # id the row keeps; the refusal happened under the uid it was listed under this run,
            # and a re-link keeps the first uid (#1103). A row another session's /balances did
            # answer for got its figure, so it is not refused whatever its other uid heard.
            balance_unavailable: dict[str, str] = {}
            for account in accounts:
                note = balance_failed_uids.get(live_uids.get(account.id, account.id))
                if note is not None and account.id not in accounts_with_provider_balance:
                    balance_unavailable[account.id] = note

            if skipped_opaque_uids:
                logger.info(
                    "Keeping %d opaque account(s) active until metadata is available.",
                    len(skipped_opaque_uids),
                )

            # 2. Transactions (configurable historical backfill + incremental overlap)
            settings = get_settings()
            # THE READER'S DAY, NOT THE UTC ONE: between midnight and 02:00 in Amsterdam the
            # UTC date is still yesterday, and the run asked the bank for nothing of today.
            date_to = today_local()
            history_days = _effective_history_days(
                mode=settings.TRANSACTION_HISTORY_MODE,
                custom_days=settings.TRANSACTION_HISTORY_DAYS,
                date_to=date_to,
            )

            total_txns = 0
            failed_account_ids: set[str] = set()
            # Every row this run inserts or changes carries an `updated_at` at or after this
            # instant (naive UTC to the second, the column's own clock and precision); the
            # categorisation phase reads them back by it (#1188).
            run_started = datetime.now(tz=UTC).replace(tzinfo=None, microsecond=0)
            # Pre-capture plain Python values from all account ORM objects.
            # expire_all() inside the page loop marks ORM objects as stale;
            # accessing attributes on them outside an async context raises
            # MissingGreenlet.  Storing them as plain tuples here avoids that.
            # THE LIVE UID (#1103, #1179). `Account.id` is the uid of the session that first
            # created the row; a re-link issues a new uid for the same account, and
            # `_upsert_accounts` keeps the row, its id, and — in `live_uids` — the uid it was
            # listed under this run, whether it was matched by IBAN or by identification hash.
            # The balances above went out under that uid; the pages below must too: once the old
            # session is gone the bank answers the old uid with 401 CLOSED_SESSION (measured
            # 15 September 2026), so the balance refreshed while the transactions stopped.
            account_info = [
                (acc.id, acc.name, acc.iban, live_uids.get(acc.id, acc.id)) for acc in accounts
            ]
            for idx, (account_id, account_name, account_iban, fetch_uid) in enumerate(
                account_info, start=1
            ):
                try:
                    latest_booking_date = await latest_booked(session, account_id, until=date_to)

                    date_from, date_to_resolved = _resolve_transaction_window(
                        date_to=date_to,
                        latest_booking_date=latest_booking_date,
                        history_days=history_days,
                        overlap_days=settings.TRANSACTION_SYNC_OVERLAP_DAYS,
                    )
                    # A ROW THE BANK HAS NOT BOOKED STAYS ASKED ABOUT (#1606). Newer bookings move
                    # the window past a hotel's hold while it is still held, and a hold the bank
                    # dropped after that went unseen for good. The window reaches back to the oldest
                    # such row still standing, within the reach and the history window.
                    unbooked_from = await oldest_unbooked(
                        session,
                        account_id,
                        since=date_to - timedelta(days=min(history_days, UNBOOKED_REACH_DAYS)),
                    )
                    if unbooked_from is not None and unbooked_from < date_from:
                        date_from = unbooked_from

                    _set_progress(
                        phase="transactions",
                        message=f"Fetching transactions {idx}/{len(accounts)}",
                        account_id=account_id,
                        account_name=account_name,
                        date_from=date_from,
                        date_to=date_to_resolved,
                        accounts_total=len(accounts),
                        transactions_synced=total_txns,
                        account_index=idx,
                    )

                    # FETCH FIRST, THEN WRITE (#419): a flush takes the SQLite write lock, so the
                    # write phase below holds no network await, and the account is still committed
                    # as ONE unit, which keeps the checkpoint contract stated further down true.
                    inserted = 0
                    txn_balance: tuple[float, str | None] | None = None
                    buffered_pages: list[list[dict]] = []
                    buffered_txns = 0
                    truncation_reason: str | None = None
                    # The first day the listing covers: `date_from`, unless the bank refused that
                    # window and the client asked again from a later day (#1711).
                    listed_from = date_from

                    def _mark_truncated(reason: str, shortened_from: date | None) -> None:
                        nonlocal truncation_reason, listed_from
                        truncation_reason = truncation_reason or reason
                        if shortened_from is not None:
                            listed_from = shortened_from

                    async with contextlib.aclosing(
                        client.iter_transaction_pages(
                            fetch_uid, date_from, date_to_resolved,
                            on_truncation=_mark_truncated,
                        )
                    ) as pages:
                        async for raw_page in pages:
                            if not raw_page:
                                continue
                            # Only check the last page for a running balance
                            # (Enable Banking puts the current balance on the most
                            # recent page which is returned first in descending order).
                            if txn_balance is None:
                                txn_balance = _extract_balance_from_transactions(raw_page)
                            buffered_pages.append(raw_page)
                            buffered_txns += len(raw_page)
                            if buffered_txns >= _MAX_BUFFERED_TRANSACTIONS:
                                truncation_reason = "the sync buffer cap"
                                break

                    logger.info(
                        "Buffered %d transaction(s) in %d page(s) for account %s (~%d KiB).",
                        buffered_txns,
                        len(buffered_pages),
                        account_id,
                        (buffered_txns * _RAW_TRANSACTION_BYTES) // 1024,
                    )

                    arrivals = SyncArrivals()
                    unreadable: set[str] = set()
                    without_id = 0
                    for raw_page in buffered_pages:
                        without_id += _without_id(raw_page)
                        inserted += await _upsert_transactions(
                            session,
                            account_id,
                            raw_page,
                            source_account_iban=account_iban,
                            source_account_name=account_name,
                            arrivals=arrivals,
                            unreadable=unreadable,
                        )
                        # Per page, exactly as before: it bounds the preload's IN-list and stops
                        # SQLAlchemy's identity map accumulating every loaded Transaction across
                        # all pages.
                        await session.flush()
                        session.expire_all()
                    buffered_pages.clear()

                    # ONE BOOKING, ONE ROW, WHATEVER BROUGHT IT (#1455). The pages keyed every row
                    # on the bank's own id; what an id cannot see is the same booking under a second
                    # key: a pending row the bank has since booked under a new id, or a line a
                    # statement import already wrote. Both are settled here, local work only, in
                    # the account's own transaction: the booking replaces the pending row, and a row
                    # that is probably the statement's is marked as its duplicate (reversibly,
                    # ADR-0013). A row the bank has not booked and no longer lists goes too, behind
                    # its booking or on its own, but on its own only when the pages were read in
                    # full (#1606), every row on them readably and with an id (#1776, #1972): a row
                    # that could not be read may be the booking that replaced one. The count reaches
                    # the log after the checkpoint commit below.
                    reconciled = await reconcile_sync_arrivals(
                        session,
                        account_id,
                        arrivals,
                        asked_from=listed_from,
                        listed_in_full=truncation_reason is None and not unreadable and not without_id,
                    )
                    if reconciled.settled or reconciled.retired or reconciled.marked:
                        logger.info(
                            "Account %s: %d pending row(s) replaced by their booking, %d the bank "
                            "no longer lists hidden, %d marked as a duplicate of an imported row.",
                            account_id,
                            len(reconciled.settled),
                            len(reconciled.retired),
                            len(reconciled.marked),
                        )

                    if (
                        txn_balance is not None
                        and account_id not in accounts_with_provider_balance
                    ):
                        # Use a direct UPDATE to avoid touching the potentially
                        # expired `account` ORM object after expire_all().
                        # `balance_source` too, and it is load-bearing: without it an account
                        # the transaction feed just rescued carries a real figure still flagged
                        # `absent`, and is withheld forever (#412).
                        # A Core UPDATE, so no ORM default reaches it — the anchor is a key
                        # here or it is not written at all (#626).
                        update_vals: dict[str, object] = {
                            "balance": txn_balance[0],
                            "balance_source": "transactions",
                            "balance_as_of": today_local(),
                        }
                        if txn_balance[1]:
                            update_vals["currency"] = txn_balance[1]
                        await session.execute(
                            update(Account)
                            .where(Account.id == account_id)
                            .values(**update_vals)
                        )
                        # A Core UPDATE passes no mapper event: the minor-unit twins, and those of
                        # the rows that follow a new currency, are restamped here (#1852).
                        for statement in restamp_sql("accounts", followers="currency" in update_vals):
                            await session.execute(text(statement), {"id": account_id})
                    elif account_id in balance_unavailable:
                        # THE REFUSED BALANCE, NOTED (#1399). No running balance rescued it, so the
                        # row keeps the figure and the `balance_as_of` the last measurement wrote,
                        # and the status says why. Here and not before the pages: a figure the
                        # feed rescued is today's, and a note over it would call it stale. A later
                        # note on this account (a truncated history, a failure) replaces it: one
                        # entry per account.
                        _record_account_error(account_id, balance_unavailable[account_id])

                    total_txns += inserted
                    _transactions_synced = total_txns

                    listing_note = await _listing_note(
                        session, account_id, date_from, listed_from, truncation_reason, len(unreadable), without_id
                    )
                    if listing_note is not None:
                        _record_account_error(account_id, listing_note)

                    # THE STAMP (#1093). `last_synced` means "this account's transaction phase
                    # finished", so it is written here and nowhere earlier — a Core UPDATE (the
                    # ORM object is expired, see `account_info` above), in the same transaction
                    # as the pages, so the `rollback()` in every failure branch below discards it
                    # with them and a failed account keeps the stamp it had.
                    await session.execute(
                        update(Account)
                        .where(Account.id == account_id)
                        .values(last_synced=datetime.now(tz=UTC))
                    )

                    # Per-account checkpoint commit (item 3.5):
                    # on a later failure this account's data is retained.
                    await session.commit()
                    _marked_duplicate += len(reconciled.marked)
                except EnableBankingError as exc:
                    await session.rollback()
                    failed_account_ids.add(account_id)
                    if exc.is_session_gone:
                        # EXPIRED, REVOKED OR CLOSED IS NO INTERRUPTION (#1972): the next run is
                        # refused the same way until the bank is linked again.
                        _record_account_error(
                            account_id,
                            f"session_expired: the bank answered status={exc.status_code} "
                            f"code={exc.error_code} for this account; link the bank again",
                        )
                        logger.warning(
                            "Session gone (status=%s code=%s) while syncing account %s (%s); "
                            "link the bank again.",
                            exc.status_code,
                            exc.error_code,
                            account_id,
                            account_name,
                        )
                    elif exc.is_session_interrupted:
                        # A stale continuation key mid-pagination: the oldest pages are missing. The
                        # page loop is rolled back as a unit, so the checkpoint (max booking date) is
                        # NOT advanced and the next sync re-fetches the full window, visibly retried.
                        _record_account_error(
                            account_id,
                            f"incomplete_sync: session interrupted mid-pagination "
                            f"({exc.error_code}); will be re-fetched on next sync",
                        )
                        logger.warning(
                            "Session interrupted (%s) while syncing account %s (%s); "
                            "treating as incomplete, next sync re-fetches the window.",
                            exc.error_code,
                            account_id,
                            account_name,
                        )
                    else:
                        _record_account_error(account_id, f"provider_error: {exc}")
                        logger.warning(
                            "Provider error while syncing account %s (%s): status=%s code=%s: %s",
                            account_id,
                            account_name,
                            getattr(exc, "status_code", "?"),
                            getattr(exc, "error_code", "?"),
                            exc,
                        )
                    continue
                except SQLAlchemyError as exc:
                    await session.rollback()
                    failed_account_ids.add(account_id)
                    _record_account_error(account_id, "database_error")
                    logger.exception(
                        "Database error while syncing account %s (%s).",
                        account_id,
                        account_name,
                        exc_info=exc,
                    )
                    continue
                except Exception as exc:  # noqa: BLE001
                    await session.rollback()
                    failed_account_ids.add(account_id)
                    _record_account_error(account_id, f"unexpected_error: {exc}")
                    logger.exception(
                        "Unexpected error while syncing account %s (%s).",
                        account_id,
                        account_name,
                    )
                    continue

            # 3. Net-worth snapshot
            _set_progress(
                phase="snapshot",
                message="Saving net worth snapshot",
                accounts_total=len(accounts),
                transactions_synced=total_txns,
            )
            await record_net_worth_snapshot(session)
            await session.commit()  # release write-lock before next phase

            # 4. Kruispost-matching
            _set_progress(
                phase="matching",
                message="Matching internal transfers",
                accounts_total=len(accounts),
                transactions_synced=total_txns,
            )
            await match_internal_transfers(session)
            await session.commit()  # release write-lock before categorization

            _set_progress(
                phase="categorization",
                message="Categorizing transactions",
                accounts_total=len(accounts),
                transactions_synced=total_txns,
            )
            from app.services.categorization import recategorize_all as _recategorize_all
            from app.services.categorization import rows_to_refile as _rows_to_refile
            from app.services.category_memory import (
                bootstrap_from_consistent_history as _bootstrap_memory,
            )
            from app.services.recurring_expenses import (
                _refresh_flags,
                sync_subscription_profiles,
            )
            from app.services.recurring_expenses import (
                invalidate_recurring_cache as _invalidate_recurring,
            )

            touched_ids = await _rows_to_refile(session, set(
                (
                    await session.execute(
                        select(Transaction.id).where(
                            or_(
                                Transaction.updated_at >= run_started,
                                Transaction.category_id.is_(None),
                            )
                        )
                    )
                )
                .scalars()
                .all()
            ))
            if touched_ids is None or touched_ids:
                try:
                    await _bootstrap_memory(session)
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Category memory bootstrap skipped: %s", exc)
                await _recategorize_all(
                    session, refresh_subscriptions=False, transaction_ids=touched_ids
                )
                flag_stats = await _refresh_flags(
                    session,
                    reference=today_local(),
                )
                profiles_synced = await sync_subscription_profiles(
                    session, reference=today_local()
                )
                await session.commit()
                _invalidate_recurring()
                if profiles_synced > 0:
                    logger.info(
                        "Subscription profiles auto-synced after sync: %d created/backfilled.",
                        profiles_synced,
                    )
                if flag_stats["subscription_transactions_updated"] > 0:
                    logger.info(
                        "Subscription flags refreshed after sync: %d transaction(s) updated.",
                        flag_stats["subscription_transactions_updated"],
                    )
            else:
                logger.info("Nothing new this run: categorisation, flags and profiles skipped.")

            # `retrain_if_new_feedback` is the weekly job's gate: rows filed by hand with feedback
            # since the model was written, each counted once, twenty or more (#1780). A retrain
            # that did happen is followed by one full pass, because a new model may place rows the
            # old one could not.
            if settings.ML_AUTO_RETRAIN:
                try:
                    n = await retrain_if_new_feedback(session)
                    if n:
                        await _recategorize_all(session, refresh_subscriptions=False)
                        await session.commit()
                except (ValueError, RuntimeError, SQLAlchemyError) as exc:
                    logger.warning("ML retraining skipped (%s): %s", exc.__class__.__name__, exc)
                except Exception as exc:  # noqa: BLE001
                    logger.warning("ML retraining failed unexpectedly: %s", exc)

        _accounts_synced = len(accounts) - len(failed_account_ids)
        if _accounts_synced > 0:
            _last_sync_at = datetime.now(tz=UTC)
        _set_progress(
            phase="completed",
            message=(
                "Sync complete"
                if not failed_account_ids
                else f"Sync complete with {len(failed_account_ids)} error(s)"
            ),
            accounts_total=len(accounts),
            transactions_synced=total_txns,
        )
        logger.info(
            "sync_all_accounts completed: %d accounts ok, %d failed, %d new transaction(s).",
            _accounts_synced,
            len(failed_account_ids),
            total_txns,
        )

        # ONCE PER EVENT, STORED (#1043, #1973): "Sync failed" again only for an account that had not
        # failed, the early warning once per end date, the disconnect once per lapse (the earliest
        # lapsed date). Each went out every six hours, the disconnect after every restart.
        try:
            from app.services.notification_channels import (
                TRIGGER_BANK_DISCONNECT,
                TRIGGER_SYNC_ERROR,
                TRIGGER_TOKEN_EXPIRY,
                dispatch_apprise_notification,
            )
            from app.services.push_notifications import notify_sync_error, notify_token_expiry
            from app.services.sync_history import failed_notice, is_news, remember_notice

            failed = set(failed_account_ids)
            if await is_news(session, failed_notice("Enable Banking"), failed):
                detail = f"{len(failed_account_ids)} account(s) could not be synchronized"
                await notify_sync_error(session, detail)
                await dispatch_apprise_notification(
                    session, trigger=TRIGGER_SYNC_ERROR, title="Sync failed", body=detail, url="/settings"
                )
            await remember_notice(session, failed_notice("Enable Banking"), failed)
            days_left = _days_until_expiry(_expiry_date)
            if days_left is not None and _expiry_date is not None:
                ending = {_expiry_date.isoformat()} if 0 < days_left <= 3 else set()
                if await is_news(session, TRIGGER_TOKEN_EXPIRY, ending):
                    await notify_token_expiry(session, "Enable Banking", days_left)
                    await dispatch_apprise_notification(
                        session,
                        trigger=TRIGGER_TOKEN_EXPIRY,
                        title="Bank connection expiring soon",
                        body=f"Enable Banking — {days_left} day(s) remaining",
                        url="/settings",
                    )
                await remember_notice(session, TRIGGER_TOKEN_EXPIRY, ending)
                # The "already expired" case of the warning, under its own trigger, to the channels.
                lapsed = {_expiry_date.isoformat()} if days_left <= 0 else set()
                if await is_news(session, TRIGGER_BANK_DISCONNECT, lapsed):
                    await dispatch_apprise_notification(
                        session,
                        trigger=TRIGGER_BANK_DISCONNECT,
                        title="Bank connection disconnected",
                        body="Enable Banking — reconnect required to keep syncing.",
                        url="/settings",
                    )
                await remember_notice(session, TRIGGER_BANK_DISCONNECT, lapsed)
        except Exception:
            logger.warning("A notice after the sync could not be sent (non-fatal).", exc_info=True)

    except SQLAlchemyError:
        _phase = "failed"
        _progress_message = "Sync failed"
        _last_error = "Database error during sync. See backend logs."
        await session.rollback()
        logger.exception("sync_all_accounts failed due to database error — rolled back.")
        raise
    except EnableBankingError as exc:
        _phase = "failed"
        _progress_message = "Sync failed"
        _last_error = f"Enable Banking error during sync: {exc}"
        await session.rollback()
        logger.exception("sync_all_accounts failed due to provider error — rolled back.")
        raise
    except Exception:
        _phase = "failed"
        _progress_message = "Sync failed"
        _last_error = "Unexpected error during sync. See backend logs."
        await session.rollback()
        logger.exception("sync_all_accounts failed due to unexpected error — rolled back.")
        raise
    finally:
        # Item 3.1 — release the sync slot symmetrically with reserve_sync_run
        # under the same lock, so reserving and releasing cannot overlap.
        async with _sync_state_lock:
            _is_syncing = False
            if _phase == "completed":
                _current_account_id = None
                _current_account_name = None
                _current_date_from = None
                _current_date_to = None

    return get_sync_status()




async def force_sync_account(
    session: AsyncSession,
    *,
    session_id: str,
    account_uid: str,
    from_date: date | None = None,
    clear: bool = False,
) -> dict:
    """Reload one account, holding the sync slot while it runs (#1022).

    It holds the slot the scheduled run holds, as both write the same rows and balance columns,
    releases it in a `finally`, and answers `SyncBusyError` when the slot is taken (the endpoint's
    409). A closed account is refused before the slot is taken, which clears the last run's errors
    (#2172).
    """
    global _is_syncing, _phase, _progress_message
    _row, stored = await _stored_account(session, session_id, account_uid)
    if stored is not None and stored.closed_on is not None:
        raise AccountClosedError("This account is closed: reopen it to sync it again.")
    if not await reserve_sync_run(phase="force", message=f"Reloading account {account_uid}"):
        raise SyncBusyError("A sync is already in progress.")
    try:
        result = await _force_sync_account_reserved(
            session, session_id=session_id, account_uid=account_uid, from_date=from_date, clear=clear
        )
    except Exception:
        _phase = "failed"
        _progress_message = "Reload failed"
        raise
    else:
        _phase = "completed"
        _progress_message = "Reload complete"
        return result
    finally:
        async with _sync_state_lock:
            _is_syncing = False


async def _stored_account(
    session: AsyncSession, session_id: str, account_uid: str
) -> tuple[EnableBankingSessionAccount | None, Account | None]:
    """The session's row for `account_uid`, and the local Account behind it: by id, else IBAN."""
    account_row = (
        await session.execute(
            select(EnableBankingSessionAccount).where(
                EnableBankingSessionAccount.session_id == session_id,
                EnableBankingSessionAccount.uid == account_uid,
            )
        )
    ).scalar_one_or_none()
    if account_row is None:
        return None, None
    local_account: Account | None = None
    if account_row.account_id:
        local_account = await session.get(Account, account_row.account_id)
    if local_account is None and account_row.iban:
        iban_norm = _normalize_iban(account_row.iban)
        if iban_norm:
            result = await session.execute(select(Account).where(Account.iban == iban_norm))
            local_account = result.scalar_one_or_none()
    return account_row, local_account


async def _force_sync_account_reserved(
    session: AsyncSession,
    *,
    session_id: str,
    account_uid: str,
    from_date: date | None = None,
    clear: bool = False,
) -> dict:
    """
    Reload transactions for one specific account from Enable Banking. Runs under the slot
    `force_sync_account` holds; never call it directly.

    Parameters
    ----------
    session_id:
        The Enable Banking session ID.
    account_uid:
        The EB account UID (from ``enable_banking_session_accounts.uid``).
    from_date:
        Start date for fetching transactions. Default:
        today - TRANSACTION_HISTORY_DAYS.
    clear:
        If True, the rows the bank sent for this account are deleted before the listing is
        written, after a copy of the database (#1706): from the day the listing really starts,
        which is ``from_date`` unless the bank shortened the window or the pages stopped at a cap
        (#1776). Imported and hand-typed rows, anything older, the survivor of a duplicate pair,
        a row the bank sent back without a readable amount or date and ``is_manual_override=True`` rows
        stay, and nothing goes when the bank sends a row without an id (#2101).
    """
    from app.models.enable_banking_session import EnableBankingSession
    from app.models.transaction_attachment import TransactionAttachment
    from app.services.categorization import recategorize_all
    from app.services.recurring_expenses import (
        _refresh_flags,
        sync_subscription_profiles,
    )
    from app.services.transfer_matcher import match_internal_transfers

    settings = get_settings()

    # 1. Verify that the session exists and is authorized
    eb_session = await session.get(EnableBankingSession, session_id)
    if eb_session is None:
        raise ValueError(f"Session {session_id!r} not found.")
    if eb_session.closed:
        raise ValueError(f"Session {session_id!r} is closed.")
    # A CLEARING RELOAD WITHOUT ROOM FOR ITS COPY IS REFUSED BEFORE IT ASKS THE BANK (#2324): the
    # copy below would refuse anyway, after a fetch the provider counts.
    if clear and (live := database_file()) is not None:
        await asyncio.to_thread(require_room, live)

    # 2. The account's row in the session, and the local Account behind it
    account_row, local_account = await _stored_account(session, session_id, account_uid)
    if account_row is None:
        raise ValueError(
            f"Account {account_uid!r} not found in session {session_id!r}."
        )
    if local_account is None:
        raise ValueError(
            f"No local account found for EB uid {account_uid!r}. "
            "Run a regular sync first to load accounts."
        )

    account_id = local_account.id
    account_name = local_account.name
    account_iban = local_account.iban

    # 4. Determine the date range. The local day, not the UTC one (#1022's bycatch): every other
    # date in the app is `today_local()`, and a reload after 22:00 Amsterdam time used to stop a
    # day short. Before the delete, which reads the first day (#1566).
    if from_date is None:
        date_to = today_local()
        history_days = _effective_history_days(
            mode=settings.TRANSACTION_HISTORY_MODE,
            custom_days=settings.TRANSACTION_HISTORY_DAYS,
            date_to=date_to,
        )
        from_date = date_to - timedelta(days=history_days)
    else:
        date_to = today_local()

    # 5. Fetch data via the Enable Banking API. Before the delete (#1776): a reset deletes what the
    # bank sends again, and only the listing says from which day that is.
    truncation_reason: str | None = None
    # The first day the listing covers, as in the sync (#1711): `from_date`, unless the bank
    # refused that window and the client asked again from a later day (#1776).
    listed_from = from_date
    # The pages stopped at a cap: the oldest day they reached may go on past the last page read.
    cut_at_a_cap = False

    def _mark_truncated(reason: str, shortened_from: date | None) -> None:
        nonlocal truncation_reason, listed_from, cut_at_a_cap
        truncation_reason = truncation_reason or reason
        if shortened_from is not None:
            listed_from = shortened_from
        else:
            cut_at_a_cap = True

    async with EnableBankingClient() as client:
        try:
            balances = await client.get_balances(account_uid)
            best_balance = _extract_best_balance(balances)
            if best_balance is not None:
                local_account.balance = best_balance[0]
                local_account.balance_source = "provider"
                local_account.balance_as_of = today_local()
                if best_balance[1]:
                    local_account.currency = best_balance[1]
                # Never log the balance amount itself (the user's financial data);
                # the account id is enough to confirm the update happened.
                logger.info("force_sync: balance updated for %s.", account_id)
            else:
                # As in the sync (#1776): an answer without a readable amount keeps the figure and
                # its date, and the status says so.
                unread_at = datetime.now(tz=UTC).strftime("%Y-%m-%dT%H:%MZ")
                _record_account_error(
                    account_id, f"balance_unavailable: no readable amount in the answer at {unread_at}"
                )
        except EnableBankingError as exc:
            # Status and code only (#1399): the message can quote the bank's response body.
            refusal = f"status={exc.status_code} code={exc.error_code}"
            logger.warning("force_sync: could not fetch balance for %s: %s", account_uid, refusal)
            # No running balance rescues a figure on this path, so the refusal always stands: the
            # row keeps the balance and `balance_as_of` it had, and the status says why and when.
            refused_at = datetime.now(tz=UTC).strftime("%Y-%m-%dT%H:%MZ")
            _record_account_error(account_id, f"balance_unavailable: {refusal} at {refused_at}")

        try:
            raw_txns = await client.get_transactions(
                account_uid, from_date, date_to, on_truncation=_mark_truncated
            )
        except EnableBankingError as exc:
            raise EnableBankingError(
                f"Failed to fetch transactions for {account_uid!r}: {exc}",
                status_code=exc.status_code,
            ) from exc

    # 6. Delete what the bank sends again if clear=True (preserves manual-override rows)
    deleted_count = 0
    # FROM THE DAY THE LISTING REALLY STARTS (#1776), or a bank that refused the window loses the
    # days between; after a cap, the day after the oldest day the pages reached. Learning this
    # needs the listing the reload makes anyway, hence fetch first.
    delete_from: date | None = listed_from if clear else None
    if delete_from is not None and cut_at_a_cap:
        reached = [day for day in map(_listed_day, raw_txns) if day is not None]
        delete_from = max(delete_from, min(reached) + timedelta(days=1)) if reached else None
    # A row sent without an id is not written, and no stored row can be told to be it (#2101).
    without_id = _without_id(raw_txns)
    if without_id:
        delete_from = None
    if delete_from is not None:
        # ONLY WHAT THE BANK SENDS AGAIN (#1706): a row the bank sent carries its payload as a JSON
        # object; an imported or hand-typed row, which the reset must keep with its notes, tags,
        # splits and receipts, carries none. Only those, from `delete_from` on: the days the listing
        # above covers. Never the survivor of a duplicate pair (deleting it would unhide the row it
        # hid), nor a row the bank sent back without a readable amount or date, not written again.
        sent_unreadably: set[str] = set()
        for raw in raw_txns:
            raw_id = raw.get("id") or raw.get("entry_reference") or raw.get("transaction_id")
            if raw_id and (_amount_of(raw) is None or _listed_day(raw) is None):
                sent_unreadably |= {str(raw_id), f"{account_id}:{raw_id}"}
        hidden_by = aliased(Transaction)
        resent = (
            Transaction.account_id == account_id,
            Transaction.is_manual_override.is_(False),
            func.json_type(Transaction.raw_payload) == "object",
            Transaction.booking_date >= delete_from,
            Transaction.id.not_in(sent_unreadably),
            ~select(hidden_by.id).where(hidden_by.duplicate_of_id == Transaction.id).exists(),
        )
        # A COPY OF THE DATABASE FIRST, AND NO COPY MEANS NO DELETE (#1706), as the categorisation
        # reset does it.
        backup = await asyncio.to_thread(copy_database_aside, "pre-account-reset")
        if backup is None:
            raise RuntimeError("The database could not be backed up, so nothing was deleted.")
        logger.info("force_sync: backup written to %s before the reset of %s.", backup, account_id)
        # WHAT A DELETED ROW MOVED ON A HAND-KEPT ACCOUNT GOES BACK FIRST (#1566), for the days the
        # reload asks the bank about again, or a pot counts one payment twice. Each visible row of
        # those days gives its move back with the step hiding takes (a hidden row gave it back when
        # it was hidden), and the matcher below moves the pot again for what the bank lists once
        # more. A row dated before `delete_from` keeps its move: the reload does not bring it back,
        # and the payment did reach the pot. A row whose move back would take a hand-kept loan
        # above zero is not deleted: it keeps its move, and the reload finds it standing (#1952).
        moved_rows = (
            await session.execute(
                select(Transaction).where(
                    *resent,
                    Transaction.moved_manual_account_id.is_not(None),
                    Transaction.duplicate_of_id.is_(None),
                )
            )
        ).scalars().all()
        kept: list[str] = []
        for row in moved_rows:
            if await sync_would_lift_a_loan(session, row, sign=-1):
                kept.append(row.id)
            else:
                await reverse_manual_balance(session, row, sign=-1)
        gone = (*resent, Transaction.id.not_in(kept))
        # A RECEIPT GOES WITH ITS ROW (#1706). The bulk delete below leaves the attachment rows to
        # the foreign key's cascade, which skips the model's `after_delete` hook that removes the
        # file, and the weekly sweep works from the rows, so the file stayed on disk with nothing
        # pointing at it. Deleted through the session first, each one takes its file with it.
        attachments = (
            await session.execute(
                select(TransactionAttachment)
                .join(Transaction, TransactionAttachment.transaction_id == Transaction.id)
                .where(*gone)
            )
        ).scalars().all()
        for attachment in attachments:
            await session.delete(attachment)
        await session.flush()
        del_result = await session.execute(delete(Transaction).where(*gone))
        deleted_count = del_result.rowcount
        await session.flush()
        logger.info(
            "force_sync: %d transactions deleted for account %s (clear=True).",
            deleted_count,
            account_id,
        )

    arrivals = SyncArrivals()
    unreadable: set[str] = set()
    inserted = await _upsert_transactions(
        session,
        account_id,
        raw_txns,
        source_account_iban=account_iban,
        source_account_name=account_name,
        arrivals=arrivals,
        unreadable=unreadable,
    )
    # The scheduled sync's door, here too (#1455): a pending row the bank has booked under a new
    # id, and a row that is probably a statement's, are settled before the commit. A row the bank
    # has not booked and no longer lists goes too (#1606). The rows this reload wrote are flushed
    # first, as the session does not autoflush. A window the bank shortened, a page cap and an
    # unreadable row or one without an id count as in the sync (#1776, #1972): the listing counts
    # from the day it began and is not taken as read in full, and the note says what is missing.
    await session.flush()
    reconciled = await reconcile_sync_arrivals(
        session,
        account_id,
        arrivals,
        asked_from=listed_from,
        listed_in_full=truncation_reason is None and not unreadable and not without_id,
    )
    listing_note = await _listing_note(
        session, account_id, from_date, listed_from, truncation_reason, len(unreadable), without_id,
        reset_kept=clear and bool(without_id),
    )
    if listing_note is not None:
        _record_account_error(account_id, listing_note)
    await session.commit()
    await note_listing_gaps(session)
    if reconciled.settled or reconciled.retired or reconciled.marked:
        logger.info(
            "force_sync: account %s: %d pending row(s) replaced, %d no longer listed hidden, %d "
            "marked as a duplicate.",
            account_id,
            len(reconciled.settled),
            len(reconciled.retired),
            len(reconciled.marked),
        )

    # 7. Match + recategorize
    matched = await match_internal_transfers(session)
    recategorized = await recategorize_all(session, refresh_subscriptions=False)
    flag_stats = await _refresh_flags(
        session,
        reference=today_local(),
    )
    await sync_subscription_profiles(session, reference=today_local())
    await record_net_worth_snapshot(session)
    await session.commit()

    logger.info(
        "force_sync done: account=%s from=%s deleted=%d inserted=%d matched=%d recategorized=%d subscriptions_updated=%d",
        account_id,
        from_date,
        deleted_count,
        inserted,
        matched,
        recategorized,
        flag_stats["subscription_transactions_updated"],
    )
    return {
        "account_id": account_id,
        "from_date": from_date.isoformat(),
        "cleared": clear and delete_from is not None,
        "deleted": deleted_count,
        "inserted": inserted,
        "matched": matched,
        "recategorized": recategorized,
        "subscription_flags_updated": flag_stats["subscription_transactions_updated"],
    }
