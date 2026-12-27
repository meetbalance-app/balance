"""
Transactions endpoints.

GET   /api/v1/transactions         — paginated, filterable list
PATCH /api/v1/transactions/{id}    — manual category/internal-transfer override
GET   /api/v1/transactions/export  — CSV export
POST  /api/v1/transactions/import  — CSV import (banks without Enable Banking coverage)
"""
from __future__ import annotations

import csv
import hashlib
import io
import logging
import re
import unicodedata
from collections.abc import Callable, Iterable, Mapping
from dataclasses import replace
from datetime import date
from decimal import Decimal
from typing import Any, Literal

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import JSON, Select, and_, column, distinct, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.exc import StaleDataError

from app.api.deps import _is_demo_subprocess
from app.api.deps import get_overlay_db as get_db
from app.api.upload_content import (
    STATEMENT_UPLOAD_RESPONSES,
    refuse_unless_statement,
    refuse_unless_text,
)
from app.api.v1.endpoints._dashboard_helpers import (
    _cashflow_excluded_category_ids,
    _eb_account_ids,
    _external_cashflow_filter,
    _own_ibans,
)
from app.core.constants import CAT_INTERNAL as _CAT_INTERNAL
from app.core.money import Money, decimal_from_text, from_minor, to_float_for_unconverted, to_minor
from app.core.region import DateOrder
from app.core.sql_functions import (
    byte_order,
    json_array_size,
    json_elements,
    json_text_elements,
    unicode_fold,
)
from app.core.timezone import now_utc
from app.models.account import Account
from app.models.auth import AuthUser
from app.models.categorization_governance import CategorizationPolicyVersion
from app.models.category import Category
from app.models.import_run import ImportRun
from app.models.subscription_profile import SubscriptionProfile
from app.models.transaction import Transaction
from app.models.transaction_attachment import TransactionAttachment
from app.schemas.account import (
    LOAN_IN_CREDIT_CODE,
    LOAN_WOULD_BE_IN_CREDIT,
    loan_in_credit,
    twin_code,
)
from app.schemas.categorization import DecisionExplainResponse
from app.schemas.currency import refuse_off_grid
from app.schemas.money import AmountNumber
from app.schemas.task import TaskRead
from app.schemas.transaction import (
    BankImportAccountResolution,
    BankImportCommitResult,
    BankImportDuplicateMatch,
    BankImportFieldConfidence,
    BankImportPreviewResult,
    BankImportPreviewRow,
    BankImportStatementTotals,
    BankImportTotalsMiss,
    CityCoordinatesRead,
    DuplicateSuspects,
    ImportPreviewResult,
    ImportUndoResult,
    ManualTransactionCreate,
    PaginatedTransactions,
    TransactionImportResult,
    TransactionRead,
    TransactionSplit,
    TransactionSplitRead,
    TransactionSubscriptionProfileRead,
    TransactionSubscriptionProfileUpsert,
    TransactionSummary,
    TransactionSummarySides,
    TransactionUpdate,
    TransferPartnerLink,
    read_split_parts,
)
from app.services import (
    account_balances,
    budget_envelopes,
    duplicate_import,
    exact_figures,
    fx,
    import_task,
    money_agg,
    transaction_search,
)
from app.services.activity_log import record_and_commit as record_activity_and_commit
from app.services.bank_importers import (
    CSV_DESCRIPTION_FIELDS,
    CSV_UNREADABLE_MESSAGE,
    BankStatementTransaction,
    StatementTotals,
    csv_date_reading,
    csv_names_an_amount,
    csv_own_account,
    debit_by_direction,
    debit_credit_amount,
    parse_generic_date,
    statement_currency,
    with_the_counterparty_columns,
    with_the_pairs_date,
)
from app.services.bank_statement_import import (
    TooManyStatementRows,
    build_bank_import_preflight,
    make_import_entry_reference,
)
from app.services.categorization_governance import (
    latest_decision_for_transaction,
    record_feedback,
    record_feedback_bulk,
)
from app.services.duplicate_pairs import (
    DUPLICATE_AMOUNT_TOLERANCE,
    count_rows_matching_earlier,
    within_duplicate_band_minor,
)
from app.services.duplicate_suspects import offered_pairs
from app.services.export_amounts import (
    TRANSACTIONS_CSV_HEADER,
    amount_text,
    is_own_csv_export,
    is_own_csv_export_as_written,
)
from app.services.import_runs import plan_undo, stamp_import_run
from app.services.recurring_expenses import keep_the_stop_stamp, recurring_key
from app.services.same_booking import (
    ORIGIN_IMPORT,
    Booking,
    mark_probable_duplicates,
    probable_duplicates,
    span_of,
)
from app.services.soft_hide import mark_hidden
from app.services.source_line import (
    SourceLineKeyer,
    csv_row_source,
    drop_already_imported,
)
from app.services.spreadsheet_text import as_text, from_text_cell
from app.services.statement_formats import (
    count_camt053_entries,
    count_mt940_entries,
    parse_camt053,
    parse_mt940,
    statement_rows_to_transactions,
)
from app.services.statement_formats import (
    disambiguate_import_ids as _disambiguate_import_ids,
)
from app.services.statement_formats import (
    import_txn_id as _import_txn_id,
)
from app.services.statement_formats import (
    is_camt053 as _is_camt053,
)
from app.services.statement_formats import (
    is_mt940 as _statement_is_mt940,
)
from app.services.statement_text import decode_statement
from app.services.sync_service import fill_listing_gaps
from app.services.task_queue import TaskAlreadyRunning
from app.services.transfer_matcher import reverse_manual_balance as _reverse_manual_balance
from app.services.transfer_matcher import reverse_pot_move as _reverse_pot_move
from app.services.transfer_matcher import steps_would_lift_a_loan, would_lift_a_loan_into_credit

router = APIRouter()

_CAT_UNCATEGORIZED = "cat_uncategorized"
_CAMEL_CASE_BOUNDARY_RE = re.compile(r"(?<=[a-z])(?=[A-Z])")
_TRAILING_LEGAL_SUFFIXES = {
    "AB",
    "AG",
    "BV",
    "GMBH",
    "INC",
    "LLC",
    "LTD",
    "NV",
    "OY",
    "PLC",
    "SA",
}
_GENERIC_CANONICAL_MERCHANT_NAMES = {
    "gemeente",
    "city",
}

# Item 7.5 — hard upper bound on CSV export to prevent OOM on unfiltered dumps.
_CSV_EXPORT_MAX_ROWS = 50_000

# Item 6.3 — cap on the number of IDs in comma-separated filters (account_ids/category_ids)
# to prevent extremely large IN() lists.
_MAX_FILTER_IDS = 100

# THE CATEGORY COLUMN'S ORDER (#1077, F45) names every category the client knows, so its bound is
# the size of a category list rather than the filter cap above.
_MAX_CATEGORY_ORDER = 2_000

# Where a row whose category cell reads "-" sorts: the client puts this mark among the category
# ids at the place that dash falls between the names (`transaction-sort.ts`).
_UNNAMED_CATEGORY = "-"

# A card-terminal line ("BEA, …" for a purchase, "GEA, …" for cash): with no counterparty name the
# list shows the shop out of it (`parsePinTxn` in `transaction-parsing.ts`).
_PIN_LINE = re.compile(r"^(?:BEA|GEA),")

# Item 6.2 — cap on an explicit reset selection.
_RESET_MAX_IDS = 5_000

# Item F1 — CSV import: hard caps against memory/DoS abuse.
_IMPORT_MAX_BYTES = 5 * 1024 * 1024  # 5 MB CSV is ample for a manual import.
_IMPORT_MAX_ROWS = 10_000
# Chunk size for an `id IN (...)` existing-row lookup. Well under any SQLite build's
# bound-variable limit (default 32766 since 3.32.0, historically 999) so a large,
# capped import never depends on that ceiling.
_IMPORT_ID_LOOKUP_CHUNK = 500

# Mapping from normalized column header → internal field. Covers our own
# export headers plus common NL/EN bank-CSV variants.
_IMPORT_HEADER_ALIASES: dict[str, set[str]] = {
    "booking_date": {
        "booking_date", "date", "datum", "boekingsdatum", "transactiedatum",
        "transaction_date", "value_date", "rentedatum",
    },
    "amount": {"amount", "bedrag", "bedrag (eur)", "bedrag eur", "amount (eur)"},
    # Debit/credit direction column (ING: "Af Bij", others: "Af/Bij", "Debit/Credit"). When
    # present, the amount column holds an unsigned magnitude and this column carries the sign.
    "direction": {
        "af bij", "af/bij", "bij/af", "bij af", "debit/credit", "debit credit",
        "debet/credit", "credit/debit", "bij_af", "creditdebet",
    },
    # Two amount columns instead of one (#1076, F96): what went out in one, what came in in the
    # other, headed in euros as the one column may be. Never the bare words "af" and "bij", which
    # are the values of ING's direction column.
    "debit_amount": {
        "debit", "debit amount", "paid out", "money out", "bedrag af",
        "bedrag af (eur)", "bedrag af eur", "debit (eur)",
    },
    "credit_amount": {
        "credit", "credit amount", "paid in", "money in", "bedrag bij",
        "bedrag bij (eur)", "bedrag bij eur", "credit (eur)",
    },
    "currency": {"currency", "valuta", "munt"},
    "counterparty_name": {
        "counterparty_name", "name", "naam", "tegenpartij", "counterparty",
        "naam tegenpartij", "tegenrekening naam",
        # ING's counterparty in "Naam / Omschrijving"; its remittance in "Mededelingen", below.
        "naam / omschrijving", "name / description",
    },
    "counterparty_iban": {
        "counterparty_iban", "iban", "tegenrekening", "tegenrekening iban",
        "iban tegenpartij", "tegenrekening iban/bban",
    },
    "description": {
        "description", "omschrijving", "mededelingen", "mededeling", "memo",
        "notitie", "transaction description", "notifications", "omschrijving-1",
    },
    # Rabobank goes on with the description in two more columns (#2023), joined to it by a space.
    "description_2": {"omschrijving-2"},
    "description_3": {"omschrijving-3"},
}


async def _resolve_effective_user_id(db: AsyncSession, request: Request | None) -> int | None:
    if request is None:
        return None

    state_user_id = getattr(request.state, "user_id", None)
    if isinstance(state_user_id, int):
        return state_user_id

    user_id = await db.scalar(select(AuthUser.id).order_by(AuthUser.id).limit(1))
    if user_id is not None:
        return int(user_id)

    return None


def _resolve_import_columns(header: list[str], rows: list[list[str]]) -> dict[str, int]:
    """Find, per internal field, the first column index that matches an alias."""
    normalized = [h.strip().lower().lstrip("\ufeff") for h in header]
    mapping: dict[str, int] = {}
    for field, aliases in _IMPORT_HEADER_ALIASES.items():
        for idx, col in enumerate(normalized):
            if col in aliases:
                mapping[field] = idx
                break
    # "Transaction Date" is the date only beside a debit and a credit column, as in the reviewed
    # import (#1076); a column of IBANs is never the name (#2023). Both as the reviewed import reads.
    return with_the_counterparty_columns(header, with_the_pairs_date(normalized, mapping), rows)


def _parse_import_amount(raw: str) -> Decimal:
    """The one-step route's amount: the rule every importer shares (#1348), exactly (#1849). The
    format of a CSV dropped here is not known, so an amount that reads two ways is refused with a
    sentence; so is a magnitude past what the float the row is keyed on holds."""
    from app.services.bank_importers import parse_statement_amount_exact

    exact = parse_statement_amount_exact(raw, dutch=False)
    try:
        to_float_for_unconverted(exact)
    except ValueError:
        raise ValueError(f"amount out of range: {raw!r}") from None
    return exact


async def _existing_transaction_ids(db: AsyncSession, ids: list[str]) -> set[str]:
    """`Transaction.id IN (...)` lookup, chunked so a large import never depends on
    the driver/SQLite bound-variable limit for a single query."""
    found: set[str] = set()
    for i in range(0, len(ids), _IMPORT_ID_LOOKUP_CHUNK):
        chunk = ids[i : i + _IMPORT_ID_LOOKUP_CHUNK]
        result = await db.execute(select(Transaction.id).where(Transaction.id.in_(chunk)))
        found.update(r[0] for r in result.all())
    return found


async def _existing_after_restoring_undone(
    db: AsyncSession,
    ids: list[str],
    *,
    account_id: str | None = None,
    source_line_hashes: list[str] | None = None,
) -> tuple[set[str], list[Transaction]]:
    """The ids already in the ledger — after putting back the ones an UNDONE import hid (#1348) —
    and the rows it put back.

    Undoing an import hides its rows (each its own survivor) rather than deleting them, and an
    import skips every id the ledger already holds. So a reader who undid an import and then
    imported the same file again got nothing back: every row was "already there", hidden. A row
    that an undone run hid, and that this import brings again, is restored instead — the same thing
    `unmerge` does, its balance move once the check has read it (`_restored_rows_move`). A row the
    reader hid by hand is not touched: only rows of an undone run, hidden as their own survivor.

    BY ITS KEY TOO (#1455). An id is built from the parse, so a line brought back after a parser
    change carries a new id over the same source-line key. Given the account and the file's keys,
    such a row is restored by its key, and the caller's key check then finds it standing: the
    unique index never sees a second row.

    AND THROUGH THE CHECK AGAIN (#1577). The rows put back go to the caller, which runs them
    through `same_booking` beside the rows it writes: a sync after the undo may have brought the
    same booking under the bank's id, and a row that comes back is then marked its duplicate
    instead of standing as a second copy. A row found by its id and again by its key is put back
    once: the session does not flush in between, so the key's query still found it hidden and
    moved its balance a second time.
    """
    restored: dict[str, Transaction] = {}
    for i in range(0, len(ids), _IMPORT_ID_LOOKUP_CHUNK):
        chunk = ids[i : i + _IMPORT_ID_LOOKUP_CHUNK]
        hidden_by_undo = (
            await db.execute(
                select(Transaction)
                .join(ImportRun, ImportRun.id == Transaction.import_run_id)
                .where(
                    Transaction.id.in_(chunk),
                    Transaction.duplicate_of_id == Transaction.id,
                    ImportRun.undone_at.is_not(None),
                )
            )
        ).scalars().all()
        for row in hidden_by_undo:
            row.duplicate_of_id = None
            restored[row.id] = row
    keys = (source_line_hashes or []) if account_id is not None else []
    for i in range(0, len(keys), _IMPORT_ID_LOOKUP_CHUNK):
        hidden_by_undo = (
            await db.execute(
                select(Transaction)
                .join(ImportRun, ImportRun.id == Transaction.import_run_id)
                .where(
                    Transaction.account_id == account_id,
                    Transaction.source_line_hash.in_(keys[i : i + _IMPORT_ID_LOOKUP_CHUNK]),
                    Transaction.duplicate_of_id == Transaction.id,
                    ImportRun.undone_at.is_not(None),
                )
            )
        ).scalars().all()
        for row in hidden_by_undo:
            if row.id in restored:
                continue
            row.duplicate_of_id = None
            restored[row.id] = row
    return await _existing_transaction_ids(db, ids), list(restored.values())


def _brought_back(
    existing_ids: set[str], restored: list[Transaction], already: int
) -> tuple[set[str], int, int]:
    """(the ids put back, the ids already standing, the rows already imported) of one import (#1971).

    A row an undone run hid that this import put back, by its id or by its key, is this import's:
    counted as imported and stamped with its run, so its Undo takes it away again. It is neither a
    duplicate (its id is in ``existing_ids`` only because it was just put back) nor already imported
    (a row put back by its key stands under the key the file's row then finds). The dialog's commit
    has done this since #1971; the one-step `/import` kept the old arithmetic (#2825, IMP-3)."""
    back = {row.id for row in restored}
    return back, len(existing_ids - back), max(0, already - len(back - existing_ids))


async def _rekey_reused_entry_references(db: AsyncSession, rows: list[Transaction]) -> dict[str, str]:
    """{old id: new id} for each row the ledger holds the id of under another booking (#2825, IMP-2).

    A CAMT entry's id is the account and the bank's `NtryRef` alone, and a bank may number its
    entries per statement ("1", "2", ...) or write a placeholder ("NOTPROVIDED"): next month's entry
    then arrives under last month's id and was skipped as a duplicate. A stored row under the id
    with another booking day or amount is another booking, so this one is keyed on its day and
    amount too; the same file imported again still finds its rows under the ids they carry, and a
    row renamed so is found again under the same new id.
    """
    by_id = {row.id: row for row in rows}
    ids = list(by_id)
    renamed: dict[str, str] = {}
    for i in range(0, len(ids), _IMPORT_ID_LOOKUP_CHUNK):
        stored = (
            await db.execute(
                select(Transaction.id, Transaction.booking_date, Transaction.amount).where(
                    Transaction.id.in_(ids[i : i + _IMPORT_ID_LOOKUP_CHUNK])
                )
            )
        ).all()
        for tx_id, day, amount in stored:
            row = by_id[tx_id]
            if day == row.booking_date and abs(amount - row.amount) < 0.005:
                continue
            seed = f"{tx_id}|{row.booking_date.isoformat()}|{row.amount!r}"
            row.id = f"imp_{hashlib.sha256(seed.encode()).hexdigest()[:24]}"
            renamed[tx_id] = row.id
    return renamed


async def _restored_rows_move(
    db: AsyncSession, restored: list[Transaction], marks: dict[str, str]
) -> None:
    """A row put back by an import makes its move again (#1340), unless the check marked it: hidden
    again behind the row it duplicates, it makes none (#1577). And never a hand-kept loan above
    zero (#1574, #1952): such a move refuses the import, each row asked in turn."""
    for row in restored:
        if row.id not in marks:
            await _refuse_lifting_a_loan(db, row, sign=1)
            await _reverse_manual_balance(db, row, sign=1)




async def _finalize_import(
    db: AsyncSession, new_ids: set[str], on_phase: Callable[[str], None] | None = None
) -> int:
    """Shared post-import step for every import path (one-step CSV/CAMT.053/MT940
    and the two-step bank commit): match internal transfers, recategorize the
    fresh rows and every row the match wrote (a synced leg it paired, #1971), and
    persist. ``recategorize_all`` only commits conditionally, so commit explicitly —
    otherwise the flushed inserts roll back when every row is a manual override.
    Invalidates the recurring cache since new rows can change the recurring picture.

    Returns how many of the new rows look like the same movement as a row an EARLIER
    run wrote (#782) — the second signal, reported behind the source-line key that
    already refused the rows it recognised. A report, never a refusal: the natural key
    is not unique (transfers exist twice by design; one statement can list a payment
    twice). `on_phase` hears `link` and `sort` as each starts, for the import task (#1541)."""
    from app.services.account_rematch import changed_since, window_start
    from app.services.categorization import recategorize_all
    from app.services.recurring_expenses import invalidate_recurring_cache
    from app.services.transfer_matcher import match_internal_transfers

    if not new_ids:
        await db.commit()
        return 0
    if on_phase is not None:
        on_phase("link")
    since = window_start()
    await match_internal_transfers(db)
    written = await changed_since(db, since)
    if on_phase is not None:
        on_phase("sort")
    await recategorize_all(db, transaction_ids=new_ids | written)
    await db.commit()
    invalidate_recurring_cache()
    return await count_rows_matching_earlier(db, new_ids)


async def _mark_second_source(
    db: AsyncSession,
    account_id: str,
    new_rows: list[Transaction],
    parsed_rows: list[Transaction],
    restored: list[Transaction],
    days_before: Mapping[str, date] | None = None,
) -> int:
    """THE SECOND LEVEL, ON THE SERVER, for the one-step routes (#1455): of the rows just written,
    how many are probably a row this account already had from another source, each marked as its
    duplicate, reversibly (ADR-0013), by `same_booking`. The whole file's ids and source-line keys
    go along, so a row one of the file's own skipped lines stands for is never another line's match,
    and only the days the file covers are compared. The rows an undone import hid and this file put
    back are checked with them, as arrivals of the same file (#1577)."""
    known_ids = [row.id for row in parsed_rows]
    known_hashes = [row.source_line_hash for row in parsed_rows if row.source_line_hash]
    marks = await mark_probable_duplicates(
        db,
        account_id,
        [*new_rows, *restored],
        covers=span_of(row.booking_date for row in parsed_rows),
        known_ids=known_ids,
        known_hashes=known_hashes,
    )
    if days_before:
        marks = await _mark_on_the_day_read_before(
            db,
            account_id,
            [*new_rows, *restored],
            marks,
            days_before,
            covers=span_of(days_before.get(row.id, row.booking_date) for row in parsed_rows),
            known_ids=known_ids,
            known_hashes=known_hashes,
        )
    await _restored_rows_move(db, restored, marks)
    return len(marks)


async def _mark_on_the_day_read_before(
    db: AsyncSession,
    account_id: str,
    rows: list[Transaction],
    marks: dict[str, str],
    days_before: Mapping[str, date],
    *,
    covers: tuple[date, date] | None,
    known_ids: Iterable[str],
    known_hashes: list[str],
) -> dict[str, str]:
    """THE SECOND LEVEL ON THE DAY AN EARLIER IMPORT READ (#1962), where a row written then without a
    key still stands: a visible row whose line moved (`days_before`, by id) is checked once more on
    that day, in the days the file covered then, against the rows nothing took. Returns `marks` with it."""
    arrivals = [
        replace(Booking.of(row), booking_date=days_before[row.id])
        for row in rows
        if row.duplicate_of_id is None and row.id in days_before
    ]
    if not arrivals or covers is None:
        return marks
    later = await probable_duplicates(
        db,
        account_id,
        arrivals,
        origin=ORIGIN_IMPORT,
        covers=covers,
        known_ids=[*known_ids, *(row.id for row in rows), *marks.values()],
        known_hashes=known_hashes,
    )
    for row in rows:
        if row.id in later:
            row.duplicate_of_id = later[row.id]
    return {**marks, **later}


def _days_read_before(lines: list[BankStatementTransaction], rows: list[Transaction]) -> dict[str, date]:
    """{row id: the day an earlier import read its line on}, for each line #1962 moved."""
    return {
        row.id: line.key_date
        for line, row in zip(lines, rows, strict=True)
        if line.key_date is not None and line.key_date != line.booking_date
    }




def _is_mt940(raw: bytes) -> bool:
    """Return True if the bytes look like an MT940 SWIFT file."""
    return _statement_is_mt940(decode_statement(raw[:512]))


def _parse_camt053(
    text: str,
    account_id: str,
    closed_on: date | None = None,
) -> tuple[list[Transaction], list[dict[str, object]], dict[str, date]]:
    """CAMT.053 XML as this route's rows, one after `closed_on` an error; ValueError if not one."""
    parsed, errors = parse_camt053(text)
    kept = _open_rows(parsed.transactions, closed_on, errors)
    rows = statement_rows_to_transactions(kept, account_id)
    return rows, errors, _days_read_before(kept, rows)


def _parse_mt940(
    raw: bytes,
    account_id: str,
    closed_on: date | None = None,
) -> tuple[list[Transaction], list[dict[str, object]], dict[str, date]]:
    """MT940 bytes as this route's rows, one after `closed_on` an error; ValueError if unreadable."""
    parsed, errors = parse_mt940(decode_statement(raw))
    kept = _open_rows(parsed.transactions, closed_on, errors)
    rows = statement_rows_to_transactions(kept, account_id)
    return rows, errors, _days_read_before(kept, rows)


class ResetOverridesRequest(BaseModel):
    """Request body for resetting manual categorisation overrides.

    Either limit the reset to a selection via ``transaction_ids``, or reset all
    overrides at once by setting ``confirm=true``.
    """

    transaction_ids: list[str] | None = Field(
        default=None,
        description="Optional selection of transaction IDs to reset; omit to target all overrides.",
    )
    confirm: bool = Field(
        default=False,
        description="Must be true to reset all overrides when no transaction_ids selection is given.",
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "transaction_ids": ["imp_3f2a9c1b4d5e6f7a8b9c0d1e"],
                "confirm": False,
            }
        }
    )


class BulkCategorizeRequest(BaseModel):
    """Request body for bulk-categorising a selection of transactions to one category."""

    transaction_ids: list[str] = Field(
        ...,
        min_length=1,
        description="Transaction IDs to categorise: a selection on the list, or the rows one answer covers.",
    )
    category_id: str = Field(
        ..., description="Target category id assigned to every selected transaction."
    )
    remember: bool = Field(
        ...,
        description=(
            "Whether this assignment is remembered for the counterparty's transactions still to "
            "come. The question screen sends true: an answer about a counterparty is meant to "
            "teach. The selection bar sends false: it files the ticked rows and nothing else. "
            "True records `bulk_action` feedback, which writes the counterparty->category memory "
            "and the merchant alias, so the engine proposes this category again. False assigns and "
            "locks the rows and teaches nothing. "
            "REQUIRED ON PURPOSE, with no default: a default that repeated the old always-teach "
            "behaviour would let any caller that forgot the field keep teaching silently, which is "
            "the exact fault this field exists to end. "
            "What it does NOT govern: the rows are assigned and locked as a manual override either "
            "way -- assigning is about the transactions that are here, remembering is about the "
            "ones still to come. Nor does it govern the local ML model, which trains on every "
            "categorised transaction rather than on feedback rows, exactly as a single manual edit "
            "does. This field is about the rule, not about the statistics."
        ),
    )
    file_whole: bool = Field(
        default=False,
        description=(
            "Whether a split row in the selection is filed whole (#2825, TXN-14): its parts are "
            "dropped when its category changes, so every figure moves with it. The selection bar "
            "sends true, the reader filing the ticked rows; the question screen leaves it false, "
            "since an answer about a counterparty never shows the parts it would drop."
        ),
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "transaction_ids": ["imp_3f2a9c1b4d5e6f7a8b9c0d1e"],
                "category_id": "cat_groceries",
                "remember": True,
            }
        }
    )


class BulkTagsRequest(BaseModel):
    """Request body for adding and removing tags on a selection of transactions at once (#1071)."""

    transaction_ids: list[str] = Field(
        ...,
        min_length=1,
        description="Transaction IDs to change (the list's selection).",
    )
    add: list[str] = Field(
        default_factory=list,
        description="Tags to attach to every selected transaction that does not carry them yet.",
    )
    remove: list[str] = Field(
        default_factory=list,
        description="Tags to take off every selected transaction that carries them.",
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "transaction_ids": ["imp_3f2a9c1b4d5e6f7a8b9c0d1e"],
                "add": ["work"],
                "remove": ["reimbursable"],
            }
        }
    )


class MergeDuplicatesRequest(BaseModel):
    """Confirm one or more transactions as duplicates of a surviving row."""

    keep_id: str = Field(
        ..., description="The surviving transaction; kept and left fully visible."
    )
    hide_ids: list[str] = Field(
        ...,
        description="The losing duplicate rows to soft-hide (sets duplicate_of_id -> keep_id).",
    )
    override_amount_mismatch: bool = Field(
        False,
        description=(
            "Set to merge rows whose amounts diverge beyond the tolerance band anyway "
            "(e.g. a legitimate small currency-rounding difference). Without it, a "
            "mismatched pair is rejected rather than silently dropping the difference "
            "from every money total."
        ),
    )

    model_config = ConfigDict(
        json_schema_extra={"example": {"keep_id": "eb_txn_a", "hide_ids": ["eb_txn_b"]}}
    )


class UnmergeDuplicatesRequest(BaseModel):
    """Undo a merge: clear duplicate_of_id and restore any manual-account balance."""

    ids: list[str] = Field(..., description="Soft-merged transaction IDs to restore (unhide).")

    model_config = ConfigDict(json_schema_extra={"example": {"ids": ["eb_txn_b"]}})


class HideAgainRow(BaseModel):
    """One row of a group put back, and the row it stood behind (#1597)."""

    id: str = Field(..., description="The row to hide again.")
    duplicate_of_id: str = Field(
        ...,
        description=(
            "The row it stood behind before it was put back, or its own id when it was hidden on "
            "its own."
        ),
    )

    model_config = ConfigDict(
        json_schema_extra={"example": {"id": "imp_txn_b", "duplicate_of_id": "eb_txn_b"}}
    )


class HideAgainRequest(BaseModel):
    """The Undo of a group put back: every row hidden again the way it was (#1597)."""

    rows: list[HideAgainRow] = Field(
        ..., description="The rows the group put back, each with the row it stood behind."
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "rows": [
                    {"id": "imp_txn_b", "duplicate_of_id": "eb_txn_b"},
                    {"id": "imp_txn_c", "duplicate_of_id": "imp_txn_c"},
                ]
            }
        }
    )


def _parse_id_list(raw: str | None, field_name: str, cap: int = _MAX_FILTER_IDS) -> list[str]:
    ids = [item.strip() for item in (raw or "").split(",") if item.strip()]
    if len(ids) > cap:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Too many {field_name} (max {cap}).",
        )
    return ids


def _validate_filter_ranges(
    from_date: date | None,
    to_date: date | None,
    min_amount: Decimal | None,
    max_amount: Decimal | None,
) -> None:
    """Item 6.1 — reject reversed date/amount ranges with 422 instead of silently empty."""
    if from_date is not None and to_date is not None and from_date > to_date:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="from_date must not be after to_date.",
        )
    if min_amount is not None and max_amount is not None and min_amount > max_amount:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="min_amount must not be greater than max_amount.",
        )



def _escape_ilike(value: str) -> str:
    """Item 7.4 — escape SQL LIKE wildcards (% and _) in user input.

    Combine with ``.ilike(term, escape="\\\\")`` on the SQLAlchemy side.
    """
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


async def _search_params(db: AsyncSession, search: str | None) -> dict[str, object]:
    """THE ONE SEARCH (#1161): what `_apply_filters` needs to search, decided once for every caller.

    The list, the summary and the export used to search three ways — an FTS5 prefix match capped
    at 5,000 ids here, LIKE %term% there — and measured on a real ledger 22 % of single words
    made the list and the summary disagree, two-word searches in 22 of 28 cases, the cap on top.
    A count above a list that was made another way is the bug report "the number doesn't match
    my list", and it is not a cap: it is two definitions of one word.

    What a search MEANS lives in `services/transaction_search.py` (#1389): every word somewhere in
    the row, a piece of a word whatever the index knows, a figure as an amount in or out.
    """
    return await transaction_search.search_params(db, search)


def _clean_counterparty_label_fallback(
    raw_label: str, known_banks: dict[str, str] | None = None
) -> str:
    """The shared cleaner, kept behind the old name at this call site.

    This WAS a second copy, and the two answered differently: measured on 1.976 real counterparty
    names they disagreed on 216, and this one was the worse of the pair — a bare `.title()` over
    the whole string, so "NS GROEP IZ NS REIZIGERS" came back "Ns Groep Iz Ns Reizigers" where the
    dashboard's per-token version kept the acronyms. Two copies of one idea with two behaviours,
    on two screens nobody sees at the same time.
    """
    from app.services.merchant_lookup import clean_merchant_label

    return clean_merchant_label(raw_label, known_banks)


def _prefer_merchant_display_name(*, canonical_name: str, counterparty_name: str) -> str:
    canonical_clean = _clean_counterparty_label_fallback(canonical_name)
    fallback_clean = _clean_counterparty_label_fallback(counterparty_name)

    if not canonical_clean:
        return fallback_clean
    if not fallback_clean:
        return canonical_clean

    canonical_tokens = canonical_clean.split()
    fallback_tokens = fallback_clean.split()
    if len(canonical_tokens) == 1 and len(fallback_tokens) >= 2:
        canonical_token = canonical_tokens[0].casefold()
        fallback_first = fallback_tokens[0].casefold()
        if (
            canonical_token == fallback_first
            and canonical_token in _GENERIC_CANONICAL_MERCHANT_NAMES
        ):
            return fallback_clean

    return canonical_clean


def _serialize_transaction_subscription_profile(
    *,
    transaction_id: str,
    txn: Transaction,
    key: tuple[Literal["iban", "name"], str] | None,
    profile: SubscriptionProfile | None,
) -> TransactionSubscriptionProfileRead:
    return TransactionSubscriptionProfileRead(
        transaction_id=transaction_id,
        key_kind=key[0] if key else None,
        key_value=key[1] if key else None,
        is_subscription=bool(txn.is_subscription),
        is_recurring_override=txn.is_recurring_override,
        profile_exists=profile is not None,
        start_date=profile.start_date if profile else None,
        contract_end_date=profile.contract_end_date if profile else None,
        notice_period_days=profile.notice_period_days if profile else None,
        billing_cycle=profile.billing_cycle if profile else None,
        billing_cycle_by_reader=bool(profile and profile.billing_cycle_by_reader),
        status=profile.status if profile else None,
    )


def _collation_key(text: str) -> str:
    """Case and accents set aside, the way a reader's alphabet reads: "Émile" beside "Emma"."""
    return "".join(
        ch for ch in unicodedata.normalize("NFKD", text) if not unicodedata.combining(ch)
    ).casefold()


def _shown_description(
    label: str | None, name: str | None, description: str | None, cleaned: dict[str, str]
) -> str:
    """The text the list's Description column prints for a row (#1077, F45).

    Picked the way `transaction-table.tsx` picks it through `parseTxnDisplay`: the reader's own
    label; else the counterparty name as this endpoint cleans it (the row's
    `merchant_clean_name`); else, with no counterparty at all, the shop out of a card-terminal
    line, or the description; else a dash. Case does not matter here — the key folds it.
    """
    if label:
        return label
    if name is not None:
        return cleaned.get(name, name)
    text = description or ""
    if _PIN_LINE.match(text):
        parts = text.split(" | ")
        shop = re.sub(r",PAS[0-9]+$", "", parts[1] if len(parts) > 1 else "").strip()
        return re.sub(r"^[A-Z]{2,4}\*", "", shop) or text
    return description if description is not None else "-"


def _shown_category_rank(
    category_id: str | None, is_internal: bool, rank: dict[str, int], unnamed: int
) -> int:
    """Where a row's category cell falls in the client's order (#1077, F45).

    As `transaction-category-cell.tsx` prints it: a transfer reads "Internal transfer" whatever
    its category, and a row whose category the client does not know reads "-".
    """
    if is_internal or category_id == _CAT_INTERNAL:
        return rank.get(_CAT_INTERNAL, unnamed)
    if category_id is None:
        return unnamed
    return rank.get(category_id, unnamed)


async def _counterparty_shown_names(
    db: AsyncSession, names: set[str], known_banks: dict[str, str]
) -> tuple[dict[str, str], dict[str, int], dict[str, str]]:
    """The name each raw counterparty is SHOWN under, its merchant id and its website.

    ONE READING for the page and for the Description sort (#1077, F45), so the column sorts on the
    text it prints. Moved here out of `list_transactions` unchanged, except that the alias and
    merchant lookups are asked in chunks: a sort over a whole ledger names every counterparty in
    it, and one `IN` over all their phrases would lean on the SQLite build's variable limit.

    SEEDED, the way `dashboard.py` already seeds its own: every name gets the fallback cleaner and
    a merchant match upgrades it afterwards. Empty, only the names that matched a merchant came back
    cleaned — so the transactions list and the categorise workbench showed the bank's shouting for
    everything else, which is most of it.

    THE KEY IS NOT TOUCHED. `merchant_clean_name` is a separate field and every consumer of it is a
    display site; the counterparty key stays IBAN-first with the RAW name as its fallback. Cleaning
    it here cannot move a group under someone who is halfway through the screen.
    """
    clean_name_map: dict[str, str] = {
        name: _clean_counterparty_label_fallback(name, known_banks) for name in names
    }
    merchant_id_map: dict[str, int] = {}
    website_map: dict[str, str] = {}
    if not names:
        return clean_name_map, merchant_id_map, website_map

    from app.models.merchant import Merchant as MerchantModel
    from app.models.merchant import MerchantAlias
    from app.services.merchant_lookup import normalize_name as _normalize_name
    from app.services.merchant_lookup import phrase_windows as _phrase_windows

    # Build all sliding-window phrases per name (same logic as categorization)
    name_to_phrases: dict[str, list[str]] = {}
    all_phrases: set[str] = set()
    for raw_name in names:
        norm = _normalize_name(raw_name)
        if norm:
            phrs = _phrase_windows(norm)
            name_to_phrases[raw_name] = phrs
            all_phrases.update(phrs)

    phrases = sorted(all_phrases)
    phrase_to_mid: dict[str, int] = {}
    for start in range(0, len(phrases), _IMPORT_ID_LOOKUP_CHUNK):
        alias_rows = (
            await db.execute(
                select(MerchantAlias.search_string, MerchantAlias.merchant_id).where(
                    MerchantAlias.search_string.in_(phrases[start : start + _IMPORT_ID_LOOKUP_CHUNK]),
                    MerchantAlias.alias_type == "name",
                )
            )
        ).all()
        phrase_to_mid.update({row.search_string: row.merchant_id for row in alias_rows})
    # Pick the longest (most specific) match per name
    norm_to_mid: dict[str, int] = {}
    for raw_name, phrs in name_to_phrases.items():
        for ph in phrs:  # longest first
            if ph in phrase_to_mid:
                norm_to_mid[raw_name] = phrase_to_mid[ph]
                break
    merchant_ids = sorted(set(norm_to_mid.values()))
    if not merchant_ids:
        return clean_name_map, merchant_id_map, website_map

    merchant_id_map = dict(norm_to_mid)
    mid_to_clean_name: dict[int, str] = {}
    mid_to_website: dict[int, str] = {}
    for start in range(0, len(merchant_ids), _IMPORT_ID_LOOKUP_CHUNK):
        merchant_rows = (
            await db.execute(
                select(
                    MerchantModel.id,
                    MerchantModel.clean_name,
                    MerchantModel.website,
                ).where(MerchantModel.id.in_(merchant_ids[start : start + _IMPORT_ID_LOOKUP_CHUNK]))
            )
        ).all()
        mid_to_clean_name.update({row.id: row.clean_name for row in merchant_rows if row.clean_name})
        mid_to_website.update({row.id: row.website for row in merchant_rows if row.website})
    for raw_name, mid in norm_to_mid.items():
        clean_name = mid_to_clean_name.get(mid)
        if clean_name:
            clean_name_map[raw_name] = _prefer_merchant_display_name(
                canonical_name=clean_name,
                counterparty_name=raw_name,
            )
        if mid in mid_to_website:
            website_map[raw_name] = mid_to_website[mid]
    return clean_name_map, merchant_id_map, website_map


def _filed_under(category_ids: list[str]) -> Any:
    """A row is in a category the way every category figure counts it (#2825, TXN-3): a split row
    by its parts, any other row by its own category (`money_agg.category_totals_in_base`).

    The filter read the row's own category alone, so the drill-down under a figure that counts a
    split part listed nothing, and a split row whose parts all sit elsewhere was listed under its
    own category at its whole amount. A row with an empty or null `splits` is not split, as the
    figures read it.
    """
    split = func.coalesce(json_array_size(Transaction.splits), 0) > 0
    part = json_elements(Transaction.splits).table_valued(column("value", JSON))
    return or_(
        and_(~split, Transaction.category_id.in_(category_ids)),
        and_(
            split,
            select(part.c.value)
            .where(part.c.value["category_id"].as_string().in_(category_ids))
            .exists(),
        ),
    )


def _apply_filters(q: Select, params: dict) -> Select:
    needs_account_join = bool(params.get("account_iban"))
    if needs_account_join:
        q = q.join(Account, Account.id == Transaction.account_id)

    if params.get("from_date"):
        q = q.where(Transaction.booking_date >= params["from_date"])
    if params.get("to_date"):
        q = q.where(Transaction.booking_date <= params["to_date"])
    if params.get("account_id"):
        q = q.where(Transaction.account_id == params["account_id"])
    if params.get("account_ids"):
        q = q.where(Transaction.account_id.in_(params["account_ids"]))
    if params.get("account_iban"):
        q = q.where(Account.iban == params["account_iban"])
    if params.get("category_id"):
        q = q.where(_filed_under([params["category_id"]]))
    if params.get("category_ids"):
        q = q.where(_filed_under(params["category_ids"]))
    if params.get("direction") == "debit":
        q = q.where(Transaction.amount < 0)
    if params.get("direction") == "credit":
        q = q.where(Transaction.amount > 0)
    # THE KIND OF ROW (#1077, F44). The kinds do not overlap: income and spending are money that
    # came in or went out, and money moved between your own accounts is neither, so both leave the
    # transfers to the third kind. The fourth, a balance correction, is not a booking at all (the
    # owner's decision of 25 September 2026) and is listed by `GET /transactions/balance-corrections`.
    kind = params.get("kind")
    if kind == "income":
        q = q.where(Transaction.amount > 0, Transaction.is_internal_transfer.is_(False))
    elif kind == "spending":
        q = q.where(Transaction.amount < 0, Transaction.is_internal_transfer.is_(False))
    elif kind == "transfers":
        q = q.where(Transaction.is_internal_transfer.is_(True))
    if params.get("exclude_internal"):
        q = q.where(Transaction.is_internal_transfer.is_(False))
    if params.get("exclude_excluded_categories"):
        # And the bookings left out one by one (#604, F13): the same "not in the totals".
        q = q.where(Transaction.excluded_from_reports.is_(False))
        excluded_subq = select(Category.id).where(Category.is_excluded_from_cashflow.is_(True))
        q = q.where(
            or_(
                Transaction.category_id.is_(None),
                Transaction.category_id.notin_(excluded_subq),
            )
        )
    if params.get("kpi_filters"):
        # THE KPI'S OWN SCOPE (#1338). Leaving out transfers and excluded categories was not the
        # whole of it: the figure also counts only active synced accounts and drops a counterparty
        # that is an own account, so a drill-down under Income listed a manual account's rows and
        # a transfer the matcher had not paired, and showed more than the figure above it counted.
        q = q.where(*params["kpi_filters"])
    if params.get("budget_filters"):
        # THE BOARD'S OWN SCOPE (#2825, DRL-1), as `kpi_filters` is the KPI's: an envelope's detail
        # listed a row on an account the reader hid and one left out of the totals as spending of
        # the envelope, which its Spent never counted (`budget_envelopes._cashflow_spend_filters`).
        q = q.where(*params["budget_filters"])
    if params.get("only_subscriptions"):
        q = q.where(Transaction.is_subscription.is_(True))
    if params.get("only_fixed_costs"):
        from app.core.constants import FIXED_COST_CATEGORY_IDS
        q = q.where(Transaction.category_id.in_(FIXED_COST_CATEGORY_IDS))
    if params.get("tags"):
        # ANY OF THE TAGS NAMED (#1077, F43), the way the account and category lists combine. A tag
        # is an element of the row's JSON list and is matched whole: `json_text_elements` walks the
        # list of the row in hand, so "work" does not find "homework".
        tag = json_text_elements(Transaction.tags).table_valued("value")
        q = q.where(select(tag.c.value).where(tag.c.value.in_(params["tags"])).exists())
    if params.get("counterparty"):
        # ONE COUNTERPARTY'S ROWS, as its page counts them (#2825, DRL-3;
        # `counterparties.counterparty_conditions`): the stored name whole, in any case, and no
        # transfer between your own accounts. The page listed a word search under its figures,
        # another shop's rows and every row that only mentioned the name among them.
        q = q.where(
            func.unicode_lower(Transaction.counterparty_name) == unicode_fold(params["counterparty"].strip()),
            Transaction.is_internal_transfer.is_(False),
        )
    if params.get("search"):
        q = q.where(transaction_search.search_condition(params))
    if params.get("min_amount") is not None or params.get("max_amount") is not None:
        q = q.where(transaction_search.amount_within(params.get("min_amount"), params.get("max_amount")))
    if params.get("min_size") is not None:
        q = q.where(transaction_search.size_at_least(params["min_size"]))
    _src = params.get("import_source")
    if _src == "psd2":
        q = q.where(
            ~Transaction.id.like("imp_stmt_%"),
            ~Transaction.id.like("manual_%"),
            ~Transaction.id.regexp_match(r"^[0-9]"),
        )
    elif _src == "statement_import":
        q = q.where(Transaction.id.like("imp_stmt_%"))
    elif _src == "legacy_sync":
        q = q.where(Transaction.id.regexp_match(r"^[0-9]"))
    elif _src == "manual":
        q = q.where(Transaction.id.like("manual_%"))
    if params.get("import_run_ids"):
        # The rows these statement imports wrote (#1546): the Hidden tab opened from an import's
        # done panel, and "put back all" on an import's head, which gathers what it restores.
        q = q.where(Transaction.import_run_id.in_(params["import_run_ids"]))
    # Soft-merged duplicates are hidden from every listing/export by default. `merged_only`
    # flips this to return ONLY hidden duplicates — the recovery surface a user needs to find
    # and unmerge a mistakenly-merged transaction without touching the database.
    if params.get("merged_only"):
        q = q.where(Transaction.duplicate_of_id.is_not(None))
    else:
        q = q.where(Transaction.duplicate_of_id.is_(None))
    return q


async def _list_filter_params(
    from_date: date | None = Query(default=None),
    to_date: date | None = Query(default=None),
    account_id: str | None = Query(default=None),
    account_ids: str | None = Query(default=None, description="Comma-separated account IDs"),
    account_iban: str | None = Query(default=None),
    category_id: str | None = Query(default=None),
    category_ids: str | None = Query(default=None, description="Comma-separated category IDs"),
    direction: Literal["debit", "credit"] | None = Query(default=None),
    exclude_internal: bool = Query(default=True),
    exclude_excluded_categories: bool = Query(default=False, description="Exclude transactions whose category is flagged is_excluded_from_cashflow, matching the dashboard income/expense KPI scoping."),
    kpi_scope: bool = Query(default=False, description="Only the rows the dashboard's income and expense figures count: active synced accounts, no counterparty that is an own account, nothing left out of the totals (#1338)."),
    budget_scope: bool = Query(default=False, description="Only the rows the budget board's Spent counts (#2825, DRL-1): no transfer or duplicate, nothing left out of the totals or on a hidden account, no own account as counterparty, nothing dated after today."),
    only_subscriptions: bool = Query(default=False, description="Only show transactions flagged as recurring subscriptions."),
    only_fixed_costs: bool = Query(default=False, description="Only show transactions in fixed-cost categories."),
    merged_only: bool = Query(default=False, description="Return ONLY soft-merged duplicate rows (hidden from normal listings) — the recovery surface for finding and undoing a confirmed duplicate."),
    import_run_ids: str | None = Query(default=None, description="Comma-separated import run ids (#1546): only the rows those statement imports wrote. With `merged_only`, what they left hidden."),
    import_source: Literal["psd2", "statement_import", "legacy_sync", "manual"] | None = Query(default=None),
    search: str | None = Query(default=None, max_length=100),
    counterparty: str | None = Query(default=None, max_length=255, description="One counterparty's rows, as its page counts them (#2825, DRL-3): the stored name whole, case-insensitive, no internal transfers."),
    min_amount: AmountNumber | None = Query(default=None),
    max_amount: AmountNumber | None = Query(default=None),
    min_size: AmountNumber | None = Query(default=None, ge=0, description="Only rows whose size, the amount without its sign, is at least this, in the row's own currency (#2825, TXN-4): the list's High value quick filter, money in and out alike. `min_amount` compares the signed amount."),
    kind: Literal["income", "spending", "transfers"] | None = Query(default=None, description="The kind of row (#1077, F44): `income` and `spending` are money in and out that is not a transfer between your own accounts, `transfers` is only those. A balance correction is not a booking and is listed by `GET /transactions/balance-corrections`."),
    tags: str | None = Query(default=None, description="Comma-separated tags (#1077, F43): only rows carrying at least one of them, each matched whole."),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """THE LIST'S FILTER, read once for every route that answers it (#2753): the paginated list,
    the summary (#2762) and the CSV export take the same parameters and hand `_apply_filters` the
    same params, so the totals and the file hold the rows the screen shows. The export took its own copy of the parameters and had
    seven fewer; FastAPI drops a parameter a route does not declare without a word, and the file
    held more rows than the table it was downloaded from."""
    _validate_filter_ranges(from_date, to_date, min_amount, max_amount)
    # One search, decided once for the list, the summary and the export alike (#1161). The
    # pre-lookup that stood here carried up to 5,000 ids through Python and stopped there.
    search_params = await _search_params(db, search)

    return {
        "from_date": from_date,
        "to_date": to_date,
        "account_id": account_id,
        "account_ids": _parse_id_list(account_ids, "account_ids"),
        "account_iban": account_iban,
        "category_id": category_id,
        # A category filter is bounded by the size of a category list, as the category column's
        # order is (#2924): an envelope's branch of more than a hundred opened its "All of" list on a 422.
        "category_ids": _parse_id_list(category_ids, "category_ids", _MAX_CATEGORY_ORDER),
        "direction": direction,
        "exclude_internal": exclude_internal,
        "exclude_excluded_categories": exclude_excluded_categories,
        "kpi_filters": (
            _external_cashflow_filter(
                await _eb_account_ids(db), await _own_ibans(db), await _cashflow_excluded_category_ids(db)
            )
            if kpi_scope
            else None
        ),
        # The category clause left to the category filter, as the board's split-aware sum leaves it
        # to the parts (`categories_per_part`); the rest of the board's scope applies to the row.
        "budget_filters": (
            budget_envelopes._cashflow_spend_filters(categories_per_part=True) if budget_scope else None
        ),
        "only_subscriptions": only_subscriptions,
        "only_fixed_costs": only_fixed_costs,
        "merged_only": merged_only,
        "kind": kind,
        "tags": _parse_id_list(tags, "tags"),
        "import_run_ids": _parse_id_list(import_run_ids, "import_run_ids"),
        "import_source": import_source,
        **search_params,
        "counterparty": counterparty,
        "min_amount": min_amount,
        "max_amount": max_amount,
        "min_size": min_size,
    }


@router.get(
    "/summary",
    response_model=TransactionSummary,
    summary="Totals over a whole filtered selection",
    description=(
        "Count, distinct counterparties, the absolute total and the signed net in the base "
        "currency for the SAME filter the paginated list takes — over the whole selection rather "
        "than one page of it. Money is summed per currency and each total converted once (never "
        "raw-added). The net always leaves own-account transfers out, whatever `exclude_internal` "
        "says. With `sides=true` the same answer also carries the credit and the debit side of "
        "the filter, each the answer `direction=credit` or `direction=debit` would give."
    ),
)
async def transactions_summary(
    params: dict[str, Any] = Depends(_list_filter_params),
    sides: bool = Query(
        default=False,
        description=(
            "Also answer the credit and the debit side of the same filter in `sides`, each "
            "exactly the answer `direction=credit` or `direction=debit` gives (#2696). A side "
            "the `direction` filter already leaves out is null."
        ),
    ),
    db: AsyncSession = Depends(get_db),
) -> TransactionSummary:
    """Return counts and the absolute total in the base for a filtered selection.

    It shares the list's parameters (``_list_filter_params``) and ``_apply_filters`` with the list
    endpoint on purpose: a summary built from its own copy of the filters is a sentence that can
    disagree with the rows underneath it, and the one thing this sentence exists to do is describe
    those rows at a scale they cannot show. Its own copy of the parameters lacked four of the
    list's (#2762), and FastAPI drops a parameter a route does not declare without a word.

    A search is answered the way the list answers it — `_search_params` decides once, for
    every caller, whether this term goes to the FTS index or to LIKE, and there is no cap on
    either (#1161). The phone header reads ``net_eur`` (#795) above a list made from the same
    decision, so the two cannot describe two selections.
    """
    summary = await _summarize(db, params)
    if not sides:
        return summary
    # THE FOOT'S THREE FIGURES IN ONE ANSWER (#2696). The dashboard's transactions card asked this
    # route three times on every load, for the whole filter and for each direction. Each side is
    # the SAME computation over the same params with only `direction` set, so it is the answer
    # the separate request gives, field for field; nothing here adds the sides up.
    summary.sides = TransactionSummarySides(
        credit=(
            await _summarize(db, {**params, "direction": "credit"})
            if params["direction"] in (None, "credit")
            else None
        ),
        debit=(
            await _summarize(db, {**params, "direction": "debit"})
            if params["direction"] in (None, "debit")
            else None
        ),
    )
    return summary


async def _summarize(db: AsyncSession, params: dict[str, Any]) -> TransactionSummary:
    """The summary of one filtered selection: what `GET /transactions/summary` answers for it."""
    count = (
        await db.execute(
            select(func.count()).select_from(
                _apply_filters(select(Transaction.id), params).subquery()
            )
        )
    ).scalar_one()

    # ONE COUNTERPARTY, ONE DEFINITION — her ruling of 10 August, and this is the server half of
    # it. IBAN first, because an IBAN is the identity and a name is how that identity was spelled
    # this week; lower-cased past ASCII (`unicode_lower`, #2149), because "ÉCOLE LYON" and "École
    # Lyon" are one counterparty to a reader and two of them cost the same decision twice. No
    # fallback to the description: the bank fills that field, so two unrelated payments sharing one
    # would become a counterparty that does not exist — and a row with neither an IBAN nor a name is
    # not a counterparty at all, which count(distinct ...) handles by dropping NULL.
    identity = func.unicode_lower(
        func.coalesce(Transaction.counterparty_iban, Transaction.counterparty_name)
    )
    # COUNT OVER THE SUBQUERY'S OWN COLUMN: ``distinct(identity)`` over a subquery still names the
    # outer table, so SQLAlchemy joins the unfiltered table back in and counts the WHOLE ledger.
    identity_rows = _apply_filters(select(identity.label("identity")), params).subquery()
    counterparties = (
        await db.execute(select(func.count(distinct(identity_rows.c.identity))))
    ).scalar_one()

    # PER CURRENCY, the twins summed and each currency's total converted once into the base the
    # answer names (#1849) — a raw SUM would add unlike currencies 1:1 (money_agg's opening line).
    # The absolute value is taken inside the sum, so a credit and a debit of the same size add up
    # rather than cancelling: the sentence says how much is waiting, not its net position.
    conversion = await exact_figures.conversion(db)
    # UNDER A CATEGORY FILTER A SPLIT ROW HOLDS ITS PARTS IN THOSE CATEGORIES (#2825), as the
    # figure that opened the list counts them (the board's line, a category's Spent): the row is
    # listed whole, and the foot sums what it holds of the selection. -100 split into -30 Hobby
    # and -70 Groceries is 30 under Hobby, not 100. Unsplit rows keep the SQL sum.
    wanted = _filed_categories(params)
    unsplit = ~(func.coalesce(json_array_size(Transaction.splits), 0) > 0)
    whole_rows = (lambda q: q) if wanted is None else (lambda q: q.where(unsplit))
    rows = (
        await db.execute(
            whole_rows(
                _apply_filters(select(Transaction.currency, *_twin_sums(func.abs)), params)
            ).group_by(Transaction.currency)
        )
    ).all()
    # The count and the counterparty tally are exact whatever the rates say — they count rows, not
    # money. Only the total needs a conversion, so only the total falls, and the currency that
    # would settle it is named beside it.
    per_currency = _per_currency(rows)
    split_abs: dict[str, list[int | None]] = {}
    split_net: dict[str, list[int | None]] = {}
    if wanted is not None:
        split_rows = (
            await db.execute(
                _apply_filters(
                    select(Transaction.currency, Transaction.splits, Transaction.is_internal_transfer),
                    params,
                ).where(~unsplit)
            )
        ).all()
        for currency, splits, internal in split_rows:
            parts = [
                money_agg._part_minor(part.get("amount"), twin_code(currency))
                for part in splits
                if isinstance(part, dict) and part.get("category_id") in wanted
            ]
            split_abs.setdefault(currency, []).extend(None if m is None else abs(m) for m in parts)
            if not internal:
                split_net.setdefault(currency, []).extend(parts)
        _add_parts(per_currency, split_abs)

    # THE NET (#795) — the phone header's figure. Signed, so a credit does cancel a debit: this is
    # the position of the selection, not its magnitude. Own-account transfers are ALWAYS left
    # out, whatever `exclude_internal` says: the phone list shows them and its header never
    # counted them, because money moved between your own accounts is neither income nor spend.
    # Same rows as the list otherwise (`_apply_filters`, duplicates hidden), same per-currency
    # conversion as the absolute total above, same refusal when a rate is missing.
    net_rows = (
        await db.execute(
            whole_rows(_apply_filters(select(Transaction.currency, *_twin_sums(None)), params))
            .where(Transaction.is_internal_transfer.is_(False))
            .group_by(Transaction.currency)
        )
    ).all()
    net_per_currency = _per_currency(net_rows)
    _add_parts(net_per_currency, split_net)

    def in_base(totals: dict[str, Money | None]) -> Money | None:
        figures = list(totals.values())
        if None in figures:
            return None
        return fx.sum_to_base([f for f in figures if f is not None], *conversion)

    return TransactionSummary(
        base_currency=conversion.base,
        count=int(count or 0),
        counterparties=int(counterparties or 0),
        total_abs_base=in_base(per_currency),
        net_base=in_base(net_per_currency),
        unconvertible_currencies=sorted(
            cur
            for cur in {**net_per_currency, **per_currency}
            if not account_balances.converts_to_base(twin_code(cur), *conversion)
        ),
    )


def _twin_sums(wrap: Callable[..., Any] | None) -> tuple[Any, ...]:
    """A group's sum of its twins (each through `wrap`, `func.abs`) and how many twins and rows it
    holds: for `_per_currency`."""
    minor = Transaction.amount_minor if wrap is None else wrap(Transaction.amount_minor)
    return func.sum(minor), func.count(Transaction.amount_minor), func.count()


def _filed_categories(params: dict[str, Any]) -> set[str] | None:
    """The categories a category filter keeps a split row's parts in, or None without one: both
    filters given, a part in both (`_apply_filters` asks each of the row)."""
    named: list[set[str]] = []
    if params.get("category_id"):
        named.append({params["category_id"]})
    if params.get("category_ids"):
        named.append(set(params["category_ids"]))
    return set.intersection(*named) if named else None


def _add_parts(totals: dict[str, Money | None], parts: dict[str, list[int | None]]) -> None:
    """Each currency's split parts, in whole minor units, onto `_per_currency`'s totals; a part
    that cannot be read withholds its currency, as a twin no trigger wrote does."""
    for currency, minors in parts.items():
        code = twin_code(currency)
        known = totals.get(currency, from_minor(0, code))
        if known is None or None in minors:
            totals[currency] = None
        else:
            totals[currency] = known + from_minor(sum(m for m in minors if m is not None), code)


def _per_currency(rows: Any) -> dict[str, Money | None]:
    """Each currency's total, exact: its twins' sum; None where a twin no trigger could write
    leaves a gap, as the account card's flows withhold it (#1999, #2107)."""
    totals: dict[str, Money | None] = {}
    for currency, minor, twins, count in rows:
        totals[currency] = from_minor(minor or 0, twin_code(currency)) if twins == count else None
    return totals


@router.get(
    "",
    response_model=PaginatedTransactions,
    summary="Paginated transaction list",
    description=(
        "Filterable by date, account, category, direction (debit/credit), text and amount. "
        "Internal transfers are excluded by default (`exclude_internal=true`). "
        "Pagination via `?page=` and `?page_size=` (max 1000). "
        "Use `account_ids` for multiple accounts (comma-separated)."
    ),
)
async def list_transactions(
    request: Request,
    params: dict[str, Any] = Depends(_list_filter_params),
    sort_by: Literal["booking_date", "amount", "best_match", "description", "category", "amount_first"] = Query(default="booking_date", description="`best_match` ranks a row whose amount is a figure in the search, then one whose counterparty carries its words, above the rest: newest first within each, and the date's order without a search (#1389). `description` and `category` sort the whole filter on the text the list shows (#1077, F45): the reader's own label or the cleaned counterparty name, and the category in the order `category_order` gives; newest first among rows that read the same. `amount_first` is the command palette's order (#1557): when every word of the search reads as a figure, a row whose amount it is or starts ranks above the rest, newest first within each; any other search, or none, keeps the date's order."),
    category_order: str | None = Query(default=None, description="Required with `sort_by=category`: every category id, comma-separated, in the order its shown name sorts in the reader's language — the names are the client's. `cat_internal` stands where the internal-transfer label sorts, `-` where a row without a category it can name sorts."),
    sort_dir: Literal["asc", "desc"] = Query(default="desc"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=1000),
    db: AsyncSession = Depends(get_db),
) -> PaginatedTransactions:
    """Return a paginated, filterable list of transactions with merchant enrichment."""
    parsed_category_order = [
        item.strip() for item in (category_order or "").split(",") if item.strip()
    ]
    if len(parsed_category_order) > _MAX_CATEGORY_ORDER:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Too many category_order entries (max {_MAX_CATEGORY_ORDER}).",
        )
    if sort_by == "category" and not parsed_category_order:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                "sort_by=category needs category_order: the category a row shows is named in the "
                "reader's language, which only the client has."
            ),
        )

    from sqlalchemy import func as sa_func

    # Count — use a subquery so the same filters are applied
    base_q = select(Transaction.id)
    base_q = _apply_filters(base_q, params)
    count_q = select(sa_func.count()).select_from(base_q.subquery())
    count_result = await db.execute(count_q)
    total: int = count_result.scalar_one() or 0

    # Paginated
    offset = (page - 1) * page_size
    from app.services.merchant_lookup import linked_bank_names as _linked_bank_names

    _known_banks = await _linked_bank_names(db)
    shown_names: tuple[dict[str, str], dict[str, int], dict[str, str]] | None = None
    items: list[Transaction]
    if sort_by in ("description", "category"):
        # ON THE TEXT AS SHOWN (#1077, F45) — the owner's decision of 25 September 2026. What the
        # Description column prints is decided in this file (the reader's label, the cleaned name,
        # a merchant's name), and what the Category column prints is decided in the reader's
        # language, which only the client has. Neither is a column SQL can order by, so the whole
        # filter is read once — a few narrow columns — keyed on that text, and the page is cut from
        # the sorted ids. Rows that read the same stay newest first, in both directions.
        shown = list(
            (
                await db.execute(
                    _apply_filters(
                        select(
                            Transaction.id,
                            Transaction.counterparty_label,
                            Transaction.counterparty_name,
                            Transaction.description,
                            Transaction.category_id,
                            Transaction.is_internal_transfer,
                        ),
                        params,
                    ).order_by(Transaction.booking_date.desc(), Transaction.id.desc())
                )
            ).all()
        )
        if sort_by == "description":
            shown_names = await _counterparty_shown_names(
                db, {row.counterparty_name for row in shown if row.counterparty_name}, _known_banks
            )
            cleaned = shown_names[0]
            shown.sort(
                key=lambda row: _collation_key(
                    _shown_description(
                        row.counterparty_label, row.counterparty_name, row.description, cleaned
                    )
                ),
                reverse=sort_dir == "desc",
            )
        else:
            rank = {category: i for i, category in enumerate(parsed_category_order)}
            unnamed = rank.get(_UNNAMED_CATEGORY, len(parsed_category_order))
            shown.sort(
                key=lambda row: _shown_category_rank(
                    row.category_id, row.is_internal_transfer, rank, unnamed
                ),
                reverse=sort_dir == "desc",
            )
        page_ids = [row.id for row in shown[offset : offset + page_size]]
        fetched = {
            txn.id: txn
            for txn in (
                await db.execute(select(Transaction).where(Transaction.id.in_(page_ids)))
            ).scalars()
        }
        items = [fetched[txn_id] for txn_id in page_ids if txn_id in fetched]
    else:
        _sort_col = Transaction.amount if sort_by == "amount" else Transaction.booking_date
        # The id by its bytes on every database (#2924), as the running-balance walk below reads it and
        # the envelope detail merges its groups: PostgreSQL's collation could order same-day ids apart.
        _tiebreak = byte_order(Transaction.id).asc() if sort_dir == "asc" else byte_order(Transaction.id).desc()
        _order = _sort_col.asc() if sort_dir == "asc" else _sort_col.desc()
        if sort_by == "best_match":
            q = select(Transaction).order_by(*transaction_search.best_match_order(params))
        elif sort_by == "amount_first":
            q = select(Transaction).order_by(*transaction_search.amount_first_order(params))
        else:
            q = select(Transaction).order_by(_order, _tiebreak)
        q = _apply_filters(q, params)
        q = q.offset(offset).limit(page_size)

        result = await db.execute(q)
        items = list(result.scalars().all())

    # Batch-lookup merchant clean names + website URLs — for the page, unless the Description sort
    # already read them for the whole filter.
    if shown_names is None:
        shown_names = await _counterparty_shown_names(
            db, {t.counterparty_name for t in items if t.counterparty_name}, _known_banks
        )
    clean_name_map, merchant_id_map, website_map = shown_names

    reads = [TransactionRead.model_validate(item) for item in items]

    user_id = await _resolve_effective_user_id(db, request)
    if user_id is not None and reads:
        txn_ids = [read.id for read in reads]
        attachment_rows = (
            await db.execute(
                select(
                    TransactionAttachment.transaction_id,
                    func.count(TransactionAttachment.id),
                )
                .where(
                    TransactionAttachment.user_id == user_id,
                    TransactionAttachment.transaction_id.in_(txn_ids),
                )
                .group_by(TransactionAttachment.transaction_id)
            )
        ).all()
        counts = {str(txn_id): int(count or 0) for txn_id, count in attachment_rows if txn_id}
        for read in reads:
            read.attachment_count = counts.get(read.id, 0)

    if website_map or clean_name_map or merchant_id_map:
        for read in reads:
            if read.counterparty_name:
                if read.counterparty_name in clean_name_map:
                    read.merchant_clean_name = clean_name_map[read.counterparty_name]
                if read.counterparty_name in merchant_id_map:
                    read.merchant_id = merchant_id_map[read.counterparty_name]
                if read.counterparty_name in website_map:
                    read.merchant_website_url = website_map[read.counterparty_name]

    # WHERE THE OTHER LEG LIVES (#555). `matched_transfer_id` names the counterpart and the
    # matcher writes it symmetrically, so the answer has always been in the database — but the one
    # reader resolved it from the rows it happened to be rendering, and a counterpart one page
    # further along came back as nothing. Whether you could see where your own money went depended
    # on where the page break fell. Resolved here instead: per transaction, once, page-independent
    # by construction rather than by a lookup that reaches further.
    partner_ids = {read.matched_transfer_id for read in reads if read.matched_transfer_id}
    if partner_ids:
        partner_rows = (
            await db.execute(
                select(Transaction.id, Transaction.account_id).where(
                    Transaction.id.in_(partner_ids)
                )
            )
        ).all()
        partner_accounts: dict[str, str | None] = {
            str(txn_id): account_id for txn_id, account_id in partner_rows
        }
        for read in reads:
            if read.matched_transfer_id:
                read.matched_transfer_account_id = partner_accounts.get(read.matched_transfer_id)

    # Local IBAN → bank name lookup (no external call)
    from app.services.iban_lookup import bank_name_from_iban as _bank_name
    for read in reads:
        if read.counterparty_iban:
            read.counterparty_bank_name = _bank_name(read.counterparty_iban)

    # THE BALANCE AFTER EACH ROW (#1077, F19), only where the filter gives it a meaning — her rule
    # of 20 September 2026: exactly one account, and the date's order. Walked back from the figure
    # `account_balances` counts for that account, so the newest booking reads the balance the
    # dashboard shows (`account_balances.running_balances_exact` says how, and when it declines).
    running_account = params["account_id"] or (
        params["account_ids"][0] if len(params["account_ids"]) == 1 else None
    )
    running_currency: str | None = None
    if running_account and sort_by == "booking_date" and not params["merged_only"]:
        walk = await account_balances.running_balances_exact(
            db, running_account, [(read.booking_date, read.id) for read in reads]
        )
        if walk is not None:
            running_currency = walk.currency
            for read in reads:
                read.running_balance = walk.after.get(read.id)

    return PaginatedTransactions(
        items=reads,
        total=total,
        page=page,
        page_size=page_size,
        pages=max(1, -(-total // page_size)),  # ceiling division
        running_balance_currency=running_currency,
    )


@router.get(
    "/date-range",
    response_model=dict[str, str | None],
    summary="Earliest and latest transaction date",
    description="Returns the earliest and latest `booking_date` in the database. Used by the UI for period navigation.",
)
async def transactions_date_range(
    db: AsyncSession = Depends(get_db),
) -> dict[str, str | None]:
    """Earliest/latest booking_date — used by the UI to bound period navigation."""
    from sqlalchemy import func as sa_func

    result = await db.execute(
        select(sa_func.min(Transaction.booking_date), sa_func.max(Transaction.booking_date))
        .where(Transaction.duplicate_of_id.is_(None))
    )
    earliest, latest = result.one()
    return {
        "earliest": earliest.isoformat() if earliest else None,
        "latest": latest.isoformat() if latest else None,
    }


@router.get(
    "/city-coordinates",
    response_model=CityCoordinatesRead,
    summary="Look up where a city is",
    description=(
        "Reads a city's map coordinates from Balance's own table. Nothing is looked up outside: "
        "a city the table does not hold answers 404, and the map says so (#1312)."
    ),
)
async def city_coordinates(
    city: str = Query(..., min_length=2, max_length=120),
    db: AsyncSession = Depends(get_db),
) -> CityCoordinatesRead:
    """Read a city's coordinates from the table; nothing leaves the machine."""
    from app.services.geocoding import known_city_coordinates

    record = await known_city_coordinates(db, city)
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="City coordinates not found.",
        )

    return CityCoordinatesRead(
        query=city,
        city=record.city_name,
        latitude=record.latitude,
        longitude=record.longitude,
        country_code=record.country_code,
        source=record.source,
    )


# In-process cache for the heavy duplicate-suspects self-join.
# The result rarely changes (only after a sync), so we cache it for 10 minutes.
import time as _time

_dup_cache: DuplicateSuspects | None = None
_dup_cache_at_seconds: float = 0.0
_DUP_CACHE_TTL = 600.0  # seconds

# HOW MANY PAIRS THE SCAN LOOKS AT, and it is a bound rather than a page: every pair inside it is
# counted, and only the GROUPS carried back are trimmed. 50,000 is headroom rather than a
# compromise, and when it IS reached the response says so: a bound that hides itself truncates the
# evidence and the count together.
_DUP_MAX_PAIRS = 50_000
# The groups actually carried back. The reader is being asked to judge duplicates by hand; a few
# hundred is already more than one sitting, and `total_groups` states the rest.
_DUP_MAX_GROUPS = 200


def _invalidate_duplicate_cache() -> None:
    global _dup_cache, _dup_cache_at_seconds
    _dup_cache = None
    _dup_cache_at_seconds = 0.0
    # The stored double-import count moves at the same moments (#847): forget it, and measure
    # again in the background — after the commit this call usually precedes.
    duplicate_import.invalidate_count()
    duplicate_import.schedule_warm_count()


@router.get(
    "/duplicate-suspects",
    response_model=DuplicateSuspects,
    summary="Possible duplicate transactions",
    description=(
        "Returns groups of transactions that may be duplicates, with a true count of how many "
        "groups were found. A pair is offered when the import's own rule says it is probably one "
        "booking (#1546: the same account, the same amount in one currency to its smallest unit, "
        "booking dates at most two days apart, the same counterparty) and the "
        "two rows did not arrive together (two synced rows, or two rows of one import, are never "
        "paired that way); or when the older exact rule matches: same IBAN + amount + description "
        "within ±1 day, or same name + amount + description on the same booking date, amounts "
        "within two cents; and, with no IBAN on either row, the same name + amount + description "
        "one day apart (#1830). Transactions tagged 'duplicate-reviewed' and internal transfers "
        "are excluded. "
        "`groups` is capped for payload size — `total_groups` is the real number, and "
        "`truncated` says even that is a floor because the pair scan hit its own bound."
    ),
)
async def list_duplicate_suspects(
    db: AsyncSession = Depends(get_db),
) -> DuplicateSuspects:
    """Find potential duplicate transactions, grouped, and count them honestly.

    The pairs are `duplicate_suspects.offered_pairs`: the import's rule (`same_booking`) between
    rows that did not arrive together, joined with the older exact-description rule
    (`duplicate_pairs.same_movement`), so the screen offers every pair an import would have hidden
    and every pair it offered before (#1546), and with that rule's name path a day apart when
    neither row names an IBAN (#1830).

    Transactions already tagged 'duplicate-reviewed' are excluded from both sides.
    Internal transfers are excluded.

    Every pair the scan finds is counted; only the groups carried back are trimmed, and the
    response states both numbers. A screen may therefore print "493" only when `truncated` is
    false — otherwise the honest sentence is "more than 493".
    """
    global _dup_cache, _dup_cache_at_seconds
    now = _time.monotonic()
    if _dup_cache is not None and (now - _dup_cache_at_seconds) < _DUP_CACHE_TTL:
        return _dup_cache

    # ONE RULE WITH THE IMPORT (#1546), and no copy of it here: the service asks `same_booking`'s
    # question of every pair of rows that did not arrive together and keeps every pair the older
    # exact rule found, each pair once. DETERMINISTIC, newest first and by id, because the answer
    # is cached for ten minutes and compared between runs, and the bound below keeps its head.
    pair_rows = await offered_pairs(db)
    truncated = len(pair_rows) > _DUP_MAX_PAIRS
    if truncated:
        pair_rows = pair_rows[:_DUP_MAX_PAIRS]
        logging.getLogger(__name__).warning(
            "duplicate-suspects: pair scan hit its bound of %d; the reported total is a floor.",
            _DUP_MAX_PAIRS,
        )
    if not pair_rows:
        empty = DuplicateSuspects(
            groups=[], total_groups=0, returned_groups=0, truncated=False
        )
        _dup_cache = empty
        _dup_cache_at_seconds = _time.monotonic()
        return empty

    # Collect all unique IDs
    all_ids: set[str] = set()
    for id1, id2 in pair_rows:
        all_ids.add(id1)
        all_ids.add(id2)

    # Build groups: union-find to cluster related IDs
    parent: dict[str, str] = {id_: id_ for id_ in all_ids}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: str, b: str) -> None:
        parent[find(a)] = find(b)

    for id1, id2 in pair_rows:
        union(id1, id2)

    groups: dict[str, list[str]] = {}
    for id_ in all_ids:
        root = find(id_)
        groups.setdefault(root, []).append(id_)

    # EVERY group is counted; only the ones carried back are loaded. That split is the point: the
    # count answers "is my money being counted twice", and it must not be bounded by how many rows
    # fit in one response.
    total_groups = len(groups)

    # Order the groups BEFORE trimming, so which ones survive is a decision and not an accident.
    date_rows = (
        await db.execute(
            select(Transaction.id, Transaction.booking_date).where(
                Transaction.id.in_(list(all_ids))
            )
        )
    ).all()
    date_by_id: dict[str, date] = {str(row[0]): row[1] for row in date_rows}
    ordered = sorted(
        groups.values(),
        key=lambda ids: max(
            (date_by_id[i] for i in ids if i in date_by_id), default=date.min
        ),
        reverse=True,
    )
    carried = ordered[:_DUP_MAX_GROUPS]

    carried_ids = {id_ for group_ids in carried for id_ in group_ids}
    txn_rows = (await db.execute(
        select(Transaction).where(Transaction.id.in_(list(carried_ids)))
    )).scalars().all()
    txn_by_id = {str(t.id): t for t in txn_rows}

    result: list[list[TransactionRead]] = []
    for group_ids in carried:
        txns = [txn_by_id[id_] for id_ in group_ids if id_ in txn_by_id]
        txns.sort(key=lambda t: t.booking_date)
        if txns:
            result.append([TransactionRead.model_validate(t) for t in txns])

    answer = DuplicateSuspects(
        groups=result,
        total_groups=total_groups,
        returned_groups=len(result),
        truncated=truncated,
    )
    _dup_cache = answer
    _dup_cache_at_seconds = _time.monotonic()
    return answer


_MERGE_MAX_IDS = 100
# A GROUP THE HIDDEN TAB PUTS BACK, OR HIDES AGAIN, IS ONE CALL (#1597). "Put back all" sent the
# restore a hundred ids per call and its Undo one call per row; the bound is what one import writes.
_GROUP_MAX_IDS = _IMPORT_MAX_ROWS


async def _load_rows(db: AsyncSession, ids: list[str]) -> dict[str, Transaction]:
    """A group call's rows by id, a chunk per statement (#1597), held for the call: the session keeps
    a row only while something holds it, so a `db.get` per row read each one again (#2115)."""
    rows: dict[str, Transaction] = {}
    for start in range(0, len(ids), _IMPORT_ID_LOOKUP_CHUNK):
        chunk = ids[start : start + _IMPORT_ID_LOOKUP_CHUNK]
        found = await db.execute(select(Transaction).where(Transaction.id.in_(chunk)))
        rows.update((row.id, row) for row in found.scalars())
    return rows




# THE FIELDS A ROW TYPED BY HAND MAY CHANGE (#1066). On a synced or imported row they are the
# bank's facts; on a manual row they are the reader's, and the balance the entry moved follows.
_MANUAL_ONLY_FIELDS = ("amount", "booking_date", "account_id", "counterparty_name", "description")


def _is_manual_row(txn: Transaction, account: Account | None) -> bool:
    """A row the reader typed: a `manual_` id on a manual account (#1065, #1066)."""
    return txn.id.startswith("manual_") and account is not None and bool(account.is_manual)


def _loan_in_credit_refusal() -> HTTPException:
    """The 422 every way that would leave a hand-kept loan in credit answers (#1574): the one
    sentence, and a code the app reads to say it in the reader's language wherever it asked."""
    return HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        detail={"code": LOAN_IN_CREDIT_CODE, "message": LOAN_WOULD_BE_IN_CREDIT},
    )


def _refuse_a_loan_in_credit(account: Account, balance: Money) -> None:
    """422 when `balance` would leave this hand-kept loan in credit (#1574).

    The one check (`schemas.account.loan_in_credit`) the account create and PATCH routes make,
    asked on a row the reader types, retypes or moves, before anything is written.
    """
    if loan_in_credit(is_manual=account.is_manual, kind=account.manual_account_kind, balance=balance):
        raise _loan_in_credit_refusal()


def _after_closing_day(closed_on: date | None, day: date) -> str | None:
    """Why no booking on `day` may land on an account closed on `closed_on`, else None (#2172)."""
    if closed_on is None or day <= closed_on:
        return None
    return f"Dated after the account's closing day, {closed_on.isoformat()}: reopen the account to book on it."


def _open_rows(
    rows: list[BankStatementTransaction], closed_on: date | None, errors: list[dict[str, object]]
) -> list[BankStatementTransaction]:
    """`rows` less those after the closing day, each named in `errors` by its row (#2172)."""
    kept = []
    for row in rows:
        if (refusal := _after_closing_day(closed_on, row.booking_date)) is None:
            kept.append(row)
        else:
            errors.append({"row": row.line_number, "message": refusal})
    return kept


def _held(account: Account) -> Money:
    """A hand-kept account's balance, exact (#1849): its twin, else its float read once."""
    figure = exact_figures.stored(account.balance_minor, account.balance, twin_code(account.currency))
    if figure is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "This account's balance is not a figure.")
    return figure


def _in(account: Account, amount: Money | Decimal) -> Money:
    """`amount` as it moves `account`'s balance: a row typed on it is in its currency, and one in
    another (an account whose currency changed since) moves it by the same figure, as it did."""
    code = twin_code(account.currency)
    if isinstance(amount, Money) and amount.currency == code:
        return amount
    figure = exact_figures.read(amount.amount if isinstance(amount, Money) else amount, code)
    if figure is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "The amount is not a figure.")
    return figure


def _row_amount(txn: Transaction) -> Money:
    """A row's amount, exact: its twin in its own currency, else its float read once."""
    figure = exact_figures.stored(txn.amount_minor, txn.amount, twin_code(txn.currency))
    if figure is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "This row's amount is not a figure.")
    return figure


async def _refuse_lifting_a_loan(db: AsyncSession, row: Transaction, *, sign: int) -> None:
    """422 when taking `row` away (`sign=-1`: hidden, merged or deleted) or putting it back
    (`sign=+1`) would take a hand-kept loan above zero (#1574, the owner's decision of 27 September
    2026: a loan never goes above zero). Asked before the row changes, of both balances that step
    moves, the way it moves them (`transfer_matcher.would_lift_a_loan_into_credit`).
    """
    if await would_lift_a_loan_into_credit(db, row, sign=sign):
        raise _loan_in_credit_refusal()


async def _retype_manual_row(db: AsyncSession, txn: Transaction, body: TransactionUpdate) -> None:
    """Change what a hand-typed row says, and move the balances the entry moved (#1066).

    Owner's decision of 19 September 2026, form A: a manual row is fully the reader's; a bank row
    keeps the bank's amount, date, account, counterparty and description, and is refused here.
    The balance follows in the same shape `create_manual_transaction` set it: the difference on
    an amount, the whole amount across two manual accounts on a move, exactly (#1849), from the
    figures read before anything is written; a split that no longer adds up to the new amount is
    refused rather than silently kept.
    """
    account = await db.get(Account, txn.account_id) if txn.account_id else None
    if not _is_manual_row(txn, account):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                "Only a row typed by hand can be re-typed: amount, date, account, counterparty and "
                "description are the bank's facts on a synced or imported row."
            ),
        )
    assert account is not None  # `_is_manual_row` said so; the type checker cannot see through it
    if txn.duplicate_of_id is not None:
        # A HIDDEN ROW NO LONGER MOVES A BALANCE (hiding reversed it), so re-typing it would move the
        # balance by a difference that is not in it (#1340). Restore it first, then change it.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This row is hidden. Restore it first, then change it.",
        )
    # The create route's refusal, where the date or the account changes (#2172).
    moving = bool(body.account_id) and body.account_id != txn.account_id
    lands_on = await db.get(Account, body.account_id) if moving else account
    day = body.booking_date or txn.booking_date
    refusal = _after_closing_day(lands_on.closed_on, day) if lands_on is not None else None
    if refusal is not None and (moving or day != txn.booking_date):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=refusal)
    current = _row_amount(txn)
    held = _held(account)
    if "account_id" in body.model_fields_set and body.account_id and body.account_id != txn.account_id:
        target = await db.get(Account, body.account_id)
        if target is None or not target.is_manual:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="A manual transaction can only move to another manual account.",
            )
        # The row takes the new account's currency, and its amount that currency's grid (#1870).
        typed = body.amount if body.amount is not None else current.amount
        refuse_off_grid(typed, target.currency)
        # NEITHER SIDE OF THE MOVE MAY LEAVE A HAND-KEPT LOAN IN CREDIT (#1574), checked on the
        # figures the whole change leaves (a new amount typed with the move lands on the new
        # account) and before anything moves.
        target_held = _held(target)
        _refuse_a_loan_in_credit(account, held - _in(account, current))
        _refuse_a_loan_in_credit(target, target_held + _in(target, typed))
        # A booking the reader made by hand always counts (#627, rule B).
        account.balance = to_float_for_unconverted((held - _in(account, current)).amount)
        held = target_held + _in(target, current)
        target.balance = to_float_for_unconverted(held.amount)
        txn.account_id = target.id
        txn.currency = target.currency
        account = target
    if body.amount is not None and body.amount != current.amount:
        refuse_off_grid(body.amount, txn.currency)
        if txn.splits:
            parts = [TransactionSplitRead.model_validate(p) for p in read_split_parts(txn.splits, txn.currency)]
            await _validate_splits(
                db, parts, Money(body.amount, twin_code(txn.currency)), kept={p.category_id for p in parts}
            )
        # The same check on a retyped amount (#1574): the balance moves by the difference typed.
        held = held + _in(account, body.amount) - _in(account, current)
        _refuse_a_loan_in_credit(account, held)
        account.balance = to_float_for_unconverted(held.amount)
        txn.amount = to_float_for_unconverted(body.amount)
    if body.booking_date is not None:
        txn.booking_date = body.booking_date
        txn.value_date = body.booking_date
    if "counterparty_name" in body.model_fields_set:
        txn.counterparty_name = (body.counterparty_name or "").strip() or None
    if "description" in body.model_fields_set:
        txn.description = (body.description or "").strip() or None
    # The twins the triggers rewrite are read back for what reads them next (a split's parent).
    await db.flush()


@router.post(
    "/duplicate-suspects/merge",
    response_model=dict[str, int | str],
    summary="Confirm duplicates (soft-merge)",
    description=(
        "Marks each `hide_ids` transaction as a duplicate of `keep_id` by setting "
        "`duplicate_of_id` — soft-hiding it from every figure, listing and detection while "
        "keeping the row (so a re-sync never resurrects it). Reversible via `.../unmerge`. "
        "For a manual (cash) duplicate the manual account balance is reversed atomically. "
        "The other leg of a hidden row's transfer is freed, as when one row is hidden (#1775). "
        "Refused (422, #1574) when giving back a row's move would take a hand-kept loan above "
        "zero. The surviving transaction takes over a hidden row's receipts, and its counterparty "
        "label when it has none; nothing else of it changes."
    ),
)
async def merge_duplicate_transactions(
    body: MergeDuplicatesRequest,
    db: AsyncSession = Depends(get_db),
) -> dict[str, int | str]:
    """Soft-merge confirmed duplicates into a surviving row (server-side, atomic)."""
    hide_ids = [i for i in dict.fromkeys(body.hide_ids) if i and i != body.keep_id]
    if not hide_ids:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="No duplicate rows to merge (hide_ids empty or only the survivor).",
        )
    if len(hide_ids) > _MERGE_MAX_IDS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Too many hide_ids (max {_MERGE_MAX_IDS}).",
        )
    keep = await db.get(Transaction, body.keep_id)
    if keep is None:
        raise HTTPException(status_code=404, detail="Survivor transaction not found.")
    if keep.duplicate_of_id is not None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="The survivor is itself a merged duplicate; unmerge it first.",
        )

    merged = 0
    handed_over: list[str] = []
    for hid in hide_ids:
        row = await db.get(Transaction, hid)
        if row is None:
            raise HTTPException(status_code=404, detail=f"Transaction {hid} not found.")
        if row.duplicate_of_id is not None:
            continue  # already merged — idempotent
        if not body.override_amount_mismatch and (
            # In whole minor units, as the duplicate screen offers the pair (#1849).
            not within_duplicate_band_minor(row.amount_minor, keep.amount_minor, keep.currency)
            # The same figure in another currency is not the same money (#1344).
            or (row.currency or "").upper() != (keep.currency or "").upper()
        ):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=(
                    f"Transaction {hid}'s amount does not match the survivor's "
                    f"(diverges by more than {DUPLICATE_AMOUNT_TOLERANCE}); hiding it would "
                    "drop the difference from every money total. Pass "
                    "override_amount_mismatch=true to merge anyway."
                ),
            )
        # A HAND-KEPT LOAN NEVER ENDS IN CREDIT (#1574): a copy hidden gives back what it moved, a
        # typed debit's amount or a transfer the pass booked against a loan, and one that would
        # take a loan above zero refuses the merge.
        await _refuse_lifting_a_loan(db, row, sign=-1)
        if not await mark_hidden(db, row, keep.id):
            continue  # hidden by another request since it was read (#1994)
        # THE OTHER LEG IS FREED (#1775), as when one row is hidden (#1725): left linked, it
        # pointed at a hidden row, flagged and excluded.
        await _unlink_transfer_pair(db, row)
        await _reverse_manual_balance(db, row, sign=-1)
        # THE READER'S WORK STAYS IN SIGHT (#2825, TXN-5), as the repair hands it over (#1964): a
        # hidden copy's receipts go to the row that stays, and its name for the counterparty when
        # the survivor has none. Putting the copy back leaves them there, on the same booking.
        if row.counterparty_label and not keep.counterparty_label:
            keep.counterparty_label = row.counterparty_label
        handed_over.append(row.id)
        merged += 1
    if handed_over:
        held = select(TransactionAttachment).where(TransactionAttachment.transaction_id.in_(handed_over))
        for receipt in (await db.execute(held)).scalars().all():
            receipt.transaction = keep

    _invalidate_duplicate_cache()
    await db.commit()
    return {"merged": merged, "keep_id": keep.id}


@router.post(
    "/duplicate-suspects/unmerge",
    response_model=dict[str, int],
    summary="Undo a duplicate merge (restore)",
    description=(
        "Clears `duplicate_of_id` on each id, unhiding the row and — for a manual (cash) "
        "transaction — restoring the manual account balance atomically. The recovery path for "
        "a mistaken merge; pass ids from `GET /transactions?merged_only=true`. Takes a whole "
        "group in one call, up to ten thousand ids (#1597)."
    ),
)
async def unmerge_duplicate_transactions(
    body: UnmergeDuplicatesRequest,
    db: AsyncSession = Depends(get_db),
) -> dict[str, int]:
    """Restore soft-merged duplicates (server-side, atomic)."""
    ids = [i for i in dict.fromkeys(body.ids) if i]
    if not ids:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="No ids to restore."
        )
    if len(ids) > _GROUP_MAX_IDS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Too many ids (max {_GROUP_MAX_IDS}).",
        )
    rows = await _load_rows(db, ids)
    restored = 0
    for tid in ids:
        row = rows.get(tid)
        if row is None:
            raise HTTPException(status_code=404, detail=f"Transaction {tid} not found.")
        if row.duplicate_of_id is None:
            continue  # not merged — idempotent
        # A HAND-KEPT LOAN NEVER ENDS IN CREDIT (#1574): a row put back makes its move again, and
        # one that would take a loan above zero refuses the whole call, as a merge does. The Hidden
        # tab's put-back, the Undo after a hide or a merge, a group put back and the import panel's
        # Undo of an undo all come through here.
        await _refuse_lifting_a_loan(db, row, sign=1)
        if not await mark_hidden(db, row, None):
            continue  # put back by another request since it was read (#1994)
        await _reverse_manual_balance(db, row, sign=1)
        restored += 1

    _invalidate_duplicate_cache()
    await db.commit()
    return {"restored": restored}


@router.post(
    "/duplicate-suspects/hide-again",
    response_model=dict[str, int],
    summary="Hide a group put back again, each row the way it was",
    description=(
        "The Undo of the Hidden tab's group put back (#1546), in one call (#1597). Each row goes "
        "back behind the row it stood behind, as `.../merge` hides it, or on its own when it was "
        "its own survivor, as `POST /{transaction_id}/hide` hides it; a manual (cash) row gives "
        "its account the amount back either way, and the other leg of a transfer is freed (#1775). "
        "A row whose survivor is gone or hidden since, or "
        "whose amount or currency is outside the duplicate band, stays visible and is counted as "
        "`left`: the safe side. A row already hidden, or not found, is left as it is. Up to ten "
        "thousand rows per call."
    ),
)
async def hide_rows_again(
    body: HideAgainRequest,
    db: AsyncSession = Depends(get_db),
) -> dict[str, int]:
    """Hide each row of a group put back again, the way it was (#1546, #1597)."""
    wanted = {row.id: row.duplicate_of_id for row in body.rows if row.id and row.duplicate_of_id}
    if not wanted:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="No rows to hide."
        )
    if len(wanted) > _GROUP_MAX_IDS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Too many rows (max {_GROUP_MAX_IDS}).",
        )
    rows = await _load_rows(db, list(dict.fromkeys([*wanted, *wanted.values()])))
    hidden = 0
    left = 0
    # A row that stood behind another goes back first: its survivor may be in this group as a row
    # hidden on its own, and hidden first it would refuse the rows that stood behind it.
    for tid, survivor_id in sorted(wanted.items(), key=lambda item: item[0] == item[1]):
        row = rows.get(tid)
        if row is None or row.duplicate_of_id is not None:
            continue  # gone, or hidden already — idempotent
        if survivor_id != tid:
            keep = rows.get(survivor_id)
            if (
                keep is None
                or keep.duplicate_of_id is not None
                or not within_duplicate_band_minor(row.amount_minor, keep.amount_minor, keep.currency)
                # The same figure in another currency is not the same money, as at the merge.
                or (row.currency or "").upper() != (keep.currency or "").upper()
            ):
                left += 1
                continue
        # A HAND-KEPT LOAN NEVER ENDS IN CREDIT (#1574): a row whose hiding would take one above
        # zero stays visible too, counted with the rows its survivor cannot take back.
        if await would_lift_a_loan_into_credit(db, row, sign=-1):
            left += 1
            continue
        if not await mark_hidden(db, row, survivor_id):
            continue  # hidden by another request since it was read (#1994)
        # THE OTHER LEG IS FREED (#1775), as hiding and merging free it: a row hidden before #1725
        # comes back still linked, and a row put back can be linked again before this Undo.
        await _unlink_transfer_pair(db, row)
        await _reverse_manual_balance(db, row, sign=-1)
        hidden += 1
    if hidden:
        _invalidate_duplicate_cache()
    await db.commit()
    return {"hidden": hidden, "left": left}


@router.post(
    "/{transaction_id}/hide",
    response_model=dict[str, int],
    summary="Hide one row, reversibly",
    description=(
        "Hides a row the way a merged duplicate is hidden (ADR-0013, #1234): `duplicate_of_id` is "
        "set — to the row's OWN id, because there is no survivor — so every listing, figure, "
        "detection and sync skips it, and `POST /duplicate-suspects/unmerge` brings it back "
        "unchanged. A manual (cash) row gives its account the amount back, as a merge does. "
        "The other leg of a transfer is freed, as when the flag is lowered (#1725). "
        "Refused (422, #1574) when giving back the row's move would take a hand-kept loan above "
        "zero. Never deletes. Idempotent: a row already hidden or merged answers `hidden: 0`."
    ),
    responses={404: {"description": "Transaction not found"}},
)
async def hide_transaction(transaction_id: str, db: AsyncSession = Depends(get_db)) -> dict[str, int]:
    """Soft-hide one row: itself as its own survivor (#1234)."""
    row = await db.get(Transaction, transaction_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Transaction not found")
    if row.duplicate_of_id is not None:
        return {"hidden": 0}
    # A HAND-KEPT LOAN NEVER ENDS IN CREDIT (#1574, the owner's decision of 27 September 2026):
    # hiding gives back what the row moved, a debit typed on the loan or a transfer the pass
    # booked against it, and a row whose hiding would take a loan above zero is refused, as a
    # typed credit is, before anything is written.
    await _refuse_lifting_a_loan(db, row, sign=-1)
    # ONE REQUEST HIDES IT (#1994): another that read it visible too changes nothing.
    if not await mark_hidden(db, row, row.id):
        return {"hidden": 0}
    # THE OTHER LEG IS FREED (#1725): left linked, it pointed at a hidden row, flagged and excluded.
    await _unlink_transfer_pair(db, row)
    await _reverse_manual_balance(db, row, sign=-1)
    _invalidate_duplicate_cache()
    await db.commit()
    return {"hidden": 1}


@router.post(
    "/import/runs/{run_id}/undo",
    response_model=ImportUndoResult,
    summary="Undo a statement import, reversibly",
    description=(
        "Hides every row the run wrote that the reader has not worked on since — the way one row "
        "is hidden, each its own survivor (ADR-0013, #1041) — and leaves the rest in place, "
        "counted: a row with a category set by hand, a note, tags, a split, a receipt or a lock is "
        "kept and reported as `kept_edited`, never silently removed. A row a duplicate is hidden "
        "behind (a later sync or import marked its copy so) is kept too, as `kept_linked` "
        "(#1577): hiding it would hide that booking. Each row is hidden as one row is: the other "
        "leg of a transfer is freed, and the undo is refused (422, #1574) when giving back a row's "
        "move would take a hand-kept loan above zero (#1725). Nothing is deleted; "
        "`POST /duplicate-suspects/unmerge` with `hidden_ids` puts the rows back. Idempotent: rows "
        "already hidden are counted as such."
    ),
    responses={404: {"description": "Import run not found"}},
)
async def undo_import_run(run_id: str, db: AsyncSession = Depends(get_db)) -> ImportUndoResult:
    """Hide the run's untouched rows; keep and count the ones the reader touched (#1041)."""
    run = await db.get(ImportRun, run_id)
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Import run not found")
    plan = await plan_undo(db, run_id)
    hidden_ids: list[str] = []
    for row in plan.hide:
        # THE STEPS OF `hide_transaction`, ROW BY ROW (#1725): the loan is asked first, on the
        # balances the rows before this one moved, and a link the matcher made is freed on both
        # legs. A refusal leaves the whole undo unwritten.
        await _refuse_lifting_a_loan(db, row, sign=-1)
        if not await mark_hidden(db, row, row.id):
            plan.already_hidden += 1
            continue
        await _unlink_transfer_pair(db, row)
        await _reverse_manual_balance(db, row, sign=-1)
        hidden_ids.append(row.id)
    if hidden_ids:
        _invalidate_duplicate_cache()
        run.undone_at = now_utc()
    await db.commit()
    return ImportUndoResult(
        run_id=run_id,
        row_count=plan.total,
        hidden=len(hidden_ids),
        kept_edited=plan.kept_edited,
        kept_linked=plan.kept_linked,
        already_hidden=plan.already_hidden,
        hidden_ids=hidden_ids,
    )


@router.get(
    "/suggest",
    response_model=dict[str, list[str]],
    summary="Autocomplete suggestions",
    description="Searches unique values in `counterparty_name`, `description` and `counterparty_iban` for autocomplete. Minimum 2, maximum 100 characters.",
)
async def suggest_transactions(
    q: str = Query(..., min_length=2, max_length=100),
    limit: int = Query(default=12, ge=1, le=50),
    db: AsyncSession = Depends(get_db),
) -> dict[str, list[str]]:
    """Autocomplete from counterparty name, description and IBAN values, folded as the search folds (#2115)."""
    term = f"%{_escape_ilike(unicode_fold(q))}%"
    candidates: list[str] = []
    seen: set[str] = set()

    fields = [
        Transaction.counterparty_name,
        Transaction.description,
        Transaction.counterparty_iban,
    ]

    per_field_limit = max(4, limit)
    for field in fields:
        rows = await db.execute(
            select(distinct(field))
            .where(field.isnot(None), func.unicode_lower(field).like(term, escape="\\"))
            .limit(per_field_limit)
        )
        for (value,) in rows.all():
            if not value or value in seen:
                continue
            seen.add(value)
            candidates.append(value)
            if len(candidates) >= limit:
                return {"suggestions": candidates}

    return {"suggestions": candidates}


@router.get(
    "/{transaction_id}/categorization-explain",
    response_model=DecisionExplainResponse,
    summary="Explain categorization decision",
    description="Returns the latest categorization stage trace for one transaction.",
    responses={404: {"description": "Transaction or decision trace not found"}},
)
async def get_transaction_categorization_explain(
    transaction_id: str,
    db: AsyncSession = Depends(get_db),
) -> DecisionExplainResponse:
    """Return the latest categorisation decision trace for a single transaction."""
    txn = await db.get(Transaction, transaction_id)
    if txn is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Transaction not found")

    decision = await latest_decision_for_transaction(db, transaction_id)
    if decision is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No categorization explanation available for this transaction",
        )

    policy_label = await db.scalar(
        select(CategorizationPolicyVersion.version_label)
        .where(CategorizationPolicyVersion.id == decision.policy_version_id)
        .limit(1)
    )
    explanation = decision.explanation_json or {}
    trace = explanation.get("stage_trace") if isinstance(explanation, dict) else []
    if not isinstance(trace, list):
        trace = []

    return DecisionExplainResponse(
        transaction_id=transaction_id,
        selected_stage=decision.stage_name,
        category_id=decision.chosen_category_id,
        confidence=decision.confidence,
        policy_version_id=decision.policy_version_id,
        policy_version_label=policy_label,
        decided_at=decision.decided_at,
        stage_trace=trace,
    )


@router.get(
    "/{transaction_id}/subscription-profile",
    response_model=TransactionSubscriptionProfileRead,
    summary="Get subscription profile for one transaction",
    description=(
        "Returns the derived recurring-key (IBAN/name) for this transaction and the "
        "persisted subscription metadata (if any)."
    ),
    responses={404: {"description": "Transaction not found"}},
)
async def get_transaction_subscription_profile(
    transaction_id: str,
    db: AsyncSession = Depends(get_db),
) -> TransactionSubscriptionProfileRead:
    """Return the derived recurring key and persisted subscription metadata for a transaction."""
    txn = await db.get(Transaction, transaction_id)
    if txn is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Transaction not found")

    key = recurring_key(txn.counterparty_iban, txn.counterparty_name)
    profile = await db.get(SubscriptionProfile, key) if key else None
    return _serialize_transaction_subscription_profile(
        transaction_id=transaction_id,
        txn=txn,
        key=key,
        profile=profile,
    )


@router.put(
    "/{transaction_id}/subscription-profile",
    response_model=TransactionSubscriptionProfileRead,
    summary="Create or update subscription profile for one transaction",
    responses={404: {"description": "Transaction not found"}},
)
async def upsert_transaction_subscription_profile(
    transaction_id: str,
    body: TransactionSubscriptionProfileUpsert,
    db: AsyncSession = Depends(get_db),
) -> TransactionSubscriptionProfileRead:
    """Create or update the persisted subscription profile for a transaction's counterparty key."""
    txn = await db.get(Transaction, transaction_id)
    if txn is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Transaction not found")

    key = recurring_key(txn.counterparty_iban, txn.counterparty_name)
    if key is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="No usable counterparty key found for this transaction.",
        )

    row = await db.get(SubscriptionProfile, key)
    sent = body.model_fields_set
    start_date = body.start_date if row is None or "start_date" in sent else row.start_date
    cycle = body.billing_cycle if row is None or "billing_cycle" in sent else row.billing_cycle
    if start_date is not None and body.contract_end_date is not None and start_date > body.contract_end_date:
        raise HTTPException(status_code=422, detail="start_date must be <= contract_end_date")
    if row is None:
        row = SubscriptionProfile(
            key_kind=key[0],
            key_value=key[1],
            start_date=start_date,
            contract_end_date=body.contract_end_date,
            notice_period_days=body.notice_period_days,
            billing_cycle=cycle,
            billing_cycle_by_reader=(
                cycle is not None if body.billing_cycle_by_reader is None else body.billing_cycle_by_reader
            ),
            status=body.status,
        )
        db.add(row)
    else:
        status_before, stamp = row.status, row.updated_at
        row.start_date = start_date
        row.contract_end_date = body.contract_end_date
        row.notice_period_days = body.notice_period_days
        row.billing_cycle_by_reader = (
            row.billing_cycle_by_reader or row.billing_cycle != cycle
            if body.billing_cycle_by_reader is None
            else body.billing_cycle_by_reader
        )
        row.billing_cycle = cycle
        row.status = body.status
        # The day a bill was stopped stays the day it was stopped (#2825, TIME-3).
        keep_the_stop_stamp(row, status_before=status_before, stamp=stamp)

    await db.commit()
    await db.refresh(row)
    return _serialize_transaction_subscription_profile(
        transaction_id=transaction_id,
        txn=txn,
        key=key,
        profile=row,
    )


@router.delete(
    "/{transaction_id}/subscription-profile",
    status_code=204,
    summary="Delete subscription profile metadata for one transaction",
    responses={404: {"description": "Transaction not found"}},
)
async def delete_transaction_subscription_profile(
    transaction_id: str,
    db: AsyncSession = Depends(get_db),
) -> None:
    """Delete the persisted subscription profile metadata for a transaction's counterparty key."""
    txn = await db.get(Transaction, transaction_id)
    if txn is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Transaction not found")

    key = recurring_key(txn.counterparty_iban, txn.counterparty_name)
    if key is None:
        return

    row = await db.get(SubscriptionProfile, key)
    if row is not None:
        await db.delete(row)
        await db.commit()


async def _validate_splits(
    db: AsyncSession,
    splits: list[TransactionSplit] | list[TransactionSplitRead],
    parent: Money,
    *,
    kept: set[str],
) -> None:
    """Validate a split set reconciles to the parent transaction (M1): each part non-zero and of
    the parent's sign, the parts adding up to its amount exactly in minor units (#1849), and every
    ``category_id`` a real category but ``cat_internal``, an archived one only where a stored part
    holds it (`kept`, #2148); HTTP 422 otherwise. A typed part is on the parent's grid already
    (`refuse_off_grid`); a stored one is read once."""
    total = from_minor(0, parent.currency)
    for part in splits:
        amount = exact_figures.read(part.amount, parent.currency)
        if amount is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Split amounts must sum to the transaction amount.",
            )
        if not to_minor(amount):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Split amounts must be non-zero.",
            )
        if to_minor(parent) and (to_minor(amount) > 0) != (to_minor(parent) > 0):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Each split part must have the same sign as the transaction.",
            )
        total += amount
    if total != parent:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Split amounts must sum to the transaction amount.",
        )
    split_cat_ids = {part.category_id for part in splits}
    if _CAT_INTERNAL in split_cat_ids:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                "cat_internal is the transfer matcher's conclusion, not a destination; "
                "a split part cannot be filed there."
            ),
        )
    known = dict(
        (await db.execute(select(Category.id, Category.is_archived).where(Category.id.in_(split_cat_ids))))
        .tuples()
        .all()
    )
    if split_cat_ids - known.keys():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Split references unknown category id(s).",
        )
    archived = sorted(cid for cid, is_archived in known.items() if is_archived and cid not in kept)
    if archived:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Category {archived[0]!r} is archived; no split part can be filed under it.",
        )


async def put_copies_back(
    db: AsyncSession,
    survivor_ids: list[str] | Select[tuple[str]],
    *,
    deleting: Iterable[Transaction] = (),
    gone: str | None = None,
) -> None:
    """Copies merged into rows about to be deleted come back as `unmerge` puts them back (#2270):
    with the move they gave back when they were hidden, so a pot matches its rows again, and refused
    (422, #1574) where that would take a hand-kept loan above zero. The foreign key's `SET NULL`
    put them on screen without the move. With its survivor gone a copy is the booking that is left,
    and a row whose survivor is gone stays visible, the safe side, as `hide-again` keeps it.
    `survivor_ids` is a list or a select of ids (a whole account's rows, without a bound on their
    count); a copy among them goes with them.

    ONE LOAN CHECK FOR THE WHOLE DELETE (#2757), asked before anything moves: the copies coming
    back, and `deleting`, the visible rows giving their amounts back, are read together, so a copy that
    takes back what the deleted row gives a loan leaves a delete that changes nothing allowed, and
    the one that does raise a loan above zero is still refused. `gone`, the account a force-delete
    takes away, is read by no one after it, so a move put back on it refuses nothing.
    """
    copies = (
        await db.execute(
            select(Transaction).where(
                Transaction.duplicate_of_id.in_(survivor_ids), Transaction.id.not_in(survivor_ids)
            )
        )
    ).scalars().all()
    # A HIDDEN ROW GAVE ITS AMOUNT BACK WHEN IT WAS HIDDEN (#1340), so it gives nothing back here.
    taken = [row for row in deleting if row.duplicate_of_id is None]
    steps = [(row, 1) for row in copies] + [(row, -1) for row in taken]
    if await steps_would_lift_a_loan(db, steps, gone=gone):
        raise _loan_in_credit_refusal()
    # THE RECEIPTS GO TO THE BOOKING THAT IS LEFT (#2825, TXN-5): a merge hands a copy's receipts
    # to the row that stays, so a survivor deleted would take them with it; they go to the copy
    # that comes back in its place (the first by id), read before the copies are put back.
    # Through the relationship, as the repair hands them over: the survivor's own collection would
    # otherwise still hold them when its delete cascades.
    heir: dict[str, Transaction] = {}
    for row in sorted(copies, key=lambda copy: copy.id):
        if row.duplicate_of_id is not None:
            heir.setdefault(row.duplicate_of_id, row)
    if heir:
        held = select(TransactionAttachment).where(TransactionAttachment.transaction_id.in_(list(heir)))
        for receipt in (await db.execute(held)).scalars().all():
            receipt.transaction = heir[str(receipt.transaction_id)]
    # The row is hidden first, so of two requests at once (a second delete, a hide) only one gives
    # the amount back (#1994).
    for row in taken:
        if await mark_hidden(db, row, row.id):
            await _reverse_manual_balance(db, row, sign=-1)
    for row in copies:
        if await mark_hidden(db, row, None):
            await _reverse_manual_balance(db, row, sign=1)


async def _unlink_transfer_pair(db: AsyncSession, txn: Transaction, *, was_manual: bool | None = None) -> None:
    """The partner of a leg the reader just said is NOT a transfer is freed with it (#1019): left
    flagged and linked, the matcher skipped it, cashflow excluded it while it counted the row, and
    reconciliation counted it as paired. The matcher will not pair the two again: the row carries
    the refusal. A partner the reader marked by hand keeps its mark and loses only the link, unless
    the link was the reader's own pick (#1982): `was_manual`, whether `txn` was the reader's before
    the step, read off the row unless the caller changed it already.
    """
    partner_id = txn.matched_transfer_id
    txn.matched_transfer_id = None
    if not partner_id:
        return
    partner = await db.get(Transaction, partner_id)
    if partner is None:
        return
    partner.matched_transfer_id = None
    if partner.is_manual_override and not (txn.is_manual_override if was_manual is None else was_manual):
        return
    partner.is_internal_transfer = False
    if partner.category_id == _CAT_INTERNAL:
        partner.category_id = _CAT_UNCATEGORIZED
    if partner.is_manual_override and partner.category_id == _CAT_UNCATEGORIZED:
        # A LEG THE READER'S OWN PICK LOCKED IS HANDED BACK TO THE ENGINE, on every path that frees
        # it (#1586). Only a new pick did this; the flag coming off the other leg left it locked in
        # Uncategorized, a question nobody asked, because the question screen passes over the
        # reader's own rows. AND THE ENGINE DECIDES IT AGAIN, THROUGH THE CUT (#1354), as "back to
        # automatic" does: this used to restore the remembered default, and on a row filed before
        # the cut that default is a guess the cut would have held back as a question.
        from app.services.categorization import apply_categorization

        partner.is_manual_override = False
        partner.is_locked_by_user = False
        partner.category_id = None
        await apply_categorization(db, [partner])


@router.post(
    "/{transaction_id}/transfer-partner",
    response_model=TransactionRead,
    summary="Link two rows as one internal transfer",
    description=(
        "The reader names the other leg of a transfer the matcher missed (#1075): both rows are "
        "flagged internal, filed under `cat_internal`, each names the other, and both are locked "
        "against the categorisation engine like any override. The partner must be on another "
        "account, carry the same amount the other way in the same currency, and not be hidden as "
        "a duplicate (422 otherwise). A leg either row was paired with before is freed the way "
        "lowering the flag frees it. `GET /transactions/{id}/transfer-candidates` lists the rows "
        "that qualify."
    ),
    responses={
        404: {"description": "Transaction or partner not found"},
        422: {"description": "The two rows cannot be one transfer"},
    },
)
async def link_transfer_partner(
    transaction_id: str,
    body: TransferPartnerLink,
    db: AsyncSession = Depends(get_db),
) -> TransactionRead:
    """The reader's pick outranks the matcher's guess: two rows, one transfer (#1075)."""
    txn = await db.get(Transaction, transaction_id)
    if txn is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Transaction not found")
    partner = await db.get(Transaction, body.partner_id)
    if partner is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Partner transaction not found")
    if partner.id == txn.id or partner.account_id == txn.account_id:
        refusal: str | None = "A transfer's two legs are two rows on two accounts."
    elif (
        partner.currency != txn.currency
        or txn.amount_minor is None
        or partner.amount_minor != -txn.amount_minor
    ):
        refusal = "The other leg carries the same amount the other way, in the same currency."
    elif txn.duplicate_of_id or partner.duplicate_of_id:
        refusal = "A row hidden as a duplicate cannot be a leg of a transfer."
    else:
        refusal = None
    if refusal:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=refusal)

    # A POT THE ONE-SIDED PASS MOVED BY EITHER ROW GETS THE MOVE BACK (#2273) when the other leg
    # holds the money itself: a row on an account whose balance the bank states, or a row the
    # reader typed on a hand-kept one, which moved that balance. The pot then counted it twice. A
    # statement row imported onto a hand-kept account moves no balance, so there the pot's move is
    # the only place the money arrived, and it stays. As lowering the flag gives it back (#1609):
    # once, converted as the pass made it, nothing from before the balance the reader last stated,
    # never a hand-kept loan into credit; with no rate to convert it the pot keeps the move and the
    # row its record of it.
    giving_back: list[Transaction] = []
    for row, other in ((txn, partner), (partner, txn)):
        if not row.moved_manual_account_id:
            continue
        other_account = await db.get(Account, other.account_id)
        if other_account is None or (other_account.is_manual and not other.id.startswith("manual_")):
            continue
        if await would_lift_a_loan_into_credit(db, row, sign=-1, pot_only=True):
            raise _loan_in_credit_refusal()
        giving_back.append(row)
    for row in giving_back:
        if await _reverse_pot_move(db, row, sign=-1):
            row.moved_manual_account_id = None
            row.moved_manual_minor_units = None

    # A LEG EITHER ROW HAD BEFORE IS FREED (#1019's rule), and a leg the reader's own earlier pick
    # locked is handed back to the engine rather than left locked and uncategorised — both in
    # `_unlink_transfer_pair`, which lowering the flag goes through too (#1586).
    for row in (txn, partner):
        if row.matched_transfer_id in (None, txn.id, partner.id):
            continue
        await _unlink_transfer_pair(db, row)

    category_changed = False
    for row in (txn, partner):
        previous_category_id = row.category_id
        if row.default_category_id is None and not row.is_manual_override:
            row.default_category_id = previous_category_id
        row.is_manual_override = True
        row.is_locked_by_user = True
        row.is_internal_transfer = True
        row.category_id = _CAT_INTERNAL
        if previous_category_id != _CAT_INTERNAL:
            category_changed = True
            await record_feedback(
                db,
                transaction_id=row.id,
                previous_category_id=previous_category_id,
                corrected_category_id=_CAT_INTERNAL,
                feedback_source="user_override",
            )
    txn.matched_transfer_id = partner.id
    partner.matched_transfer_id = txn.id

    await db.commit()
    await db.refresh(txn)
    if category_changed:
        from app.services.recurring_expenses import invalidate_recurring_cache

        invalidate_recurring_cache()
    return txn  # type: ignore[return-value]


@router.patch(
    "/{transaction_id}",
    response_model=TransactionRead,
    summary="Update transaction",
    description=(
        "Sets category, internal-transfer flag, notes, tags or splits. "
        "Category and internal-flag changes set `is_manual_override=true` and `is_locked_by_user=true` so the categorisation engine skips the transaction; "
        "lowering only the flag leaves the lock off, so the question screen asks the row's category (#1742). "
        "Notes/tags/splits do not set the override flag. "
        "On a row typed by hand (a `manual_` id on a manual account) `amount`, `booking_date`, "
        "`account_id`, `counterparty_name` and `description` may change too, and the account "
        "balance the entry moved follows; on a synced or imported row those five are refused (422). "
        "`cat_internal` is refused as a `category_id` and as a split part's: the flag is the "
        "transfer matcher's conclusion, so use `is_internal_transfer` -- which sets the category "
        "itself. Filing a row under any other category clears the flag."
    ),
    responses={
        404: {"description": "Transaction not found"},
        422: {
            "description": (
                "Validation error, `cat_internal` requested as a category destination, or an archived "
                "category the row does not carry already."
            ),
            "content": {"application/json": {"schema": {"$ref": "#/components/schemas/HTTPValidationError"}}},
        },
    },
)
async def patch_transaction(
    transaction_id: str,
    body: TransactionUpdate,
    db: AsyncSession = Depends(get_db),
) -> TransactionRead:
    """Update a transaction's category, internal-transfer flag, notes, tags, splits or recurring override."""
    txn = await db.get(Transaction, transaction_id)
    if txn is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Transaction not found")

    # A HAND-TYPED ROW MAY BE RE-TYPED, A BANK ROW MAY NOT (#1066): the five fields are refused on a
    # synced or imported row and applied, balance following, on a manual one.
    retyped = any(field in body.model_fields_set for field in _MANUAL_ONLY_FIELDS)
    if retyped:
        await _retype_manual_row(db, txn, body)

    manual_override_applied = False
    reset_applied = False
    previous_category_id = txn.category_id
    was_internal_transfer = txn.is_internal_transfer
    was_manual = txn.is_manual_override
    new_category_id = txn.category_id
    new_is_internal_transfer = txn.is_internal_transfer

    if body.reset_to_default and txn.is_manual_override:
        # Hand the row back to the engine AND undo the learning the override promoted, so the
        # reset is permanent: a single override writes a CategoryMemory entry and a 'user'
        # merchant alias for the counterparty, which would otherwise re-apply the overridden
        # category on the next recategorize. Note: categorization_source / _confidence are
        # never cleared on override, so the row keeps its original "auto-categorised" cue.
        from app.services.category_memory import forget_keys
        from app.services.merchant_lookup import forget_merchant_alias

        reset_applied = True
        txn.is_manual_override = False
        txn.is_locked_by_user = False
        await forget_keys(db, txn.counterparty_iban, txn.counterparty_name, txn.description)

        # The override's 'user' merchant aliases go — unconditionally, which is what makes the
        # reset permanent (the dictionary stage would otherwise re-apply the overridden category,
        # and an IBAN alias that has since become shared is cleared too).
        #
        # AND THEN THE ENGINE DECIDES, THROUGH THE CUT (#1354), whether or not the row remembers a
        # default: re-learning it as a `user` alias would launder a guess from before the cut into
        # "the reader taught this". A guess outside the cut waits as a question. (A
        # curated alias an override had overwritten in place is re-seeded by the curated seed at
        # the next start.)
        await forget_merchant_alias(db, txn.counterparty_iban, txn.counterparty_name, txn.description)
        from app.services.categorization import apply_categorization

        txn.is_internal_transfer = False
        txn.category_id = None
        await apply_categorization(db, [txn])

        # THE UNDO OF THE RULE (R8, 22 September 2026). The correction re-filed this counterparty's
        # other rows through the memory; now that the memory has forgotten it, those rows are
        # re-filed without it — after what the reader's OTHER hand-filed rows of the counterparty
        # still say has been rebuilt, so undoing one correction never undoes the rest.
        from app.services.correction_propagation import propagate_unlearning

        await propagate_unlearning(db, txn)

        new_category_id = txn.category_id
    elif body.category_id is not None:
        # THE FLAG IS A CONCLUSION, NOT A DESTINATION — issue #357. Writing `cat_internal` as a
        # category used to raise `is_internal_transfer` here, and the bulk endpoint never did the
        # same, so the two writers left different rows for the same request: one excluded from
        # every spend aggregate, one counted. Both now refuse the system bucket, and the flag has
        # exactly two ways in — the transfer matcher, and the explicit field below.
        if body.category_id == _CAT_INTERNAL:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=(
                    "cat_internal is the transfer matcher's conclusion, not a destination; "
                    "set is_internal_transfer instead."
                ),
            )
        # An unknown id fails the FK inside record_feedback's savepoint, a 500 at the commit, so it
        # is refused here, like reset_to_default does; an archived one gets no new row (#1968, #2115).
        category = await db.get(Category, body.category_id)
        if category is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Category not found."
            )
        if category.is_archived and body.category_id != txn.category_id:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Category {body.category_id!r} is archived; no row can be filed under it.",
            )
        manual_override_applied = True
        new_category_id = body.category_id
        # Filing a row under any real category is the reader overruling the matcher, so the flag
        # comes DOWN with it. That half was load-bearing and stays; only the raise is gone.
        new_is_internal_transfer = False

    if not reset_applied and body.is_internal_transfer is not None:
        manual_override_applied = True
        new_is_internal_transfer = body.is_internal_transfer
        if body.is_internal_transfer:
            new_category_id = _CAT_INTERNAL
        elif body.category_id is None and new_category_id == _CAT_INTERNAL:
            # If only the internal flag is toggled off, fall back to
            # Uncategorized instead of a stale internal category.
            new_category_id = _CAT_UNCATEGORIZED

    # Annotations (F8): notes, tags and splits. These do not touch the
    # categorization engine, so they do not set manual-override.
    if body.notes is not None:
        txn.notes = body.notes.strip() or None
    if body.tags is not None:
        cleaned = [t.strip() for t in body.tags if t and t.strip()]
        txn.tags = cleaned or None
    if body.splits is not None:
        if body.splits:
            # Each part on the grid of the row's currency (#1870), before the parts are added up.
            for part in body.splits:
                refuse_off_grid(part.amount, txn.currency)
            kept = {str(p.get("category_id")) for p in txn.splits or [] if isinstance(p, dict)}
            await _validate_splits(db, body.splits, _row_amount(txn), kept=kept)
            txn.splits = [s.model_dump(mode="json", exclude_none=True) for s in body.splits]
        else:
            txn.splits = None
    if "is_recurring_override" in body.model_fields_set:
        txn.is_recurring_override = body.is_recurring_override
    # LEFT OUT OF THE TOTALS, OR COUNTED AGAIN (#604, F13). A fact about the booking, not about its
    # category: it sets no override and teaches the engine nothing, like a note.
    if body.excluded_from_reports is not None:
        txn.excluded_from_reports = body.excluded_from_reports
    # The reader's own name for the counterparty (#1234): display only, so no override either.
    if "counterparty_label" in body.model_fields_set:
        txn.counterparty_label = (body.counterparty_label or "").strip() or None

    if manual_override_applied:
        # Capture the engine's value as the default before the first override so it stays
        # reversible (the engine also records this; this is a robustness fallback).
        if txn.default_category_id is None and not txn.is_manual_override:
            txn.default_category_id = previous_category_id
        txn.is_manual_override = True
        # ONLY THE FLAG CAME DOWN (#1742): the reader said what the row is not, not what it is. The
        # override stays, because it is the refusal the transfer matcher reads (manual and not
        # internal); handed back to the engine, the next pass paired the row again. The lock does
        # not: the category is not the reader's, so the question screen asks it
        # (`questions.waiting_conditions`), as it asks the counter-booking freed below.
        txn.is_locked_by_user = not (
            was_internal_transfer
            and body.is_internal_transfer is False
            and body.category_id is None
            and not reset_applied
        )
        txn.category_id = new_category_id
        txn.is_internal_transfer = new_is_internal_transfer
        txn.memory_declined = False

        await record_feedback(
            db,
            transaction_id=txn.id,
            previous_category_id=previous_category_id,
            corrected_category_id=new_category_id,
            feedback_source="user_override",
        )

    # Three paths lower the flag — the field itself, a real category, a reset whose remembered
    # default is not the transfer bucket — and all three used to leave the pair half-linked (#1019).
    if was_internal_transfer and not txn.is_internal_transfer:
        # A HAND-KEPT LOAN NEVER ENDS IN CREDIT (#1574, #1952): the amount the pot would get back
        # below is asked first, that half alone, as hiding asks both.
        if txn.duplicate_of_id is None and await would_lift_a_loan_into_credit(
            db, txn, sign=-1, pot_only=True
        ):
            raise _loan_in_credit_refusal()
        await _unlink_transfer_pair(db, txn, was_manual=was_manual)
        # AND A POT THE ONE-SIDED PASS MOVED GETS THE AMOUNT BACK, ONCE (#1609), and the column goes
        # too, so nothing moves the pot twice: the pot stops listing the row, a restore re-applies
        # nothing, and after "back to automatic" the pass moves it again only if it reads a
        # transfer again. Two rows give nothing back and only lose the column: a hidden one, which
        # gave the amount back when it was hidden (#1340), and one dated before the balance the
        # reader last stated, which that figure already holds (#626, read by `_reverse_pot_move`).
        # A move in another currency comes back converted, as the pass made it (#1574). With no
        # rate left to convert it the pot keeps the move, so the row keeps its record of it: the
        # pot still lists what it holds and the walks still take it off, rather than the pot
        # holding a move nothing names.
        if txn.moved_manual_account_id and (
            txn.duplicate_of_id is not None or await _reverse_pot_move(db, txn, sign=-1)
        ):
            txn.moved_manual_account_id = None

    await db.commit()
    await db.refresh(txn)
    # A 'duplicate-reviewed' tag, a re-typed row (#2148) or a transfer flag moved (#2167) moves the pairs.
    if retyped or "tags" in body.model_fields_set or txn.is_internal_transfer != was_internal_transfer:
        _invalidate_duplicate_cache()
    # The recurring detector caches its answer for ten minutes, so a new category clears it, and a
    # recurring mark (#2059) also rebuilds the rows' stored flags the panel's chips read; the cache
    # goes first, because `_refresh_flags` reads it.
    recurring_mark = "is_recurring_override" in body.model_fields_set
    if new_category_id != previous_category_id or recurring_mark:
        from app.services.recurring_expenses import invalidate_recurring_cache

        invalidate_recurring_cache()
    if recurring_mark:
        from app.services.recurring_expenses import _refresh_flags

        await _refresh_flags(db)
        await db.commit()
        await db.refresh(txn)
    return txn  # type: ignore[return-value]


@router.post(
    "/reset-manual-overrides",
    response_model=dict[str, int],
    summary="Reset manual categorisation overrides",
    description=(
        "Removes `is_manual_override` so the categorisation engine will re-apply on the next sync or re-match. "
        "Also clears `is_locked_by_user`. "
        "Provide `transaction_ids` for a selection, or `confirm=true` for all overrides. "
        f"Maximum {_RESET_MAX_IDS} IDs per call."
    ),
)
async def reset_manual_overrides(
    payload: ResetOverridesRequest | None = None,
    db: AsyncSession = Depends(get_db),
) -> dict[str, int]:
    """Item 9.2 — remove manual overrides so rules apply again.

    Body: optional ``transaction_ids`` to limit the reset to a selection.
    A reset without a selection affects **all** overrides and therefore requires
    an explicit ``confirm=true`` (item 6.2) to prevent accidental mass mutation.

    After a reset, ``POST /sync/rematch-all`` must be called to re-apply
    categorization and the transfer matcher.
    """
    from sqlalchemy import update

    body = payload or ResetOverridesRequest()
    ids = [item.strip() for item in (body.transaction_ids or []) if item.strip()]
    if len(ids) > _RESET_MAX_IDS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Too many transaction_ids (max {_RESET_MAX_IDS}).",
        )
    if not ids and not body.confirm:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                "Resetting all overrides requires confirm=true, "
                "or provide a non-empty transaction_ids selection."
            ),
        )

    stmt = (
        update(Transaction)
        .where(
            or_(
                Transaction.is_manual_override.is_(True),
                Transaction.is_locked_by_user.is_(True),
            )
        )
        .values(is_manual_override=False, is_locked_by_user=False)
    )
    if ids:
        stmt = stmt.where(Transaction.id.in_(ids))
    result = await db.execute(stmt)
    await db.commit()
    return {"reset": int(result.rowcount or 0)}


_BULK_RETRAIN_MIN_CORRECTIONS = 5  # a real cleanup session, not a one-off tweak
_BULK_RETRAIN_MIN_INTERVAL_S = 900  # debounce: at most ~once per 15 min from bulk actions


async def _retrain_after_bulk() -> None:
    """Background task: retrain the local ML model after a substantial bulk categorisation so the
    corrections feed the model promptly instead of waiting for the weekly job. Debounced via the
    model file mtime; best-effort (failures are swallowed)."""
    import time as _time

    from app.core.database import AsyncSessionLocal
    from app.services.categorization_ml import _cache, retrain_model

    try:
        model_path = _cache.model_path()
        if (
            model_path.exists()
            and (_time.time() - model_path.stat().st_mtime) < _BULK_RETRAIN_MIN_INTERVAL_S
        ):
            return  # retrained recently — debounce so many small bulks don't thrash the CPU
        async with AsyncSessionLocal() as session:
            await retrain_model(session)
    except Exception:
        logging.getLogger(__name__).warning(
            "post-bulk ML retrain failed (non-fatal).", exc_info=True
        )


@router.post(
    "/bulk-categorize",
    response_model=dict[str, int],
    summary="Bulk-categorise a selection of transactions",
    description=(
        "Assigns one category to many transactions at once (the selection bar, and each answer on the question screen). "
        "Each row is treated as a deliberate user categorisation: it is locked as a manual override. "
        "Whether its learning signals (merchant memory + user alias) are promoted is the caller's "
        "explicit choice via `remember` -- it is not a property of the action. Rows already flagged "
        "`is_internal_transfer` are skipped, and `cat_internal` is refused as a destination: the "
        "flag is the transfer matcher's conclusion, not a category anyone files a row under. "
        f"Maximum {_RESET_MAX_IDS} IDs per call."
    ),
    responses={
        404: {"description": "Unknown category, or one of the selected transactions is unknown."},
        # The description is widened, not replaced: declaring 422 here would otherwise drop
        # FastAPI's own body-validation schema off this operation.
        422: {
            "description": (
                "Validation error, `cat_internal` requested as a destination, or an archived category."
            ),
            "content": {"application/json": {"schema": {"$ref": "#/components/schemas/HTTPValidationError"}}},
        },
    },
)
async def bulk_categorize(
    body: BulkCategorizeRequest,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
) -> dict[str, int]:
    """Categorise many transactions to one category in a single call (a bulk action).

    Mirrors the single ``PATCH /transactions/{id}`` category path per row: lock as a manual
    override, and — when the caller asks for it — record ``bulk_action`` feedback so the engine
    learns the counterparty→category mapping. Skips internal transfers. Commits once.

    ``remember`` is the caller's, and it is required. This used to teach on every call, so no
    screen could file rows without teaching their counterparty. The question screen sends true;
    the selection bar sends false and asks nothing (#1313). A single transaction moved out of its
    counterparty is by definition an exception, and an exception may never become a rule.
    """
    ids = [item.strip() for item in body.transaction_ids if item.strip()]
    if not ids:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="transaction_ids must be a non-empty selection.",
        )
    if len(ids) > _RESET_MAX_IDS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Too many transaction_ids (max {_RESET_MAX_IDS}).",
        )
    category_id = body.category_id.strip()
    if not category_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="category_id is required.",
        )
    # Same refusal as the single-row PATCH, and BEFORE the existence check so both writers answer
    # the same question the same way whether or not the row exists (issue #357).
    if category_id == _CAT_INTERNAL:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                "cat_internal is the transfer matcher's conclusion, not a destination; "
                "set is_internal_transfer per transaction instead."
            ),
        )
    category = await db.get(Category, category_id)
    if category is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Category not found.")
    if category.is_archived:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Category {category_id!r} is archived; no row can be filed under it.",
        )

    txns = (
        (await db.execute(select(Transaction).where(Transaction.id.in_(ids)))).scalars().all()
    )
    # 404 on any unknown id — consistent with the sibling merge/unmerge/explain endpoints, and
    # atomic: reject before writing anything rather than silently dropping a stale selection.
    found_ids = {txn.id for txn in txns}
    missing = [i for i in ids if i not in found_ids]
    if missing:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Transaction {missing[0]} not found.",
        )

    # Internal transfers are governed by the transfer matcher, not manual categorisation.
    rows = [txn for txn in txns if not txn.is_internal_transfer]
    # A SPLIT ROW FILED ELSEWHERE FROM THE SELECTION IS FILED WHOLE (#2825, TXN-14): every figure
    # follows the parts, so a new category beside them moved none of the money while the list
    # showed it. Only when asked (`file_whole`), as the list's cell asks with `splits: []`.
    if body.file_whole:
        for txn in rows:
            if txn.splits and txn.category_id != category_id:
                txn.splits = None
    # ONE PASS FOR THE SELECTION (#1531): the override on every row and, when asked, what every row
    # that moved teaches, with what the rows share read once. The per-row loop lives in the service.
    previous = await record_feedback_bulk(db, rows, category_id, remember=body.remember)
    updated = len(rows)
    changed_any = any(before != category_id for before in previous)

    await db.commit()
    if changed_any:
        from app.services.recurring_expenses import invalidate_recurring_cache

        invalidate_recurring_cache()
    # A substantial cleanup session feeds the local ML model promptly (debounced), instead of
    # waiting for the weekly retrain job.
    if updated >= _BULK_RETRAIN_MIN_CORRECTIONS:
        background_tasks.add_task(_retrain_after_bulk)
    return {"updated": updated}


@router.post(
    "/bulk-tags",
    response_model=dict[str, int],
    summary="Add and remove tags on a selection of transactions",
    description=(
        "Attaches and detaches free-text tags on many transactions at once (the list's selection). "
        "Tags are annotations: they never touch the category, the override flag or the engine. "
        "Adding is idempotent and keeps each row's existing order; removing takes a tag off only "
        "where it stands. `updated` counts the rows whose tags actually changed. "
        f"Maximum {_RESET_MAX_IDS} IDs per call."
    ),
    responses={
        404: {"description": "One of the selected transactions is unknown."},
        422: {
            "description": "Validation error, or neither `add` nor `remove` names a tag.",
            "content": {"application/json": {"schema": {"$ref": "#/components/schemas/HTTPValidationError"}}},
        },
    },
)
async def bulk_tags(
    body: BulkTagsRequest,
    db: AsyncSession = Depends(get_db),
) -> dict[str, int]:
    """Add and remove tags on many transactions in one call (#1071, F49).

    Mirrors what ``PATCH /transactions/{id}`` does with ``tags`` — trimmed strings, ``None`` for an
    empty list — without ever touching the category side: tags are annotations (F8), so no override
    flag moves and nothing is taught. Atomic on the selection: an unknown id rejects the whole call
    before anything is written, as the sibling bulk route does. Commits once.
    """
    ids = [item.strip() for item in body.transaction_ids if item.strip()]
    if not ids:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="transaction_ids must be a non-empty selection.",
        )
    if len(ids) > _RESET_MAX_IDS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Too many transaction_ids (max {_RESET_MAX_IDS}).",
        )
    add = [tag.strip() for tag in body.add if tag and tag.strip()]
    remove = {tag.strip() for tag in body.remove if tag and tag.strip()}
    if not add and not remove:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Name at least one tag to add or remove.",
        )

    txns = (
        (await db.execute(select(Transaction).where(Transaction.id.in_(ids)))).scalars().all()
    )
    found_ids = {txn.id for txn in txns}
    missing = [i for i in ids if i not in found_ids]
    if missing:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Transaction {missing[0]} not found.",
        )

    updated = 0
    for txn in txns:
        before = [str(tag) for tag in (txn.tags or [])]
        kept = [tag for tag in before if tag not in remove]
        after = kept + [tag for tag in add if tag not in kept]
        if after != before:
            txn.tags = after or None
            updated += 1

    await db.commit()
    if updated:
        _invalidate_duplicate_cache()
    return {"updated": updated}




@router.post(
    "/manual",
    response_model=TransactionRead,
    status_code=status.HTTP_201_CREATED,
    summary="Add manual transaction",
    description=(
        "Creates a manual (cash) transaction on a manual account. `cat_internal` is refused as a "
        "`category_id` (422): a transfer is the `transfer` kind, which files it there itself."
    ),
)
async def create_manual_transaction(
    body: ManualTransactionCreate,
    db: AsyncSession = Depends(get_db),
) -> TransactionRead:
    """Create a manual (cash) transaction on a manual account and adjust its balance."""
    import uuid

    # Validate account exists and is manual
    account = await db.get(Account, body.account_id)
    if not account:
        raise HTTPException(status_code=404, detail="Account not found.")
    if not account.is_manual:
        raise HTTPException(
            status_code=400,
            detail="Manual transactions can only be created on manual accounts.",
        )
    if (refusal := _after_closing_day(account.closed_on, body.booking_date)) is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=refusal)
    if body.category_id == _CAT_INTERNAL:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                "cat_internal is the transfer matcher's conclusion, not a destination; "
                "use kind 'transfer' instead."
            ),
        )

    # THE KIND DECIDES THE SIGN (#1074, her F7): an income is money in, an expense money out,
    # whatever sign the reader typed; a transfer keeps the typed sign (out of this account is
    # negative) and carries the internal flag, so it is neither income nor spend anywhere the
    # ledger is summed. No kind — an older client — leaves the amount as typed.
    amount = body.signed_amount()
    # THE AMOUNT IS ON THE GRID OF THE ACCOUNT'S CURRENCY (#1870), the currency the row takes below.
    refuse_off_grid(amount, account.currency)
    # A HAND-KEPT LOAN NEVER ENDS IN CREDIT (#1574): a credit typed onto one that would take it
    # above zero is refused, before anything is written.
    balance = _held(account) + Money(amount, twin_code(account.currency))
    _refuse_a_loan_in_credit(account, balance)
    # NO CATEGORY IS NOT A CHOICE (#1388, the owner's answer of 24 September 2026): only a picked
    # category or the transfer kind makes a row the reader's own; without either it goes through
    # the engine below like every other row, unlocked, and the transfer matcher reads it too.
    readers_own = body.kind == "transfer" or bool(body.category_id)
    txn = Transaction(
        id=f"manual_{uuid.uuid4().hex[:16]}",
        account_id=body.account_id,
        booking_date=body.booking_date,
        value_date=body.booking_date,
        amount=to_float_for_unconverted(amount),
        # The account's own currency: `ManualTransactionCreate` has none, so the amount is "an
        # amount in this account", the figure the balance below moves by.
        currency=account.currency,
        description=body.description,
        counterparty_name=body.counterparty_name,
        # A transfer is filed under the internal category the matcher would give it (#357: the
        # flag is a conclusion, and this is the reader's own conclusion about their own row).
        # Without a category it starts from none, as a reset does, and the engine files it.
        category_id=(
            _CAT_INTERNAL if body.kind == "transfer" else (body.category_id or None)
        ),
        # Notes and tags in the same form, at once (#1074).
        notes=body.notes,
        tags=body.tags or None,
        is_manual_override=readers_own,
        is_locked_by_user=readers_own,
        is_internal_transfer=body.kind == "transfer",
    )
    db.add(txn)

    # WHAT THE READER BOOKS BY HAND ALWAYS COUNTS (#627, rule B): no `balance_as_of` bound, which is
    # the transfer pass's, for sync and import rows.
    account.balance = to_float_for_unconverted(balance.amount)

    # An account deleted since the lookup leaves the balance's UPDATE no row to match (#2167).
    try:
        if not readers_own:
            from app.services.categorization import apply_categorization

            # Flushed first: the engine's decision row points at this transaction.
            await db.flush()
            await apply_categorization(db, [txn])

        await db.commit()
    except StaleDataError:
        await db.rollback()
        raise HTTPException(status_code=404, detail="Account not found.") from None
    await db.refresh(txn)
    _invalidate_duplicate_cache()
    return TransactionRead.model_validate(txn)


@router.delete(
    "/{transaction_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a manual transaction",
    description=(
        "Deletes a row the reader typed by hand (a `manual_` id on a manual account) and gives the "
        "amount back to the account's balance; attachments and split parts go with the row. A synced "
        "or imported row is never deleted here — it is the bank's fact: hide it as a duplicate, or "
        "leave it (409). Copies merged into the row come back with the move they gave back. Refused "
        "(422, #1574) when giving the amount back and putting the copies back would, together, take "
        "a hand-kept loan above zero."
    ),
    responses={
        404: {"description": "Transaction not found"},
        409: {"description": "Not a row typed by hand"},
        # Widened, not replaced: FastAPI's own validation schema stays on the operation.
        422: {
            "description": "Validation error, or `loan.in_credit`: the delete would take a hand-kept loan above zero.",
            "content": {"application/json": {"schema": {"$ref": "#/components/schemas/HTTPValidationError"}}},
        },
    },
)
async def delete_manual_transaction(
    transaction_id: str,
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Hard-delete a hand-typed row and reverse the balance it moved (#1065)."""
    txn = await db.get(Transaction, transaction_id)
    if txn is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Transaction not found")
    account = await db.get(Account, txn.account_id) if txn.account_id else None
    if not _is_manual_row(txn, account):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Only a row typed by hand can be deleted; a synced or imported row is the bank's "
                "fact — hide it as a duplicate, or leave it."
            ),
        )
    # A HAND-KEPT LOAN NEVER ENDS IN CREDIT (#1574): deleting a debit typed on it gives the loan the
    # amount back, and one that would take it above zero is refused, as hiding it is. The copies
    # merged into the row come back in the same step and are asked with it (#2757), and the row is
    # hidden first there, so of two requests at once only one gives the amount back (#1994).
    await put_copies_back(db, [txn.id], deleting=[txn])
    # THE OTHER LEG IS FREED (#2270), as when the row is hidden (#1725): the foreign key only took
    # the link off it, and the bank row stayed flagged internal, out of every total.
    await _unlink_transfer_pair(db, txn)
    await db.delete(txn)
    await db.commit()
    _invalidate_duplicate_cache()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/export",
    response_class=StreamingResponse,
    summary="Export transactions as CSV",
    description=(
        "Same filters as `GET /transactions`. "
        f"Hard limit of {_CSV_EXPORT_MAX_ROWS} rows; use narrower filters for large datasets."
    ),
    responses={413: {"description": "Export exceeds row limit"}},
)
async def export_transactions(
    params: dict[str, Any] = Depends(_list_filter_params),
    db: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    """Stream filtered transactions as a CSV download, bounded by a hard row limit."""
    q = select(Transaction).order_by(Transaction.booking_date.desc())
    q = _apply_filters(q, params)
    # A hard cap on the rows: one more than it is asked, so a truncated export is seen.
    q = q.limit(_CSV_EXPORT_MAX_ROWS + 1)
    result = await db.execute(q)
    items = result.scalars().all()
    if len(items) > _CSV_EXPORT_MAX_ROWS:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=(
                f"Export exceeds {_CSV_EXPORT_MAX_ROWS} rows. "
                "Specify a narrower period or additional filters."
            ),
        )

    # THE AMOUNT AS EXACT TEXT (#1850, ADR-0045 decision 3), from its minor-unit twin; every text
    # cell through `as_text` (#1961), so a bank's `=…` stays text in a spreadsheet.
    base = await fx.get_base_currency(db)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(TRANSACTIONS_CSV_HEADER)
    for t in items:
        writer.writerow([
            t.id, t.booking_date, amount_text(t, "amount", t.currency or base), t.currency,
            as_text(t.counterparty_name), as_text(t.counterparty_iban),
            as_text(t.description), as_text(t.category_id),
            t.is_internal_transfer, t.is_manual_override,
            as_text(t.notes),
            as_text(",".join(t.tags) if t.tags else ""),
            "",  # splits: JSON blob, intentionally blank in CSV (too complex for CSV representation)
        ])

    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=transactions.csv"},
    )



def _statement_totals(totals: StatementTotals | None, code: str) -> BankImportStatementTotals | None:
    """A statement's header totals beside the rows read, each figure read once onto `code`'s grid
    from its float, as before #1852 (a figure past a double's seventeen digits would reach the wire
    with more digits than a JSON number carries), and checked to the minor unit (#1849). A sum past
    what a double holds is no figure, as its infinity was none before #1852: the check is left out
    and the preview still answers."""
    if totals is None:
        return None
    figures = {}
    for name in ("stated_out", "stated_in", "read_out", "read_in", "opening", "closing"):
        value = getattr(totals, name)
        try:
            as_float = None if value is None else to_float_for_unconverted(value)
        except ValueError:
            as_float = None
        figures[name] = exact_figures.read(as_float, code)
    stated_out, stated_in = figures["stated_out"], figures["stated_in"]
    read_out, read_in = figures["read_out"], figures["read_in"]
    if stated_out is None or stated_in is None or read_out is None or read_in is None:
        return None
    pairs = [("out", stated_out, read_out), ("in", stated_in, read_in)]
    opening, closing = figures["opening"], figures["closing"]
    if opening is not None and closing is not None:
        pairs.append(("closing", closing, opening - read_out + read_in))
    misses = [
        BankImportTotalsMiss(
            figure=figure,
            statement=stated,
            rows=rows,
            difference=from_minor(abs(to_minor(rows - stated)), code),
        )
        for figure, stated, rows in pairs
        if rows != stated
    ]
    return BankImportStatementTotals(
        stated_out=stated_out,
        stated_in=stated_in,
        opening=opening,
        closing=closing,
        adds_up=not misses,
        misses=misses,
    )


@router.post(
    "/import/bank/preflight",
    response_model=BankImportPreviewResult,
    summary="Pre-flight bank statement import",
    description=(
        "Parses unstructured bank statement text using bank-specific parsers, "
        "detects IBAN/account linkage and flags potential duplicates for review."
    ),
    responses={**STATEMENT_UPLOAD_RESPONSES},
)
async def preflight_bank_import(
    file: UploadFile = File(..., description="Bank statement file: CSV, PDF, CAMT.053 XML, MT940, OFX/QFX or plain text."),
    target_account_id: str | None = Form(default=None, description="Optional forced target account."),
    date_order: Literal["dmy", "mdy"] | None = Form(
        default=None,
        description=(
            "How a CSV's dates such as 09/10/2026 read: day first (dmy) or month first (mdy). The "
            "reader's answer where the preview asked (#1831); omitted, the file or the country decides."
        ),
    ),
    db: AsyncSession = Depends(get_db),
) -> BankImportPreviewResult:
    """Parse a bank statement file, resolve its account and flag potential duplicates for review."""
    raw = await file.read()
    if not raw:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "File is empty.")
    if len(raw) > _IMPORT_MAX_BYTES:
        raise HTTPException(
            status.HTTP_413_CONTENT_TOO_LARGE,
            f"File larger than {_IMPORT_MAX_BYTES} bytes.",
        )
    refuse_unless_statement(raw, file.filename, file.content_type)

    try:
        preflight = await build_bank_import_preflight(
            db,
            raw,
            target_account_id=target_account_id,
            content_type=file.content_type,
            filename=file.filename,
            date_order=date_order,
            max_rows=_IMPORT_MAX_ROWS,
        )
    except TooManyStatementRows as exc:
        # Refused while the file is read (#2832): its rows never reach the queries below.
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc

    # THE SAME CAP AS THE ONE-STEP ROUTE (#1025), over every row, the ones skipped too (#2023): a file
    # of unreadable rows answered with each one listed. Too many rows also reached the queries below.
    if len(preflight.transactions) + len(preflight.parsed_statement.skipped) > _IMPORT_MAX_ROWS:
        raise HTTPException(
            status.HTTP_413_CONTENT_TOO_LARGE,
            f"File contains more than {_IMPORT_MAX_ROWS} rows.",
        )

    matched_account = preflight.matched_account
    account_resolution = BankImportAccountResolution(
        detected_iban=preflight.parsed_statement.account_iban,
        # An ICS header's customer number and issuer IBAN (#1552, #1553): the dialog prefills the
        # one and proposes the other.
        detected_account_number=preflight.parsed_statement.account_number,
        proposed_settlement_iban=preflight.parsed_statement.settlement_iban,
        matched_account_id=matched_account.id if matched_account else None,
        matched_account_name=matched_account.name if matched_account else None,
        needs_manual_linking=matched_account is None,
    )

    # Each amount is read once onto its currency's grid from its float, as before #1852: the exact
    # figure of a line past a double's seventeen digits would 500 the whole preview on the wire.
    rows = [
        BankImportPreviewRow(
            import_token=item.import_token,
            line_number=item.source.line_number,
            booking_date=item.source.booking_date,
            merchant_name=item.source.merchant_clean,
            description_raw=item.source.description_raw,
            amount=exact_figures.read(
                to_float_for_unconverted(item.source.amount), twin_code(item.source.currency)
            ),
            currency=item.source.currency,
            counterparty_iban=item.source.counterparty_iban,
            counterparty_name=item.source.counterparty_name,
            potential_duplicate=item.potential_duplicate,
            duplicate_match=(
                BankImportDuplicateMatch(
                    transaction_id=item.duplicate_match.transaction_id,
                    booking_date=item.duplicate_match.booking_date,
                    amount=exact_figures.read(
                        item.duplicate_match.amount, twin_code(item.source.currency)
                    ),
                    description=item.duplicate_match.description,
                    counterparty_name=item.duplicate_match.counterparty_name,
                    similarity=item.duplicate_match.similarity,
                )
                if item.duplicate_match is not None
                else None
            ),
            in_psd2_window=item.in_psd2_window,
            # The first signal on the wire (#1023): the dialog's bar, badge and filters read it.
            already_imported=item.already_imported,
            source_page=item.source.evidence.source_page,
            source_lines=item.source.evidence.source_lines,
            raw_line_excerpt=item.source.evidence.raw_line_excerpt,
            parse_strategy=item.source.evidence.parse_strategy,
            confidence=item.source.evidence.confidence,
            warnings=item.source.evidence.warnings,
            field_confidence=BankImportFieldConfidence(
                booking_date=item.source.evidence.field_confidence.booking_date,
                amount=item.source.evidence.field_confidence.amount,
                sign=item.source.evidence.field_confidence.sign,
                description=item.source.evidence.field_confidence.description,
            ),
        )
        for item in preflight.transactions
    ]

    return BankImportPreviewResult(
        bank_key=preflight.parsed_statement.bank_key,
        bank_name=preflight.parsed_statement.bank_name,
        account_resolution=account_resolution,
        total_rows=len(rows),
        psd2_coverage_start=preflight.psd2_coverage_start,
        rows=rows,
        # Entries the parser refused rather than guessed at (#100, #102): said, never dropped.
        skipped_entries=preflight.parsed_statement.skipped,
        totals=_statement_totals(
            preflight.parsed_statement.totals,
            twin_code(preflight.transactions[0].source.currency)
            if preflight.transactions
            else twin_code(matched_account.currency)
            if matched_account
            else await fx.get_base_currency(db),
        ),
        scan=preflight.scan,
        date_reading=preflight.parsed_statement.date_reading,
    )


@router.post(
    "/import/bank/commit",
    response_model=BankImportCommitResult,
    summary="Commit reviewed bank statement rows",
    description=(
        "Finalises a reviewed bank statement import. Only selected rows are imported; "
        "other rows stay skipped. Existing ids remain idempotent and are not reinserted."
    ),
    responses={**STATEMENT_UPLOAD_RESPONSES},
)
async def commit_bank_import(
    file: UploadFile = File(..., description="The bank statement file used in preflight: CSV, PDF, CAMT.053 XML, MT940, OFX/QFX or plain text."),
    target_account_id: str = Form(..., description="Final selected target account."),
    selected_tokens_json: str = Form(..., description="JSON array of selected preflight import tokens."),
    date_order: Literal["dmy", "mdy"] | None = Form(
        default=None,
        description="The date order the preflight was read in, where it was answered (#1831).",
    ),
    db: AsyncSession = Depends(get_db),
) -> BankImportCommitResult:
    """Import the selected reviewed bank statement rows idempotently into the target account."""
    import json as _json

    if _is_demo_subprocess():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Import is not available in demo mode.",
        )

    raw = await file.read()
    if not raw:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "File is empty.")
    if len(raw) > _IMPORT_MAX_BYTES:
        raise HTTPException(
            status.HTTP_413_CONTENT_TOO_LARGE,
            f"File larger than {_IMPORT_MAX_BYTES} bytes.",
        )
    refuse_unless_statement(raw, file.filename, file.content_type)

    try:
        selected_tokens_raw = _json.loads(selected_tokens_json)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Invalid selected_tokens payload.") from exc
    if not isinstance(selected_tokens_raw, list):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "selected_tokens must be an array.")

    selected_tokens = {str(token) for token in selected_tokens_raw if str(token).strip()}

    return await _commit_bank_statement(
        db,
        raw,
        filename=file.filename,
        content_type=file.content_type,
        target_account_id=target_account_id,
        selected_tokens=selected_tokens,
        date_order=date_order,
    )


async def _commit_bank_statement(
    db: AsyncSession,
    raw: bytes,
    *,
    filename: str | None,
    content_type: str | None,
    target_account_id: str,
    selected_tokens: set[str] | frozenset[str],
    on_phase: Callable[[str], None] | None = None,
    date_order: DateOrder | None = None,
) -> BankImportCommitResult:
    """One reviewed file into its account: the commit route's work, and each file's in the import
    task (#1541), which hears the phases through `on_phase` — `read`, `save`, then `link` and
    `sort` from `_finalize_import`."""
    if on_phase is not None:
        on_phase("read")
    account = await db.get(Account, target_account_id)
    if account is None or not account.is_active:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Target account not found.")

    try:
        # Read as the reviewed preview was (#1831), so its tokens are the ones found here.
        preflight = await build_bank_import_preflight(
            db,
            raw,
            target_account_id=target_account_id,
            content_type=content_type,
            filename=filename,
            date_order=date_order,
            max_rows=_IMPORT_MAX_ROWS,
        )
    except TooManyStatementRows as exc:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc

    total_detected = len(preflight.transactions)
    if total_detected + len(preflight.parsed_statement.skipped) > _IMPORT_MAX_ROWS:
        raise HTTPException(
            status.HTTP_413_CONTENT_TOO_LARGE,
            f"File contains more than {_IMPORT_MAX_ROWS} rows.",
        )
    selected_items = [item for item in preflight.transactions if item.import_token in selected_tokens]
    selected_count = len(selected_items)
    skipped_unselected = total_detected - selected_count
    # A closed account takes no booking after its closing day (#2172): left out, named by line.
    late: list[int] = []
    if (closed_on := account.closed_on) is not None:
        late = [i.source.line_number for i in selected_items if i.source.booking_date > closed_on]
        selected_items = [i for i in selected_items if i.source.booking_date <= closed_on]

    if on_phase is not None:
        on_phase("save")
    prepared: dict[str, Transaction] = {}
    days_before: dict[str, date] = {}
    already_imported = 0

    for item in selected_items:
        # THE FIRST SIGNAL (#794): this account already carries this row's source line. Not
        # a suspect — the same line of the same statement — so it is skipped whatever was
        # ticked, and counted as such.
        if item.already_imported:
            already_imported += 1
            continue

        source = item.source
        txn_id = make_import_entry_reference(target_account_id, source)
        if source.key_date is not None and source.key_date != source.booking_date:
            days_before[txn_id] = source.key_date
        prepared[txn_id] = Transaction(
            id=txn_id,
            account_id=target_account_id,
            booking_date=source.booking_date,
            # The day of the purchase, where the statement prints it beside the booking (#1552).
            transaction_date=source.transaction_date,
            # The ledger's Float column, written from the exact amount once, here (#1852).
            amount=to_float_for_unconverted(source.amount),
            currency=source.currency[:3] if source.currency else account.currency,
            source_line_hash=item.source_line_hash,
            counterparty_name=(source.counterparty_name or source.merchant_clean or source.description_raw)[:255],
            counterparty_iban=source.counterparty_iban[:34] if source.counterparty_iban else None,
            description=source.description_raw[:500],
            is_manual_override=False,
            is_internal_transfer=False,
        )

    imported = 0
    duplicates_existing = 0
    marked_duplicate = 0
    new_txn_ids: set[str] = set()

    if prepared:
        # Chunked (#1025): the bound-variable limit is the driver's.
        # A line an UNDONE import hid comes back by its id, or by its key where the parse moved the id (#1455).
        existing_ids, restored = await _existing_after_restoring_undone(
            db,
            list(prepared.keys()),
            account_id=target_account_id,
            source_line_hashes=[tx.source_line_hash for tx in prepared.values() if tx.source_line_hash],
        )
        # A row put back, by its id or its key, is this import's: counted, and stamped with its run (#1971).
        back = {row.id for row in restored}
        duplicates_existing = len(existing_ids - back)
        new_txns = [tx for tx_id, tx in prepared.items() if tx_id not in existing_ids]
        new_txns, back_by_key = await drop_already_imported(db, target_account_id, new_txns)
        already_imported += max(0, back_by_key - len(back - existing_ids))
        if new_txns:
            db.add_all(new_txns)
            await db.flush()
        imported = len(new_txns) + len(back)
        new_txn_ids = {tx.id for tx in new_txns} | back
        if new_txns or restored:
            # THE SECOND LEVEL, ON THE SERVER (#1455): a row that is probably one this account
            # already had from another source is written and marked as its duplicate, reversibly,
            # and counted for the done panel and the log. The whole file's ids and keys go along,
            # so a line the file repeats is never matched to the row its skipped twin stands for.
            # A row an undone import hid and this file put back is checked with them (#1577).
            known_hashes = [
                item.source_line_hash for item in preflight.transactions if item.source_line_hash
            ]
            marks = await mark_probable_duplicates(
                db,
                target_account_id,
                [*new_txns, *restored],
                covers=span_of(item.source.booking_date for item in preflight.transactions),
                known_ids=prepared.keys(),
                known_hashes=known_hashes,
            )
            marks = await _mark_on_the_day_read_before(
                db,
                target_account_id,
                [*new_txns, *restored],
                marks,
                days_before,
                covers=span_of(
                    item.source.key_date or item.source.booking_date for item in preflight.transactions
                ),
                known_ids=prepared.keys(),
                known_hashes=known_hashes,
            )
            await _restored_rows_move(db, restored, marks)
            marked_duplicate = len(marks)

    await fill_listing_gaps(db, target_account_id, [item.source.booking_date for item in selected_items])
    run_id = await stamp_import_run(
        db, new_txn_ids, filename=filename, account_id=target_account_id, source_format="bank-statement"
    )
    matched_earlier = await _finalize_import(db, new_txn_ids, on_phase)

    _invalidate_duplicate_cache()

    # The activity log (19 September 2026): the file's name and the counts — never a row.
    await record_activity_and_commit(
        db,
        kind="import",
        event="import.committed",
        detail={
            "filename": (filename or "")[:120] or None,
            "imported": imported,
            "duplicates": duplicates_existing,
            "skipped": skipped_unselected,
            "already": already_imported,
            # Said only when it happened (#1455): rows written and hidden as a second copy.
            **({"marked_duplicate": marked_duplicate} if marked_duplicate else {}),
        },
    )
    return BankImportCommitResult(
        account_id=target_account_id,
        total_detected=total_detected,
        selected_for_import=selected_count,
        imported=imported,
        duplicates_skipped=duplicates_existing,
        skipped_unselected=skipped_unselected,
        already_imported=already_imported,
        matched_earlier_rows=matched_earlier,
        marked_duplicate=marked_duplicate,
        import_run_id=run_id,
        after_closing_day=len(late),
        after_closing_day_lines=late,
    )


async def _commit_for_task(
    session: AsyncSession,
    raw: bytes,
    upload: import_task.ImportFile,
    on_phase: Callable[[str], None],
) -> BankImportCommitResult:
    """One file of the import task (#1541): the commit route's work, and its refusal as a sentence."""
    try:
        return await _commit_bank_statement(
            session,
            raw,
            filename=upload.name,
            content_type=upload.content_type,
            target_account_id=upload.account_id,
            selected_tokens=upload.tokens,
            on_phase=on_phase,
            date_order=upload.date_order,
        )
    except HTTPException as exc:
        detail = exc.detail["message"] if isinstance(exc.detail, dict) else exc.detail
        raise import_task.ImportRefused(str(detail)) from exc


@router.post(
    "/import/bank/start",
    response_model=TaskRead,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Import reviewed bank statement files as a task",
    description=(
        "Takes every reviewed file of an import at once, with the account and the selected rows of "
        "each, and answers at once. The server imports the files one after another as the `import` "
        "task, which `GET /tasks` and `GET /activity/recent` report with its phase (`read`, `save`, "
        "`link`, `sort`) and its counter in rows. Each file is imported as `/import/bank/commit` "
        "imports it; a file that fails ends the task and is written to the activity log as "
        "`import.failed`. A second import while one runs is refused with 409."
    ),
    responses={**STATEMENT_UPLOAD_RESPONSES},
)
async def start_bank_import(
    files: list[UploadFile] = File(..., description="The reviewed statement files, in the order they are imported."),
    plan_json: str = Form(
        ...,
        description=(
            "JSON array with one entry per file, in the same order: "
            '{"target_account_id": "…", "selected_tokens": ["…"]}, and "date_order": "dmy" or '
            '"mdy" where the preview asked how the file\'s dates read (#1831).'
        ),
    ),
) -> TaskRead:
    """Park the files in the service's data directory and start the import task over them."""
    import json as _json

    if _is_demo_subprocess():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Import is not available in demo mode.",
        )
    try:
        plan = _json.loads(plan_json)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Invalid plan payload.") from exc
    if not isinstance(plan, list) or len(plan) != len(files):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "The plan must name one entry per file.")
    choices: list[tuple[str, frozenset[str], DateOrder | None]] = []
    for entry in plan:
        account_id = entry.get("target_account_id") if isinstance(entry, dict) else None
        tokens = entry.get("selected_tokens") if isinstance(entry, dict) else None
        if not isinstance(account_id, str) or not account_id or not isinstance(tokens, list):
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "Each plan entry needs a target_account_id and a selected_tokens array.",
            )
        order = entry.get("date_order")
        if order not in (None, "dmy", "mdy"):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, 'A date_order is "dmy" or "mdy".')
        choices.append(
            (account_id, frozenset(str(token) for token in tokens if str(token).strip()), order)
        )

    # The same bounds as the one-file routes, per file.
    raws: list[bytes] = []
    for upload in files:
        raw = await upload.read()
        if not raw:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "File is empty.")
        if len(raw) > _IMPORT_MAX_BYTES:
            raise HTTPException(
                status.HTTP_413_CONTENT_TOO_LARGE,
                f"File larger than {_IMPORT_MAX_BYTES} bytes.",
            )
        refuse_unless_statement(raw, upload.filename, upload.content_type)
        raws.append(raw)

    try:
        paths = import_task.park(raws)
        task = await import_task.start(
            [
                import_task.ImportFile(
                    name=upload.filename,
                    content_type=upload.content_type,
                    account_id=account_id,
                    tokens=tokens,
                    path=path,
                    date_order=order,
                )
                for upload, (account_id, tokens, order), path in zip(files, choices, paths, strict=True)
            ],
            _commit_for_task,
        )
    except TaskAlreadyRunning as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    return TaskRead.model_validate(task.as_dict())


@router.post(
    "/import/preview",
    response_model=ImportPreviewResult,
    summary="Analyse import file (CSV or CAMT.053)",
    description=(
        "Returns a preview of a file to be imported: detects the format, "
        "recognised columns (CSV) or number of entries (CAMT.053), and the first 3 rows."
    ),
    responses={**STATEMENT_UPLOAD_RESPONSES},
)
async def preview_import(
    file: UploadFile = File(...),
) -> ImportPreviewResult:
    """Step 1 of the import wizard: analyse the file without writing."""
    raw = await file.read()
    if not raw:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "File is empty.")
    if len(raw) > _IMPORT_MAX_BYTES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "File too large (max 5 MB).")
    refuse_unless_text(raw, file.filename, file.content_type)

    text = decode_statement(raw)

    if _is_camt053(text):
        # A CAMT.053 the reader refuses is refused here too, with its sentence (#1750): the preview
        # said "0 entries" for a file the next step could not read either.
        try:
            parse_camt053(text)
        except ValueError as refusal:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(refusal)) from refusal
        entry_count = count_camt053_entries(text)
        return ImportPreviewResult(
            format="camt053",
            headers=[],
            preview_rows=[],
            detected_mapping={},
            required_missing=[],
            entry_count=entry_count,
        )

    if _is_mt940(raw):
        # Past the row cap the import refuses it, so the preview does too, before the library reads
        # the whole file (#2944).
        if count_mt940_entries(text, _IMPORT_MAX_ROWS + 1) > _IMPORT_MAX_ROWS:
            raise HTTPException(
                status.HTTP_413_CONTENT_TOO_LARGE,
                f"File contains more than {_IMPORT_MAX_ROWS} rows.",
            )
        try:
            mt940_txns, _, _ = _parse_mt940(raw, "_preview_")
            entry_count = len(mt940_txns)
        except ValueError:
            entry_count = 0
        return ImportPreviewResult(
            format="mt940",
            headers=[],
            preview_rows=[],
            detected_mapping={},
            required_missing=[],
            entry_count=entry_count,
        )

    # CSV
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    # The CSV readers' refusal, not a 500 (#1750): this route reads the rows itself.
    try:
        all_rows = list(csv.reader(io.StringIO(text), dialect))
    except csv.Error as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, CSV_UNREADABLE_MESSAGE) from exc
    all_rows = [r for r in all_rows if any(c.strip() for c in r)]
    if not all_rows:
        return ImportPreviewResult(
            format="unknown",
            headers=[],
            preview_rows=[],
            detected_mapping={},
            required_missing=["booking_date", "amount"],
            entry_count=0,
        )

    header, data_rows = all_rows[0], all_rows[1:]
    # As the import reads it: the apostrophe Balance's own export put before a formula comes off (#2115).
    if is_own_csv_export(header):
        data_rows = [[from_text_cell(value) for value in row] for row in data_rows]
    detected = _resolve_import_columns(header, data_rows)
    # A debit and a credit column name the amount as well as one column does (#1076, F96).
    required_missing: list[str] = [] if "booking_date" in detected else ["booking_date"]
    if not csv_names_an_amount(detected):
        required_missing.append("amount")

    return ImportPreviewResult(
        format="csv",
        headers=header,
        preview_rows=list(data_rows[:3]),
        detected_mapping=detected,
        required_missing=required_missing,
        entry_count=len(data_rows),
    )


@router.post(
    "/import",
    response_model=TransactionImportResult,
    summary="Import transactions from CSV or CAMT.053",
    description=(
        "Imports a CSV or CAMT.053 XML file (max 5 MB, max 10,000 rows). "
        "Accepts common NL/EN column names and our own export headers. "
        "Duplicates are skipped based on `entry_reference`."
    ),
    responses={400: {"description": "Invalid CSV/XML or missing columns"}, **STATEMENT_UPLOAD_RESPONSES},
)
async def import_transactions(
    account_id: str = Form(..., description="Target account for the imported transactions."),
    file: UploadFile = File(..., description="CSV or CAMT.053 XML file with transactions."),
    column_mapping: str | None = Form(None, description="JSON object with manual column mapping {field: index}."),
    date_order: Literal["dmy", "mdy"] | None = Form(
        default=None,
        description=(
            "How a CSV's dates such as 09/10/2026 read: day first (dmy) or month first (mdy) (#1864). "
            "Omitted, the file decides (a number above 12 in one place), else the installation's "
            "country; where neither does, the route answers 422 and asks for it (#1866)."
        ),
    ),
    db: AsyncSession = Depends(get_db),
) -> TransactionImportResult:
    """Item F1 — import transactions from a CSV or CAMT.053 XML file.

    Intended for banks without Enable Banking coverage or for manual migration.
    CSV: NL/EN headers, ``,`` / ``;`` / tab as the delimiter. Required columns: date and
    amount. A separate debit/credit column (ING "Af Bij", others "Af/Bij"/"Debit/Credit")
    is honoured for the sign when the amount is an unsigned magnitude, and a debit and a credit
    column ("Debit"/"Credit", "Paid out"/"Paid in", "Bedrag af"/"Bedrag bij") stand in for the
    amount column, the one a row fills giving the sign (#1076, F96); ``YYYYMMDD`` dates are
    accepted, and a date such as ``09/10/2026`` is read in one order per file (``date_order``,
    else the file, else the country; where none of them decides, 422 asks for ``date_order``).
    Optional ``column_mapping`` JSON to assign columns manually when auto-detection fails.
    CAMT.053: standard XML export format from ABN AMRO, Rabobank and ING.

    IDs are derived deterministically so repeated imports are idempotent.
    After import, the transfer matcher and the categorization engine run.
    """
    import json as _json

    if _is_demo_subprocess():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Import is not available in demo mode.",
        )

    raw = await file.read()
    if not raw:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "File is empty.")
    if len(raw) > _IMPORT_MAX_BYTES:
        raise HTTPException(
            status.HTTP_413_CONTENT_TOO_LARGE,
            f"File larger than {_IMPORT_MAX_BYTES} bytes.",
        )
    refuse_unless_text(raw, file.filename, file.content_type)

    account = await db.get(Account, account_id)
    if account is None or not account.is_active:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Target account not found.")

    text = decode_statement(raw)

    if _is_camt053(text):
        try:
            camt_txns, camt_errors, camt_days_before = _parse_camt053(text, account_id, account.closed_on)
        except ValueError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
        renamed_c = await _rekey_reused_entry_references(db, camt_txns)
        camt_days_before = {renamed_c.get(k, k): v for k, v in camt_days_before.items()}

        total_rows = len(camt_txns) + len(camt_errors)
        if total_rows > _IMPORT_MAX_ROWS:
            raise HTTPException(
                status.HTTP_413_CONTENT_TOO_LARGE,
                f"File contains more than {_IMPORT_MAX_ROWS} rows.",
            )
        parsed_camt: dict[str, Transaction] = {t.id: t for t in camt_txns}
        duplicates_c = 0
        already_c = 0
        imported_c = 0
        marked_c = 0
        new_camt_ids: set[str] = set()
        if parsed_camt:
            existing_ids, restored_c = await _existing_after_restoring_undone(
                db,
                list(parsed_camt.keys()),
                account_id=account_id,
                source_line_hashes=[t.source_line_hash for t in camt_txns if t.source_line_hash],
            )
            new_txns = [t for tid, t in parsed_camt.items() if tid not in existing_ids]
            new_txns, already_c = await drop_already_imported(db, account_id, new_txns)
            back_c, standing_c, already_c = _brought_back(existing_ids, restored_c, already_c)
            duplicates_c = standing_c + already_c
            if new_txns:
                db.add_all(new_txns)
                await db.flush()
            imported_c = len(new_txns) + len(back_c)
            new_camt_ids = {t.id for t in new_txns} | back_c
            if new_txns or restored_c:
                marked_c = await _mark_second_source(
                    db, account_id, new_txns, camt_txns, restored_c, camt_days_before
                )

        await fill_listing_gaps(db, account_id, [t.booking_date for t in camt_txns])
        run_c = await stamp_import_run(
            db, new_camt_ids, filename=file.filename, account_id=account_id, source_format="camt053"
        )
        matched_c = await _finalize_import(db, new_camt_ids)

        return TransactionImportResult(
            account_id=account_id,
            total_rows=total_rows,
            imported=imported_c,
            duplicates=duplicates_c,
            already_imported=already_c,
            matched_earlier_rows=matched_c,
            marked_duplicate=marked_c,
            import_run_id=run_c,
            errors=camt_errors,
        )

    if _is_mt940(raw):
        # Counted before the library reads the whole file (#2944); the parse's rows are held to the
        # cap again below.
        if count_mt940_entries(text, _IMPORT_MAX_ROWS + 1) > _IMPORT_MAX_ROWS:
            raise HTTPException(
                status.HTTP_413_CONTENT_TOO_LARGE,
                f"File contains more than {_IMPORT_MAX_ROWS} rows.",
            )
        try:
            mt_txns, mt_errors, mt_days_before = _parse_mt940(raw, account_id, account.closed_on)
        except ValueError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc

        total_rows = len(mt_txns) + len(mt_errors)
        if total_rows > _IMPORT_MAX_ROWS:
            raise HTTPException(
                status.HTTP_413_CONTENT_TOO_LARGE,
                f"File contains more than {_IMPORT_MAX_ROWS} rows.",
            )
        parsed_mt: dict[str, Transaction] = {t.id: t for t in mt_txns}
        # Normally 0: _parse_mt940 already disambiguates same-content rows.
        duplicates_mt = len(mt_txns) - len(parsed_mt)
        imported_mt = 0
        already_mt = 0
        marked_mt = 0
        new_mt_ids: set[str] = set()
        if parsed_mt:
            existing_ids_mt, restored_mt = await _existing_after_restoring_undone(
                db,
                list(parsed_mt.keys()),
                account_id=account_id,
                source_line_hashes=[t.source_line_hash for t in mt_txns if t.source_line_hash],
            )
            new_mt = [t for tid, t in parsed_mt.items() if tid not in existing_ids_mt]
            new_mt, already_mt = await drop_already_imported(db, account_id, new_mt)
            back_mt, standing_mt, already_mt = _brought_back(existing_ids_mt, restored_mt, already_mt)
            duplicates_mt += standing_mt + already_mt
            if new_mt:
                db.add_all(new_mt)
                await db.flush()
            imported_mt = len(new_mt) + len(back_mt)
            new_mt_ids = {t.id for t in new_mt} | back_mt
            if new_mt or restored_mt:
                marked_mt = await _mark_second_source(
                    db, account_id, new_mt, mt_txns, restored_mt, mt_days_before
                )

        await fill_listing_gaps(db, account_id, [t.booking_date for t in mt_txns])
        run_mt = await stamp_import_run(
            db, new_mt_ids, filename=file.filename, account_id=account_id, source_format="mt940"
        )
        matched_mt = await _finalize_import(db, new_mt_ids)

        return TransactionImportResult(
            account_id=account_id,
            total_rows=total_rows,
            imported=imported_mt,
            duplicates=duplicates_mt,
            already_imported=already_mt,
            matched_earlier_rows=matched_mt,
            marked_duplicate=marked_mt,
            import_run_id=run_mt,
            errors=mt_errors,
        )

    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    # The CSV readers' refusal, not a 500 (#1775): this route reads the rows itself, as the preview
    # does (#1750).
    try:
        all_rows = list(csv.reader(io.StringIO(text), dialect))
    except csv.Error as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, CSV_UNREADABLE_MESSAGE) from exc
    # Remove completely empty lines (e.g. a trailing newline).
    all_rows = [r for r in all_rows if any(c.strip() for c in r)]
    if not all_rows:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "No rows found in file.")

    header, data_rows = all_rows[0], all_rows[1:]
    if len(data_rows) > _IMPORT_MAX_ROWS:
        raise HTTPException(
            status.HTTP_413_CONTENT_TOO_LARGE,
            f"File contains more than {_IMPORT_MAX_ROWS} data rows.",
        )
    # Balance's own export marked a formula-led text with an apostrophe (#1961): it comes off.
    if is_own_csv_export(header):
        data_rows = [[from_text_cell(value) for value in row] for row in data_rows]

    # ONE FILE, ONE ACCOUNT (#1620), as the CAMT.053 and MT940 paths above: a CSV whose own-account
    # column names a second account is refused before a row is read, never booked on this one.
    try:
        csv_own_account(header, data_rows)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc

    # Column mapping: manual override takes precedence over auto-detection
    if column_mapping:
        try:
            manual_map: dict[str, int] = _json.loads(column_mapping)
            if not isinstance(manual_map, dict):
                raise ValueError("column_mapping must be a JSON object")
            columns: dict[str, int] = {k: int(v) for k, v in manual_map.items()}
        except (ValueError, TypeError) as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"Invalid column_mapping: {exc}") from exc
    else:
        columns = _resolve_import_columns(header, data_rows)

    if "booking_date" not in columns or not csv_names_an_amount(columns):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                "Could not recognize a date and amount column. Expected headers include: "
                "'booking_date'/'datum' and 'amount'/'bedrag', or a 'debit' and a 'credit' column. "
                "Use the import wizard to assign columns manually."
            ),
        )

    errors: list[dict[str, object]] = []
    parsed_rows: list[Transaction] = []

    def _cell(row: list[str], field: str) -> str | None:
        idx = columns.get(field)
        if idx is None or idx >= len(row):
            return None
        value = row[idx].strip()
        return value or None

    # ONE ORDER FOR THE WHOLE FILE (#1864), the reviewed import's rule (#1831): a date such as
    # 09/10/2026 was read day first row by row, so an American file held September and October at
    # once. The reader's answer, else the file's own dates, else the country; a row that does not
    # fit the order is an error, never read the other way round.
    reading = csv_date_reading(
        [cell for row in data_rows if (cell := _cell(row, "booking_date")) is not None], date_order
    )
    # WHERE NOTHING DECIDES (#1866) — the file does not say, no answer came, and the country writes
    # the year first — the review asks the reader (#1831). This route has no one to ask, so it
    # answers with the question instead of reading every date day first.
    if reading is not None and reading.decided_by == "none":
        such_as = f", such as {reading.example}," if reading.example else ""
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                f"The file's dates{such_as} do not say whether the day or the month comes first, "
                "and the installation's country writes the year first. Send date_order: dmy for "
                "day first or mdy for month first."
            ),
        )
    order: DateOrder = reading.order if reading is not None else "dmy"
    # A FILE BALANCE WROTE (#1850) carries plain decimals with a point, and a dinar amount's three
    # decimals ("-1.234") are not a thousands group there: its amounts are read as written, while
    # every one of them is such a decimal. A spreadsheet that saved it again keeps the header and
    # writes "-12,50": that file goes to the shared rule, as any other CSV.
    own_export = column_mapping is None and is_own_csv_export_as_written(
        header, (_cell(row, "amount") for row in data_rows)
    )

    # The re-import key (#794): every cell of the row, before the header mapping decides
    # which cell is which — so a mapping change cannot move it.
    keyer = SourceLineKeyer(account_id)
    for offset, row in enumerate(data_rows, start=2):  # header is row 1
        try:
            date_raw = _cell(row, "booking_date")
            amount_raw = _cell(row, "amount")
            if date_raw is None or (amount_raw is None and "amount" in columns):
                raise ValueError("missing date or amount")
            booking_date = parse_generic_date(date_raw, order)
            if (refusal := _after_closing_day(account.closed_on, booking_date)) is not None:
                raise ValueError(refusal)
            if amount_raw is None:
                # No amount column: a debit and a credit column instead, the reviewed import's
                # rule (#1076, F96). Both cells empty or both filled is an error, never a guess.
                exact = debit_credit_amount(_cell(row, "debit_amount"), _cell(row, "credit_amount"))
            else:
                exact = decimal_from_text(amount_raw) if own_export else _parse_import_amount(amount_raw)
            # A direction column (ING "Af Bij" etc.) signs an unsigned amount by the dialog's rule:
            # a value that says neither, or none beside an unsigned amount, refuses it (#1962, #2101).
            debit = (
                debit_by_direction(_cell(row, "direction"), amount_raw)
                if "direction" in columns
                else None
            )
            if debit is not None:
                exact = exact.copy_abs().copy_negate() if debit else exact.copy_abs()
            # The float the row is stored as until #1852's PR2; it is keyed on `exact` (#794).
            amount = to_float_for_unconverted(exact)
            # A CURRENCY THE FILE NAMES IS ONE THAT EXISTS (#1886): the row is refused with the code,
            # as the reviewed import skips it. A row that names none is in the account's.
            named_currency = _cell(row, "currency")
            currency = (
                statement_currency(named_currency)
                if named_currency is not None
                else account.currency.upper()[:3]
            )
        except (ValueError, IndexError) as exc:
            errors.append({"row": offset, "message": str(exc)})
            continue

        name = _cell(row, "counterparty_name")
        iban_raw = _cell(row, "counterparty_iban")
        iban = "".join(iban_raw.split()).upper() if iban_raw else None
        description = " ".join(part for f in CSV_DESCRIPTION_FIELDS if (part := _cell(row, f))) or None

        txn_id = _import_txn_id(account_id, booking_date, exact, iban, name, description)
        parsed_rows.append(Transaction(
            id=txn_id,
            account_id=account_id,
            booking_date=booking_date,
            amount=amount,
            currency=currency,
            source_line_hash=keyer.key(booking_date, exact, csv_row_source(row)),
            counterparty_name=name[:255] if name else None,
            counterparty_iban=iban[:34] if iban else None,
            description=description[:500] if description else None,
            is_manual_override=False,
            is_internal_transfer=False,
        ))

    # Two identical rows (same date/amount/counterparty/description) are kept as two
    # separate transactions, not silently collapsed into one.
    _disambiguate_import_ids(parsed_rows)
    parsed: dict[str, Transaction] = {t.id: t for t in parsed_rows}

    duplicates = len(data_rows) - len(errors) - len(parsed)
    already_csv = 0
    imported = 0
    marked_csv = 0
    new_csv_ids: set[str] = set()
    if parsed:
        existing_ids, restored_csv = await _existing_after_restoring_undone(
            db,
            list(parsed.keys()),
            account_id=account_id,
            source_line_hashes=[t.source_line_hash for t in parsed_rows if t.source_line_hash],
        )
        new_txns = [t for tid, t in parsed.items() if tid not in existing_ids]
        new_txns, already_csv = await drop_already_imported(db, account_id, new_txns)
        back_csv, standing_csv, already_csv = _brought_back(existing_ids, restored_csv, already_csv)
        duplicates += standing_csv + already_csv
        if new_txns:
            db.add_all(new_txns)
            await db.flush()
        imported = len(new_txns) + len(back_csv)
        new_csv_ids = {t.id for t in new_txns} | back_csv
        if new_txns or restored_csv:
            marked_csv = await _mark_second_source(
                db, account_id, new_txns, parsed_rows, restored_csv
            )

    await fill_listing_gaps(db, account_id, [t.booking_date for t in parsed_rows])
    run_csv = await stamp_import_run(
        db, new_csv_ids, filename=file.filename, account_id=account_id, source_format="csv"
    )
    matched_csv = await _finalize_import(db, new_csv_ids)

    return TransactionImportResult(
        account_id=account_id,
        total_rows=len(data_rows),
        imported=imported,
        duplicates=duplicates,
        already_imported=already_csv,
        matched_earlier_rows=matched_csv,
        marked_duplicate=marked_csv,
        import_run_id=run_csv,
        errors=errors,
    )
