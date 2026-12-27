"""SimpleFIN Bridge as a bank connection (#1795): the stored access, and the sync that uses it.

ONE CONNECTION PER INSTALLATION. A SimpleFIN access covers every bank the reader added at the
bridge, so a second one would read the same accounts twice. What is stored lives in the
installation-settings table (`app_settings`), under two keys:

- ``simplefin.access_url`` — the access URL, a bank secret, encrypted with the app's secret helper
  (`security.encrypt_secret`) under an HKDF info of its own (#1998; one stored before, under the
  TOTP secret's, is stored again under its own when it is next read) and re-encrypted by a
  SECRET_KEY rotation (`key_rotation`). It never reaches a log, a response, the JSON export or the
  demo;
- ``simplefin.state`` — plain JSON, nothing secret: when it was connected, the minute the scheduled
  sync runs at, how far the history was read, the requests of the last day, the bridge's last
  errors, and which local account is which SimpleFIN account.

A third key outlives a disconnect, because the accounts it is about do: ``simplefin.links``, the
SimpleFIN accounts that took over a manual account the reader had kept by hand (#1838), each with
the local id it writes to from then on.

NO NEW COLUMN. An account is keyed by a UUID derived from the SimpleFIN account id, and that UUID
also stands where an IBAN goes: the shape a provider's uid has had since Enable Banking, which every
screen already prints as "no account number" rather than as a number. A transaction's id is the
SimpleFIN id with an ``sfin_`` prefix; its payload carries the row as SimpleFIN sent it.

THE SAME PATHS AS ENABLE BANKING. Accounts land through `sync_service._upsert_accounts`, rows
through `_upsert_transactions` (a pending row is ``PDNG``, a booked one ``BOOK``), the same-booking
check (`same_booking.reconcile_sync_arrivals`) settles a pending row into its booking and marks a
row a statement already brought as its duplicate, and the transfer matcher, the net-worth snapshot
and the categorisation run after. The sync holds the one sync slot (`reserve_sync_run`), so a
SimpleFIN sync and an Enable Banking sync never run at once, and the status the screens poll is the
one status.

A STATEMENT IMPORTED BEFORE THE CONNECTION (#1838). An OFX or CSV file imported into a manual account
before SimpleFIN came stays an account of its own beside the one SimpleFIN creates, and there is no
IBAN to join the two on, as the Enable Banking sync joins a manual account to the bank's by an equal
IBAN. The reader joins them instead (`link_manual_account`): the SimpleFIN account takes over the
manual account's id, as that sync keeps the existing row, and the same booking from both sources
goes through the one same-booking check.

WITHIN SIMPLEFIN'S LIMITS: at most 24 requests a day, 90 days per request, windows overlapping by
about five days. Balance plans well under that: a scheduled run every six hours at a minute chosen
once, one request for the recent window, and on the first runs the history read backwards in
90-day windows until five in a row come back empty (`EMPTY_WINDOWS_TO_STOP`) or the history
setting ends it, a few windows per run. A window the bank answers with an error is not empty: the
history stays where it was and the next run asks for it again. Every request of the last
day is counted, and a sync that would pass `DAILY_REQUEST_BUDGET` does not start.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import secrets
import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import security
from app.core.config import get_settings
from app.core.timezone import local_date_of, local_tz, today_local
from app.models.account import Account
from app.models.account_balance_adjustment import AccountBalanceAdjustment
from app.models.account_balance_snapshot import AccountBalanceSnapshot
from app.models.app_setting import AppSetting
from app.models.import_run import ImportRun
from app.models.transaction import Transaction
from app.schemas.dashboard import SyncStatus
from app.services import simplefin, sync_service
from app.services.same_booking import (
    ORIGIN_SYNC,
    UNBOOKED_REACH_DAYS,
    Booking,
    SyncArrivals,
    _hand_over,
    is_pending,
    oldest_unbooked,
    probable_duplicates,
    reconcile_sync_arrivals,
    span_of,
)
from app.services.simplefin import (
    ACCESS_REVOKED,
    AccountSet,
    ErrorEntry,
    SimpleFinAccount,
    SimpleFinError,
)
from app.services.sync_extractors import _effective_history_days
from app.services.transfer_matcher import (
    hand_over_move,
    match_internal_transfers,
    reverse_manual_balance,
    reverse_pot_move,
    would_lift_a_loan_into_credit,
)

logger = logging.getLogger(__name__)

ACCESS_KEY = "simplefin.access_url"
STATE_KEY = "simplefin.state"
LINKS_KEY = "simplefin.links"

#: SimpleFIN answers at most this many days per request.
WINDOW_DAYS = 90
#: How far a run reaches back before the last one ended: SimpleFIN's advice, about five days.
OVERLAP_DAYS = 5
#: SimpleFIN expects 24 requests a day or fewer; Balance stops well before.
DAILY_REQUEST_BUDGET = 20
#: History windows one run may read on top of the recent one, so the first sync of a long history
#: spreads over a few runs instead of spending the day's requests at once.
BACKFILL_WINDOWS_PER_RUN = 8
#: Older windows in a row that may come back empty before the history counts as read (#2754). Five
#: are 450 days, more than a year, so a bank that books on an account at least once a year (interest,
#: a yearly fee) always books inside them, and a quiet quarter no longer ends the reading. SimpleFIN
#: documents no history limit of its own (it "varies for each institution"); the history setting's
#: floor is the one limit Balance knows. The price is four requests more than one empty window cost,
#: once, in one run or across two.
EMPTY_WINDOWS_TO_STOP = 5
#: The scheduled run's cadence.
SYNC_EVERY_HOURS = 6
#: Rows written per flush, as the Enable Banking sync does per page.
_PAGE = 500
#: Held from the check that no access is stored to the write of the new one (`connect`).
_connect_lock = asyncio.Lock()

# More error codes a route answers with, and the status's for an account not synced (#2001).
NOT_CONNECTED = "simplefin.not_connected"
ALREADY_CONNECTED = "simplefin.already_connected"
BUDGET_SPENT = "simplefin.budget_spent"
UNREADABLE_ACCESS = "simplefin.unreadable_access"
BUSY = "simplefin.busy"
NOT_A_CURRENCY = "simplefin.not_a_currency"
# Why a link to a manual account was refused (#1838).
UNKNOWN_ACCOUNT = "simplefin.unknown_account"
ALREADY_LINKED = "simplefin.already_linked"
NOT_MANUAL = "simplefin.not_manual"
OTHER_CURRENCY = "simplefin.other_currency"

# The namespace an account's local id is derived in, from the SimpleFIN account id.
_ACCOUNT_NAMESPACE = uuid.UUID("5f0c9a2e-8d1b-4c3a-9e7f-2b6d4a1c8e53")
_ISO_CURRENCY = re.compile(r"[A-Z]{3}")

# The kind an account's name states in American English, for the kinds the shared name heuristic
# (`sync_service._seed_account_kind_with_source`, savings and credit cards) does not know. Only a
# kind nobody set is filled, and its source is "name": a guess, shown as one.
_NAME_KINDS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("debt", re.compile(r"\b(?:loan|mortgage|heloc|line of credit)\b", re.IGNORECASE)),
    (
        "broker",
        re.compile(
            r"\b(?:brokerage|investment|invest|401\(?k\)?|403\(?b\)?|ira|roth|hsa|529)\b",
            re.IGNORECASE,
        ),
    ),
    ("checking", re.compile(r"\b(?:checking|chk)\b", re.IGNORECASE)),
)
# What a bridge may state as the account's type in `extra`, as the ISO 20022 code the shared seeding
# reads (`cash_account_type`): its source is then "bank".
_STATED_TYPES = {
    "checking": "CACC",
    "savings": "SVGS",
    "credit": "CARD",
    "creditcard": "CARD",
    "credit card": "CARD",
    "loan": "LOAN",
    "mortgage": "LOAN",
}


class NotConnectedError(SimpleFinError):
    """No SimpleFIN access is stored."""

    def __init__(self) -> None:
        super().__init__(NOT_CONNECTED, "SimpleFIN Bridge is not connected.")


def local_account_id(simplefin_account_id: str) -> str:
    """The id (and the IBAN stand-in) of the local account for one SimpleFIN account."""
    return str(uuid.uuid5(_ACCOUNT_NAMESPACE, f"simplefin:{simplefin_account_id}"))


def _moment(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


async def load_state(db: AsyncSession) -> dict[str, Any]:
    """The stored state, or an empty dict when there is none or it does not read."""
    row = await db.get(AppSetting, STATE_KEY)
    if row is None:
        return {}
    try:
        state = json.loads(row.value)
    except ValueError:
        return {}
    return state if isinstance(state, dict) else {}


async def _save_state(db: AsyncSession, state: dict[str, Any], *, key: str = STATE_KEY) -> None:
    """Write the state (or, with `key`, the links) into the caller's transaction; the caller
    commits."""
    value = json.dumps(state, separators=(",", ":"), sort_keys=True)
    row = await db.get(AppSetting, key)
    if row is None:
        db.add(AppSetting(key=key, value=value))
    else:
        row.value = value


async def load_links(db: AsyncSession) -> dict[str, dict[str, Any]]:
    """{SimpleFIN account id: {"account_id", "name", "linked_at"}} for the SimpleFIN accounts that
    took over a manual account (#1838); empty when none did or it does not read."""
    row = await db.get(AppSetting, LINKS_KEY)
    if row is None:
        return {}
    try:
        links = json.loads(row.value)
    except ValueError:
        return {}
    if not isinstance(links, dict):
        return {}
    return {
        str(sfin_id): link
        for sfin_id, link in links.items()
        if isinstance(link, dict) and isinstance(link.get("account_id"), str)
    }


def _local_id(links: dict[str, dict[str, Any]], simplefin_account_id: str) -> str:
    """The local account a SimpleFIN account writes to: the manual account it took over, or the
    one derived from its own id."""
    link = links.get(simplefin_account_id)
    return str(link["account_id"]) if link else local_account_id(simplefin_account_id)


async def is_connected(db: AsyncSession) -> bool:
    return await db.get(AppSetting, ACCESS_KEY) is not None


async def is_active(db: AsyncSession) -> bool:
    """Connected, and SimpleFIN has not refused the access: the scheduled job's prerequisite."""
    return await is_connected(db) and not (await load_state(db)).get("revoked")


async def account_ids(db: AsyncSession) -> set[str]:
    """The local ids of the accounts this connection syncs; empty when it is not connected."""
    if not await is_connected(db):
        return set()
    accounts = (await load_state(db)).get("accounts")
    return set(accounts) if isinstance(accounts, dict) else set()


async def _access_url(db: AsyncSession) -> str:
    row = await db.get(AppSetting, ACCESS_KEY)
    if row is None:
        raise NotConnectedError()
    with contextlib.suppress(ValueError):
        return security.decrypt_secret(row.value, security.SIMPLEFIN_ACCESS_HKDF_INFO)
    try:
        access_url = security.decrypt_secret(row.value)
    except ValueError:
        # The secret key changed without the rotation tool: the stored access cannot be read.
        raise SimpleFinError(
            UNREADABLE_ACCESS,
            "The stored SimpleFIN access could not be decrypted (the secret key changed). "
            "Disconnect, create a new setup token and connect again.",
        ) from None
    row.value = security.encrypt_secret(access_url, security.SIMPLEFIN_ACCESS_HKDF_INFO)
    await db.commit()
    logger.info("SimpleFIN access moved to its own key.")
    return access_url


def _requests_of_the_day(state: dict[str, Any], now: datetime) -> list[datetime]:
    since = now - timedelta(days=1)
    stamps = [_moment(value) for value in state.get("requests") or []]
    return sorted(stamp for stamp in stamps if stamp is not None and stamp > since)


def requests_left(state: dict[str, Any], now: datetime) -> int:
    """How many requests the day's budget still allows."""
    return max(0, DAILY_REQUEST_BUDGET - len(_requests_of_the_day(state, now)))


def next_request_at(state: dict[str, Any], now: datetime) -> datetime | None:
    """When the budget allows a request again, or None when it allows one now."""
    stamps = _requests_of_the_day(state, now)
    if len(stamps) < DAILY_REQUEST_BUDGET:
        return None
    return stamps[len(stamps) - DAILY_REQUEST_BUDGET] + timedelta(days=1)


def _count_request(state: dict[str, Any], now: datetime) -> None:
    kept = [stamp.isoformat() for stamp in _requests_of_the_day(state, now)]
    state["requests"] = [*kept, now.isoformat()]


def budget_spent_error(state: dict[str, Any], now: datetime) -> SimpleFinError:
    again = next_request_at(state, now) or now
    return SimpleFinError(
        BUDGET_SPENT,
        f"SimpleFIN allows about 24 requests a day, and Balance has used its {DAILY_REQUEST_BUDGET} "
        f"of the last 24 hours. The next sync can run after {again:%H:%M} UTC.",
    )


def schedule_slot(state: dict[str, Any]) -> tuple[int, int]:
    """(first hour, minute) of the scheduled run: chosen once, at connect, and kept."""
    hour, minute = state.get("hour"), state.get("minute")
    if isinstance(hour, int) and isinstance(minute, int) and 0 <= hour < SYNC_EVERY_HOURS and 0 <= minute < 60:
        return hour, minute
    return 0, 0


async def connect(db: AsyncSession, setup_token: str) -> dict[str, Any]:
    """Claim the setup token and store the access. One connection per installation: the check, the
    claim and the write hold `_connect_lock` (#1998), so a second connect at the same time finds the
    first one's access instead of spending its token on one nobody keeps."""
    async with _connect_lock:
        if await is_connected(db):
            raise SimpleFinError(
                ALREADY_CONNECTED,
                "SimpleFIN Bridge is already connected. One connection covers every bank you added "
                "there; disconnect first to connect with another token.",
            )
        now = datetime.now(tz=UTC)
        access_url = await simplefin.claim(setup_token)
        state: dict[str, Any] = {
            "connected_at": now.isoformat(),
            # SimpleFIN's advice: fetch at a random minute, chosen once.
            "hour": secrets.randbelow(SYNC_EVERY_HOURS),
            "minute": secrets.randbelow(60),
        }
        _count_request(state, now)
        sealed = security.encrypt_secret(access_url, security.SIMPLEFIN_ACCESS_HKDF_INFO)
        db.add(AppSetting(key=ACCESS_KEY, value=sealed))
        await _save_state(db, state)
        await db.commit()
    logger.info("SimpleFIN Bridge connected.")
    return state


async def disconnect(db: AsyncSession) -> bool:
    """Forget the access; the accounts and their transactions stay, and so do the links to the
    manual accounts they took over (`LINKS_KEY`), so a reconnect writes to those accounts again.
    Revoking the access at the bridge is the reader's to do there. Returns whether a connection
    was stored."""
    found = False
    for key in (ACCESS_KEY, STATE_KEY):
        row = await db.get(AppSetting, key)
        if row is not None:
            found = found or key == ACCESS_KEY
            await db.delete(row)
    await db.commit()
    if found:
        logger.info("SimpleFIN Bridge disconnected; the access was forgotten.")
    return found



#: What else names an account by its id follows the SimpleFIN account to the id it takes over.
_FOLLOWS: tuple[tuple[Any, str], ...] = (
    (Transaction, "moved_manual_account_id"),
    (AccountBalanceAdjustment, "account_id"),
    (ImportRun, "account_id"),
)


@dataclass(frozen=True)
class ManualAccount:
    """A hand-kept account as the list under a SimpleFIN account's row offers it: its visible
    rows counted, and the first and last day they stand on."""

    account_id: str
    name: str
    currency: str
    transactions: int
    first_booking: date | None
    last_booking: date | None


async def manual_accounts(db: AsyncSession) -> list[ManualAccount]:
    """Every active manual account, by name; the status offers those in a SimpleFIN account's
    currency."""
    rows = await db.execute(
        select(
            Account.id,
            Account.name,
            Account.currency,
            func.count(Transaction.id),
            func.min(Transaction.booking_date),
            func.max(Transaction.booking_date),
        )
        .outerjoin(
            Transaction,
            (Transaction.account_id == Account.id) & Transaction.duplicate_of_id.is_(None),
        )
        .where(Account.is_manual.is_(True), Account.is_active.is_(True))
        .group_by(Account.id)
    )
    found = [
        ManualAccount(str(account_id), name, (currency or "").upper(), int(count), first, last)
        for account_id, name, currency, count, first, last in rows.all()
    ]
    return sorted(found, key=lambda account: account.name.casefold())


async def history_from(db: AsyncSession, account_id: str) -> date | None:
    """The first day a visible row of the account stands on: where its history starts."""
    return (
        await db.execute(
            select(func.min(Transaction.booking_date)).where(
                Transaction.account_id == account_id, Transaction.duplicate_of_id.is_(None)
            )
        )
    ).scalar_one_or_none()


async def link_manual_account(db: AsyncSession, account_id: str, manual_account_id: str) -> None:
    """The SimpleFIN account `account_id` takes over the manual account `manual_account_id`.

    THE MANUAL ACCOUNT'S ID STAYS, as the Enable Banking sync keeps the existing row when the bank
    lists an account with its IBAN (`sync_service._upsert_accounts`). Every row, import record,
    balance history and reference that names the manual account names the one account afterwards
    without a write. What moves is the SimpleFIN account's own: its transactions, its balance
    history (its day wins a day both hold, because the bank's figure is the account's figure now)
    and whatever else names it (`_FOLLOWS`). Its row goes, and the link is stored where the sync
    reads it (`LINKS_KEY`), so every later sync, and a reconnect, writes to the manual account's id.

    THE SURVIVOR IS A SYNCED ACCOUNT from then on: not hand-kept, with the balance the bank stated
    and its day, as the sync left them on the SimpleFIN row. The reader's name, kind, goal and
    order stay. No balance correction is logged: the savings pace counts a correction as money
    arriving, and none arrived.

    THE SAME BOOKING FROM BOTH SOURCES goes through the sync's own door (`same_booking`, D1): the
    SimpleFIN account's bookings are compared with the imported and hand-typed rows over the days
    they cover, and a copy stands behind the statement's row, reversibly, handing it what the reader
    put on it (`_hand_over`, #2001): a pair they named, else the pass's is freed and runs again; a
    "no transfer" takes the pass's mark, pair and move off that row too (#1609); a pot move goes
    over or back (#1566). A copy stays in view where hiding it would lift a loan into credit
    (#1574) or set the reader's pair against a row already paired, marked or filed by hand.

    ONE TRANSACTION, IN THE ONE SYNC SLOT: nothing is written unless all of it is, and no sync
    writes to the SimpleFIN account's old id meanwhile. Raises `SimpleFinError` when it is refused.
    """
    if not await is_connected(db):
        raise NotConnectedError()
    async with sync_service._sync_state_lock:
        if sync_service._is_syncing:
            raise SimpleFinError(BUSY, "A sync is already in progress; link the account when it is done.")
        sync_service._is_syncing = True
    try:
        await _take_over(db, account_id, manual_account_id)
        await _pass_after_a_take_over(db)
    except BaseException:
        await db.rollback()
        raise
    finally:
        async with sync_service._sync_state_lock:
            sync_service._is_syncing = False


async def _take_over(db: AsyncSession, account_id: str, manual_account_id: str) -> None:
    from app.api.v1.endpoints.transactions import _unlink_transfer_pair

    state = await load_state(db)
    accounts = state.get("accounts")
    known: dict[str, Any] = accounts if isinstance(accounts, dict) else {}
    facts = known.get(account_id)
    if not isinstance(facts, dict) or not facts.get("id"):
        raise SimpleFinError(UNKNOWN_ACCOUNT, "This is not an account SimpleFIN syncs.")
    simplefin_id = str(facts["id"])
    links = await load_links(db)
    if simplefin_id in links:
        raise SimpleFinError(
            ALREADY_LINKED, "This SimpleFIN account already took over a manual account; a link is made once."
        )
    source = await db.get(Account, account_id)
    target = await db.get(Account, manual_account_id)
    if source is None or target is None:
        raise SimpleFinError(UNKNOWN_ACCOUNT, "There is no such account.")
    if not target.is_manual:
        raise SimpleFinError(NOT_MANUAL, "Only an account kept by hand can be linked to a SimpleFIN account.")
    if (target.currency or "").upper() != (source.currency or "").upper():
        raise SimpleFinError(
            OTHER_CURRENCY,
            f"The manual account is in {target.currency} and the SimpleFIN account in "
            f"{source.currency}; only an account in the same currency can be linked.",
        )
    old, new = source.id, target.id

    # What D1 compares, read before the move (a moved row's server-written twins are expired by it).
    moved = list((await db.execute(select(Transaction).where(Transaction.account_id == old))).scalars())
    span = span_of(row.booking_date for row in moved)
    bookings = [Booking.of(row) for row in moved if row.duplicate_of_id is None and not is_pending(row.raw_payload)]

    # The balance history: where both accounts hold a day, the bank's figure is the one kept.
    await db.execute(
        delete(AccountBalanceSnapshot).where(
            AccountBalanceSnapshot.account_id == new,
            AccountBalanceSnapshot.snapshot_date.in_(
                select(AccountBalanceSnapshot.snapshot_date).where(AccountBalanceSnapshot.account_id == old)
            ),
        )
    )
    for model, column in ((Transaction, "account_id"), (AccountBalanceSnapshot, "account_id"), *_FOLLOWS):
        await db.execute(update(model).where(getattr(model, column) == old).values({column: new}))

    target.is_manual = False
    target.is_active = True
    target.balance = source.balance
    target.balance_source = source.balance_source
    target.balance_as_of = source.balance_as_of
    target.last_synced = source.last_synced
    if target.manual_account_kind is None:
        target.manual_account_kind = source.manual_account_kind
        target.account_kind_source = source.account_kind_source
    name = target.name
    db.expunge(source)
    await db.execute(delete(Account).where(Account.id == old))

    # D1, the sync's door, over the bookings that came with the SimpleFIN account.
    marks = (
        await probable_duplicates(db, new, bookings, origin=ORIGIN_SYNC, covers=span)
        if bookings and span is not None
        else {}
    )
    by_id = {row.id: row for row in moved}
    marked = 0
    for row_id, survivor_id in marks.items():
        row = by_id[row_id]
        await db.refresh(row)
        survivor = await db.get(Transaction, survivor_id)
        if survivor is None or await would_lift_a_loan_into_credit(db, row, sign=-1):
            continue
        partner = (
            await db.get(Transaction, row.matched_transfer_id)
            if row.matched_transfer_id and row.is_manual_override
            else None
        )
        if partner is None:
            await _unlink_transfer_pair(db, row)
        elif survivor.matched_transfer_id or survivor.is_internal_transfer or survivor.is_manual_override:
            continue
        else:
            survivor.matched_transfer_id, partner.matched_transfer_id = partner.id, survivor.id
            row.matched_transfer_id = None
        row.duplicate_of_id = survivor_id
        if (row.is_manual_override and not row.is_internal_transfer) and (
            survivor.is_internal_transfer and not survivor.is_manual_override
        ):
            # The reader's "no transfer" outranks the pass's mark here as it did on the copy (#1609).
            await _unlink_transfer_pair(db, survivor)
            survivor.is_internal_transfer = False
            if survivor.moved_manual_account_id and await reverse_pot_move(db, survivor, sign=-1):
                survivor.moved_manual_account_id = None
        transfer = survivor.is_internal_transfer
        await _hand_over(db, row, survivor)
        if not row.is_manual_override:
            # The pass's mark, not the reader's: the pass draws it again for the row that stays.
            survivor.is_internal_transfer = transfer
        if survivor.is_internal_transfer and not transfer:
            # The reader's mark went over, and the pass moves no pot for it: one move (#1566).
            await hand_over_move(db, row, survivor)
        else:
            await reverse_manual_balance(db, row, sign=-1)
        marked += 1

    known.pop(old, None)
    known[new] = facts
    state["accounts"] = known
    await _save_state(db, state)
    links[simplefin_id] = {"account_id": new, "name": name, "linked_at": datetime.now(tz=UTC).isoformat()}
    await _save_state(db, links, key=LINKS_KEY)
    await db.commit()
    logger.info(
        "SimpleFIN account took over a manual account: %d row(s) moved, %d marked as a statement row's copy.",
        len(moved),
        marked,
    )


async def _pass_after_a_take_over(db: AsyncSession) -> None:
    """The transfer pass for a copy's freed partner, and today's net worth without the account
    counted twice. The link stands either way; the next sync runs both again."""
    try:
        await match_internal_transfers(db)
        await sync_service.record_net_worth_snapshot(db)
        await db.commit()
    except Exception:  # noqa: BLE001 — the link is committed; these two are the next sync's too
        await db.rollback()
        logger.exception("After a SimpleFIN link: the transfer pass or the net-worth snapshot failed.")




@dataclass
class _Listing:
    """One account over every window this run read."""

    account: SimpleFinAccount
    rows: dict[str, dict[str, Any]] = field(default_factory=dict)


def _stated_type(account: SimpleFinAccount) -> str | None:
    """The ISO 20022 code for a type the bridge states in `extra`, or None."""
    for key in ("type", "account_type", "accountType", "account-type"):
        value = account.extra.get(key)
        if isinstance(value, str) and value.strip().lower() in _STATED_TYPES:
            return _STATED_TYPES[value.strip().lower()]
    return None


def _kind_from_name(name: str) -> str | None:
    for kind, words in _NAME_KINDS:
        if words.search(name):
            return kind
    return None


def _day_of(moment: datetime) -> date:
    """The day a SimpleFIN stamp books on. A stamp exactly at 00:00 UTC is a date the bridge sent as
    a moment, and is that date (#2273): on an American clock it is still the evening before, and a
    booking dated the 1st landed in the previous month. Any other moment is the local day it fell
    on. East of UTC the two readings are the same day."""
    utc = moment.astimezone(UTC)
    return utc.date() if utc.time() == time.min else local_date_of(moment)


def _raw_transaction(row: dict[str, Any], currency: str) -> dict[str, Any]:
    """A SimpleFIN transaction in the shape `_upsert_transactions` reads."""
    sfin_id = str(row.get("id") or "").strip()
    posted = simplefin.read_moment(row.get("posted"))
    transacted = simplefin.read_moment(row.get("transacted_at"))
    # A pending row may not be posted yet (`posted` 0): it stands on the day it was made.
    day = posted or transacted
    amount = simplefin.read_amount(row.get("amount"))
    payee = str(row.get("payee") or "").strip() or None
    description = str(row.get("description") or "").strip() or None
    memo = str(row.get("memo") or "").strip() or None
    return {
        "id": f"sfin_{sfin_id}" if sfin_id else None,
        "status": "PDNG" if row.get("pending") is True else "BOOK",
        "booking_date": _day_of(day).isoformat() if day else None,
        "value_date": _day_of(day).isoformat() if day else None,
        "transaction_date": _day_of(transacted).isoformat() if transacted else None,
        # The string as sent: `_amount_of` reads it, the one reading every provider's amount gets.
        "transaction_amount": {"amount": row.get("amount"), "currency": currency},
        "credit_debit_indicator": "" if amount is None else ("DBIT" if amount < 0 else "CRDT"),
        "counterparty_name": payee or description,
        "description": description or memo or payee,
        "simplefin": {
            key: row[key]
            for key in ("id", "posted", "transacted_at", "amount", "description", "payee", "memo", "pending")
            if key in row
        },
    }


def _note_for(entry: ErrorEntry, institution: str | None) -> str:
    """The account note (`sync_service._record_account_error`) for one `errlist` entry."""
    where = f"SimpleFIN ({institution})" if institution else "SimpleFIN"
    if entry.code == "act.missingdata":
        return f"transactions_missing: {where}: {entry.message}"
    if entry.code == "con.auth":
        return f"session_expired: {where}: {entry.message}; sign in to this bank again at SimpleFIN Bridge"
    return f"provider_error: {where}: {entry.message}"


async def sync_simplefin(session: AsyncSession, *, sync_reserved: bool = False) -> SyncStatus:
    """One SimpleFIN round under the shared sync slot; the status it leaves. Raises
    `SimpleFinError` when the round could not run (no access, a refusal, the day's budget)."""
    if not sync_reserved:
        if not await is_connected(session):
            raise NotConnectedError()
        if not await sync_service.reserve_sync_run(phase="session", message="Asking SimpleFIN Bridge"):
            logger.warning("SimpleFIN sync: a sync is already running, skipping.")
            return sync_service.get_sync_status()
    else:
        sync_service._phase = "session"
        sync_service._progress_message = "Asking SimpleFIN Bridge"
        sync_service._last_error = None
    try:
        await _sync_reserved(session)
    except SimpleFinError as exc:
        sync_service._phase = "failed"
        sync_service._progress_message = "Sync failed"
        sync_service._last_error = f"SimpleFIN: {exc}"
        await session.rollback()
        raise
    except SQLAlchemyError:
        sync_service._phase = "failed"
        sync_service._progress_message = "Sync failed"
        sync_service._last_error = "Database error during sync. See backend logs."
        await session.rollback()
        logger.exception("SimpleFIN sync failed due to a database error — rolled back.")
        raise
    except Exception:
        sync_service._phase = "failed"
        sync_service._progress_message = "Sync failed"
        sync_service._last_error = "Unexpected error during sync. See backend logs."
        await session.rollback()
        logger.exception("SimpleFIN sync failed due to an unexpected error — rolled back.")
        raise
    finally:
        async with sync_service._sync_state_lock:
            sync_service._is_syncing = False
    return sync_service.get_sync_status()


async def _fetch(
    session: AsyncSession, state: dict[str, Any], access_url: str, start: datetime, end: datetime
) -> AccountSet:
    """One counted request. A refusal of the access is stored at once, so syncing stops."""
    now = datetime.now(tz=UTC)
    _count_request(state, now)
    try:
        return await simplefin.fetch_accounts(access_url, start=start, end=end)
    except SimpleFinError as exc:
        if exc.code == ACCESS_REVOKED:
            state["revoked"] = {"at": now.isoformat(), "code": exc.code, "message": str(exc)}
        state["last_error"] = {"at": now.isoformat(), "code": exc.code, "message": str(exc)}
        await session.rollback()
        await _save_state(session, state)
        await session.commit()
        if exc.code == ACCESS_REVOKED:
            await _announce_revoked(session)
        raise


async def _announce_revoked(session: AsyncSession) -> None:
    """Once, when the refusal is first seen: the reader's channels hear that syncing stopped."""
    try:
        from app.services.notification_channels import (
            TRIGGER_BANK_DISCONNECT,
            dispatch_apprise_notification,
        )

        await dispatch_apprise_notification(
            session,
            trigger=TRIGGER_BANK_DISCONNECT,
            title="Bank connection disconnected",
            body="SimpleFIN Bridge refused access — connect again to keep syncing.",
            url="/settings/simplefin",
        )
    except Exception:
        logger.warning("Notification after a SimpleFIN refusal failed (non-fatal).", exc_info=True)


async def _sync_reserved(session: AsyncSession) -> None:
    access_url = await _access_url(session)
    state = await load_state(session)
    revoked = state.get("revoked")
    if isinstance(revoked, dict):
        raise SimpleFinError(ACCESS_REVOKED, str(revoked.get("message") or "SimpleFIN refused access."))
    now = datetime.now(tz=UTC)
    if requests_left(state, now) <= 0:
        raise budget_spent_error(state, now)

    settings = get_settings()
    today = today_local()
    history_days = _effective_history_days(
        mode=settings.TRANSACTION_HISTORY_MODE,
        custom_days=settings.TRANSACTION_HISTORY_DAYS,
        date_to=today,
    )
    floor = now - timedelta(days=history_days)
    # THE RECENT WINDOW: from the last run's end minus the overlap, and back to the oldest row the
    # bank has not booked yet (#1606), within one request's ninety days; ninety days on a first run.
    reach = now - timedelta(days=WINDOW_DAYS - 1)
    start = reach
    synced_until = _moment(state.get("synced_until"))
    if synced_until is not None:
        start = max(reach, synced_until - timedelta(days=OVERLAP_DAYS))
        for account_id in await account_ids(session):
            unbooked = await oldest_unbooked(
                session, account_id, since=today - timedelta(days=UNBOOKED_REACH_DAYS)
            )
            if unbooked is not None:
                start = min(start, datetime.combine(unbooked, time.min, tzinfo=local_tz()))
        start = max(start, reach)
    start = max(start, floor)
    # The end is exclusive; a day ahead holds a row a bank dates tomorrow.
    end = now + timedelta(days=1)

    sync_service._set_progress(phase="accounts", message="Loading account metadata")
    answers = [await _fetch(session, state, access_url, start, end)]
    # A history window refused below is the status's last error until the next round (#2001).
    state.pop("last_error", None)
    asked_from = start

    # THE HISTORY, backwards, until `EMPTY_WINDOWS_TO_STOP` windows in a row hold nothing (counted
    # across runs) or the history setting ends.
    history_from = _moment(state.get("history_from")) or start
    empty = state.get("history_empty")
    if not isinstance(empty, int):
        # A state from before #2754 may have ended the history at its first empty window: it reads
        # on once, that window counted as the first empty one, and from then on holds the count.
        empty = 1 if state.pop("history_done", None) else 0
    windows = 0
    while not state.get("history_done") and windows < BACKFILL_WINDOWS_PER_RUN:
        if history_from <= floor:
            state["history_done"] = True
            break
        if requests_left(state, datetime.now(tz=UTC)) <= 0:
            break
        window_start = max(history_from - timedelta(days=WINDOW_DAYS), floor)
        try:
            older = await _fetch(session, state, access_url, window_start, history_from)
        except SimpleFinError as exc:
            if exc.code == ACCESS_REVOKED:
                raise
            # The recent window stands; the history continues on the next run.
            logger.warning("SimpleFIN history window not read (%s); the next run continues.", exc.code)
            break
        windows += 1
        answers.append(older)
        if older.errors:
            # AN ERROR IS NO EMPTY WINDOW (#2270): a bank that answers with an error, often with no
            # account at all while it asks the reader to sign in again, has not said the window holds
            # nothing. It is not counted, the history does not move past it and its days are not
            # taken as asked about; what it did bring is written, and the next run asks again.
            logger.warning("SimpleFIN history window answered with an error; the next run asks again.")
            break
        history_from = window_start
        asked_from = min(asked_from, window_start)
        if any(account.transactions for account in older.accounts):
            empty = 0
        else:
            empty += 1
            if empty >= EMPTY_WINDOWS_TO_STOP:
                state["history_done"] = True
    state["history_from"] = history_from.isoformat()
    state["history_empty"] = empty

    await _write(session, state, answers, asked_from=local_date_of(asked_from), started=now)


async def _write(
    session: AsyncSession,
    state: dict[str, Any],
    answers: list[AccountSet],
    *,
    asked_from: date,
    started: datetime,
) -> None:
    """Everything local, after every request: no network await with the write lock held (#419)."""
    listings: dict[str, _Listing] = {}
    institutions: dict[str, dict[str, Any]] = {}
    errors: dict[tuple[str, str, str | None, str | None], ErrorEntry] = {}
    for answer in answers:
        for connection in answer.connections:
            institutions.setdefault(
                connection.conn_id, {"name": connection.name, "url": connection.org_url}
            )
        for entry in answer.errors:
            errors.setdefault((entry.code, entry.message, entry.conn_id, entry.account_id), entry)
        for account in answer.accounts:
            listing = listings.setdefault(account.id, _Listing(account=account))
            for row in account.transactions:
                row_id = str(row.get("id") or "")
                listing.rows.setdefault(row_id or f"_{len(listing.rows)}", row)

    # A SimpleFIN account that took over a manual account writes to that account's id (#1838).
    links = await load_links(session)
    known: dict[str, dict[str, Any]] = {}
    raw_accounts: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for sfin_id, listing in listings.items():
        account = listing.account
        currency = account.currency.upper()
        if not _ISO_CURRENCY.fullmatch(currency):
            # A bridge may state a currency by URL (points, a custom unit): not money Balance holds.
            message = (
                f"{account.name} is not synced: its balance is in a unit that is no currency code, "
                "such as points, which Balance does not hold."
            )
            skipped.append(
                {
                    "code": NOT_A_CURRENCY,
                    "message": simplefin.clean_message(message),
                    "conn_id": account.conn_id,
                    "account_id": sfin_id,
                }
            )
            continue
        local_id = _local_id(links, sfin_id)
        known[local_id] = {"id": sfin_id, "conn_id": account.conn_id, "name": account.name}
        raw: dict[str, Any] = {
            "id": local_id,
            "name": account.name,
            "iban": None,
            "currency": currency,
            "cash_account_type": _stated_type(account),
        }
        if account.balance is not None:
            raw["balance"] = account.balance
        raw_accounts.append(raw)
    if skipped:
        logger.info("SimpleFIN: %d account(s) in a currency that is not an ISO code skipped.", len(skipped))

    accounts = await sync_service._upsert_accounts(session, raw_accounts)
    # A closed account is read no more (#1078, F21): its balance, its day and its bookings stay.
    names = {account.id: account.name for account in accounts if account.closed_on is None}
    # The rows exist before the two corrections below reach them.
    await session.flush()
    today = today_local()
    for local_id, facts in known.items():
        account = listings[facts["id"]].account
        # THE BALANCE'S OWN DAY is its anchor: SimpleFIN says when the bank stated the figure.
        if account.balance is not None and account.balance_date is not None:
            await session.execute(
                update(Account)
                .where(Account.id == local_id, Account.closed_on.is_(None))
                .values(balance_as_of=min(local_date_of(account.balance_date), today))
            )
        if _stated_type(account) is None and (kind := _kind_from_name(account.name)) is not None:
            await session.execute(
                update(Account)
                .where(Account.id == local_id, Account.manual_account_kind.is_(None))
                .values(manual_account_kind=kind, account_kind_source="name")
            )
    # Committed before the rows (#419): a failed account rolls back its own rows, never another's.
    await session.commit()

    by_account: dict[str, list[ErrorEntry]] = {}
    # A CONNECTION THAT FAILED WITH ITS ACCOUNTS LEFT OUT of the answer (#2273): its error names no
    # account this round lists, so it held nothing, the next window started at this round's end and
    # the days of an outage longer than the overlap were never asked about again.
    unlisted: set[str] = set()
    for entry in errors.values():
        if entry.account_id is not None:
            by_account.setdefault(_local_id(links, entry.account_id), []).append(entry)
        elif entry.conn_id is not None:
            listed = False
            for local_id, facts in known.items():
                if facts["conn_id"] == entry.conn_id:
                    by_account.setdefault(local_id, []).append(entry)
                    listed = True
            if not listed:
                unlisted.add(entry.conn_id)
    # Its accounts stay the ones this sync names, with their institution and the error as their
    # note, until the bridge lists them again or stops naming the connection.
    earlier_accounts = state.get("accounts")
    carried: dict[str, Any] = {}
    if unlisted and isinstance(earlier_accounts, dict):
        carried = {
            local_id: facts
            for local_id, facts in earlier_accounts.items()
            if isinstance(facts, dict) and facts.get("conn_id") in unlisted and local_id not in known
        }
    earlier_institutions = state.get("institutions")
    if unlisted and isinstance(earlier_institutions, dict):
        for conn_id in unlisted:
            if conn_id not in institutions and isinstance(earlier_institutions.get(conn_id), dict):
                institutions[conn_id] = earlier_institutions[conn_id]

    total = 0
    marked = 0
    failed: set[str] = set()
    order = [local_id for local_id in known if local_id in names]
    for index, local_id in enumerate(order, start=1):
        facts = known[local_id]
        listing = listings[facts["id"]]
        sync_service._set_progress(
            phase="transactions",
            message=f"Fetching transactions {index}/{len(order)}",
            account_id=local_id,
            account_name=names[local_id],
            date_from=asked_from,
            date_to=today,
            accounts_total=len(order),
            transactions_synced=total,
            account_index=index,
        )
        rows = [_raw_transaction(row, listing.account.currency.upper()) for row in listing.rows.values()]
        try:
            arrivals = SyncArrivals()
            unreadable: set[str] = set()
            inserted = 0
            for first in range(0, len(rows), _PAGE):
                inserted += await sync_service._upsert_transactions(
                    session,
                    local_id,
                    rows[first : first + _PAGE],
                    source_account_name=names[local_id],
                    arrivals=arrivals,
                    unreadable=unreadable,
                )
                await session.flush()
                session.expire_all()
            # A listing the bridge says is incomplete hides nothing for want of a booking.
            reported = by_account.get(local_id, [])
            reconciled = await reconcile_sync_arrivals(
                session,
                local_id,
                arrivals,
                asked_from=asked_from,
                listed_in_full=not unreadable and not reported,
            )
            await session.execute(
                update(Account).where(Account.id == local_id).values(last_synced=datetime.now(tz=UTC))
            )
            await session.commit()
        except SQLAlchemyError:
            await session.rollback()
            failed.add(local_id)
            sync_service._record_account_error(local_id, "database_error")
            logger.exception("Database error while syncing SimpleFIN account %s.", local_id)
            continue
        except Exception as exc:  # noqa: BLE001 — one account's failure must not stop the others
            await session.rollback()
            failed.add(local_id)
            sync_service._record_account_error(local_id, f"unexpected_error: {type(exc).__name__}")
            logger.exception("Unexpected error while syncing SimpleFIN account %s.", local_id)
            continue
        total += inserted
        marked += len(reconciled.marked)
        # No figure it can read: the row keeps the last one with its day, noted as Enable Banking's (#1983).
        if listing.account.balance is None:
            sync_service._record_account_error(
                local_id, f"balance_unavailable: no readable amount in the answer at {started:%Y-%m-%dT%H:%MZ}"
            )
        if unreadable:
            sync_service._record_account_error(
                local_id,
                f"transactions_missing: SimpleFIN sent {len(unreadable)} transaction(s) without a "
                "readable amount or date; they were not written.",
            )
        for entry in reported:
            institution = institutions.get(facts["conn_id"] or "", {}).get("name")
            sync_service._record_account_error(local_id, _note_for(entry, institution))
    for local_id, facts in carried.items():
        for entry in errors.values():
            if entry.account_id is None and entry.conn_id == facts.get("conn_id"):
                institution = institutions.get(entry.conn_id or "", {}).get("name")
                sync_service._record_account_error(local_id, _note_for(entry, institution))

    sync_service._set_progress(
        phase="snapshot",
        message="Saving net worth snapshot",
        accounts_total=len(order),
        transactions_synced=total,
    )
    await sync_service.record_net_worth_snapshot(session)
    await session.commit()
    sync_service._set_progress(
        phase="matching",
        message="Matching internal transfers",
        accounts_total=len(order),
        transactions_synced=total,
    )
    await match_internal_transfers(session)
    await session.commit()
    sync_service._set_progress(
        phase="categorization",
        message="Categorising transactions",
        accounts_total=len(order),
        transactions_synced=total,
    )
    await _categorise(session, since=started)

    synced = len(order) - len(failed)
    sync_service._accounts_synced = synced
    sync_service._marked_duplicate = marked
    general = [entry for entry in errors.values() if entry.account_id is None and entry.conn_id is None]
    if synced > 0:
        sync_service._last_sync_at = datetime.now(tz=UTC)
        # THE NEXT WINDOW STARTS HERE only when every account was read in full: one request covers
        # them all, so a failed or incomplete account, an error about none (#2001), or a connection
        # that failed without its accounts (#2273) keeps the start.
        if not failed and not general and not unlisted and not any(by_account.values()):
            state["synced_until"] = started.isoformat()
    else:
        sync_service._last_error = (
            "SimpleFIN: " + general[0].message
            if general
            else "SimpleFIN Bridge lists no account yet: add your bank at SimpleFIN Bridge."
            if not order
            else "No SimpleFIN account could be synchronised."
        )
    sync_service._set_progress(
        phase="completed",
        message="Sync complete" if not failed else f"Sync complete with {len(failed)} error(s)",
        accounts_total=len(order),
        transactions_synced=total,
    )
    state["accounts"] = {**carried, **known}
    state["institutions"] = institutions
    state["errors"] = [
        {"code": e.code, "message": e.message, "conn_id": e.conn_id, "account_id": e.account_id}
        for e in errors.values()
    ] + skipped
    state["last_sync_at"] = datetime.now(tz=UTC).isoformat() if synced > 0 else state.get("last_sync_at")
    await _save_state(session, state)
    await session.commit()
    logger.info(
        "SimpleFIN sync completed: %d account(s) ok, %d failed, %d new transaction(s).",
        synced,
        len(failed),
        total,
    )
    # Once per failing account, stored, as in the Enable Banking round (#1973).
    try:
        from app.services.notification_channels import (
            TRIGGER_SYNC_ERROR,
            dispatch_apprise_notification,
        )
        from app.services.push_notifications import notify_sync_error
        from app.services.sync_history import failed_notice, is_news, remember_notice

        if await is_news(session, failed_notice("SimpleFIN Bridge"), failed):
            detail = f"{len(failed)} account(s) could not be synchronised"
            await notify_sync_error(session, detail)
            await dispatch_apprise_notification(
                session, trigger=TRIGGER_SYNC_ERROR, title="Sync failed", body=detail, url="/settings"
            )
        await remember_notice(session, failed_notice("SimpleFIN Bridge"), failed)
    except Exception:
        logger.warning("A notice after the SimpleFIN sync could not be sent (non-fatal).", exc_info=True)


async def _categorise(session: AsyncSession, *, since: datetime) -> None:
    """The categorisation phase the Enable Banking sync runs (#1188): the rows this run wrote or
    changed, and the rows nobody has placed."""
    from sqlalchemy import or_, select

    from app.models.transaction import Transaction
    from app.services.categorization import recategorize_all, rows_to_refile
    from app.services.category_memory import bootstrap_from_consistent_history
    from app.services.recurring_expenses import (
        _refresh_flags,
        invalidate_recurring_cache,
        sync_subscription_profiles,
    )

    touched = await rows_to_refile(session, set(
        (
            await session.execute(
                select(Transaction.id).where(
                    or_(
                        Transaction.updated_at >= since.replace(tzinfo=None, microsecond=0),
                        Transaction.category_id.is_(None),
                    )
                )
            )
        )
        .scalars()
        .all()
    ))
    if touched is not None and not touched:
        return
    try:
        await bootstrap_from_consistent_history(session)
    except Exception as exc:  # noqa: BLE001 — the memory is a head start, never a condition
        logger.warning("Category memory bootstrap skipped: %s", type(exc).__name__)
    await recategorize_all(session, refresh_subscriptions=False, transaction_ids=touched)
    await _refresh_flags(session, reference=today_local())
    await sync_subscription_profiles(session, reference=today_local())
    await session.commit()
    invalidate_recurring_cache()


async def run_and_record(*, reserved: bool, scheduled: bool) -> None:
    """A SimpleFIN round in a session of its own, written to the activity log as the Enable Banking
    rounds are (`sync_history.record_sync_outcome`): the button's task and the scheduled job both
    come here. With `reserved` the caller already holds the sync slot; the round releases it."""
    from app.api.v1.endpoints.transactions import _invalidate_duplicate_cache
    from app.core.database import AsyncSessionLocal
    from app.services.activity_log import record_and_commit
    from app.services.sync_history import announce_failed_round, record_sync_outcome

    async with AsyncSessionLocal() as session:
        try:
            outcome = await sync_simplefin(session, sync_reserved=reserved)
            _invalidate_duplicate_cache()
        except NotConnectedError:
            # No access stored (disconnected since the job was armed): nothing ran, nothing to log.
            if not scheduled:
                logger.info("SimpleFIN sync asked for while no access is stored.")
            return
        except SimpleFinError as exc:
            # The message is a sentence of our own (`simplefin.SimpleFinError`): no URL in it.
            logger.warning("SimpleFIN sync failed: %s", exc.code)
            await record_and_commit(
                session,
                kind="sync",
                event="sync.failed",
                detail={"scheduled": scheduled, "error": str(exc)[:200]},
                failed=True,
            )
            if exc.code != ACCESS_REVOKED:  # a refused access is announced as the disconnect it is
                await announce_failed_round(session, "SimpleFIN Bridge")
        except Exception:
            logger.exception("SimpleFIN sync failed.")
            await record_and_commit(
                session,
                kind="sync",
                event="sync.failed",
                detail={"scheduled": scheduled, "error": "Unexpected error during the SimpleFIN sync."},
                failed=True,
            )
            await announce_failed_round(session, "SimpleFIN Bridge")
        else:
            # A round that did not run, because another sync held the slot, writes no row (#1296).
            if not outcome.is_syncing:
                await record_sync_outcome(session, outcome, scheduled=scheduled)
