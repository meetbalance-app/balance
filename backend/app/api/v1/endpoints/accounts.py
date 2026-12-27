"""
Accounts endpoints.

GET    /api/v1/accounts                — list all active accounts
GET    /api/v1/accounts/{id}           — one account
POST   /api/v1/accounts                — create a manual account
POST   /api/v1/accounts/reorder        — the order the reader put them in
PATCH  /api/v1/accounts/{id}           — rename, deactivate or adjust balance
DELETE /api/v1/accounts/{id}           — delete account (hard delete for manual, soft for sync)
GET    /api/v1/accounts/{id}/balance-adjustments — audit log of balance adjustments
"""
from __future__ import annotations

import logging
import uuid
from datetime import UTC, date, datetime, time, timedelta
from fractions import Fraction

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Response, status
from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import ColumnElement

from app.api.deps import _is_demo_subprocess
from app.api.deps import get_overlay_db as get_db
from app.core.constants import PAYMENT_SERVICE_KIND
from app.core.money import Money, from_minor, to_float_for_unconverted, to_minor
from app.core.timezone import local_date_of, local_tz, today_local
from app.models.account import HIDE_DAY_NOT_ON_FILE, Account
from app.models.account_balance_adjustment import AccountBalanceAdjustment
from app.models.account_balance_snapshot import AccountBalanceSnapshot
from app.models.transaction import Transaction
from app.schemas.account import (
    DEBT_MUST_BE_NEGATIVE,
    AccountBalanceAdjustmentRead,
    AccountBalanceTrendPoint,
    AccountFlows,
    AccountGroupTotal,
    AccountMovementRead,
    AccountRead,
    AccountReconcile,
    AccountReorder,
    AccountsSummary,
    AccountUpdate,
    ManualAccountCreate,
    SettlementCandidate,
    loan_in_credit,
    same_currency,
    twin_code,
    with_currency,
)
from app.schemas.currency import refuse_off_grid
from app.schemas.money import base_context
from app.services import account_balances, card_balance, exact_figures, fx, transfer_matcher
from app.services.category_memory import normalize_name

router = APIRouter()
logger = logging.getLogger(__name__)

# Enough to recognise a habit, few enough to read at a glance. A settlement is a monthly payment,
# so the one being looked for is near the top by construction; a longer list would be scrolled
# rather than read.
_SETTLEMENT_CANDIDATE_LIMIT = 12


def _normalize_iban(value: str) -> str:
    return "".join(value.split()).upper()


async def _read(db: AsyncSession, account: Account) -> AccountRead:
    """The account as the API reads it: its twins, the goal and threshold in the base (#1850)."""
    return AccountRead.model_validate(account, context=base_context(await fx.get_base_currency(db)))


def _balance(account: Account) -> Money:
    """The stored balance, exact: its twin, else the float read once (a row not flushed)."""
    figure = exact_figures.stored(account.balance_minor, account.balance, twin_code(account.currency))
    if figure is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "This account's balance is not a figure.")
    return figure


async def _holds_money(db: AsyncSession, account: Account) -> bool:
    """Whether anything is in the account's own currency: a balance someone stated, a booking, a
    restatement or a day's balance."""
    if account.balance_source != "absent":
        return True
    for model in (Transaction, AccountBalanceAdjustment, AccountBalanceSnapshot):
        if await db.scalar(select(model.id).where(model.account_id == account.id).limit(1)) is not None:
            return True
    return False


async def _trigger_rematch() -> None:
    """Run the transfer matcher, then re-sort the rows it wrote, on a fresh session.

    Scheduled as a background task when `is_own_account`, the payment-service kind or the
    settlement IBAN changes on an account; without a rerun, new internal transfers would only be
    marked on the next sync. `services/account_rematch` holds the run, and folds a quick change
    into the run already waiting (#1529).
    """
    from app.services import account_rematch  # late import

    if _is_demo_subprocess():
        # The demo's process alone: the operator's own backend carries the setting too (#2017).
        return

    await account_rematch.request_rematch()


@router.get(
    "",
    response_model=list[AccountRead],
    summary="List active accounts",
    description=(
        "Returns all active accounts in the reader's order: `sort_order` from "
        "`POST /accounts/reorder`, then the name, the accounts nobody placed after the rest. "
        "An account the bank no longer returns "
        "(`is_active=false`) is never listed; one the reader hid (`hidden_by_user=true`) is listed "
        "only with `include_hidden=true`, so a settings screen can offer it back. One the reader "
        "closed (`closed_on`) or left out (`counts_in=false`) stays in the list."
    ),
)
async def list_accounts(
    include_hidden: bool = Query(
        default=False,
        description="Also return the accounts the reader hid (`hidden_by_user=true`).",
    ),
    db: AsyncSession = Depends(get_db),
) -> list[AccountRead]:
    """Return all active accounts in the reader's order, then by name (#1078, F40).

    TWO FLAGS, TWO VOICES (#579). `is_active` is what the bank says — the sync sets it back to True
    on every run for every account the bank returns — and `hidden_by_user` is what the reader
    said. Hiding used to write `is_active = False` and so never survived a sync.
    """
    # Every active account but a hidden one (#1621, #1078); `include_hidden` adds back what was hidden.
    query = select(Account).where(
        Account.is_active.is_(True),
        *(() if include_hidden else (Account.hidden_by_user.is_(False),)),
    )
    # The reader's order (#1078, F40), read as the budget board reads `categories.sort_order`:
    # what they placed stands where they put it, and the rest follows by name.
    result = await db.execute(query.order_by(Account.sort_order.asc().nulls_last(), Account.name))
    context = base_context(await fx.get_base_currency(db))
    return [AccountRead.model_validate(row, context=context) for row in result.scalars().all()]


@router.get(
    "/summary",
    response_model=AccountsSummary,
    summary="The accounts panel's totals",
    description=(
        "The total of the accounts that count today (`GET /accounts` also lists a closed or a "
        "left-out one), and of each of the panel's groups (linked and manual), in the base "
        "currency: each currency's total converted once (#1850), and the "
        "total spread over the groups so they add up to it, of either sign (V8). A total is null "
        "when an account in it has a balance nobody established, or a currency has no rate."
    ),
)
async def accounts_summary(db: AsyncSession = Depends(get_db)) -> AccountsSummary:
    """The panel's totals from the twins (#1850), spread over its groups of either sign (V8, #1919)."""
    conversion = await exact_figures.conversion(db)
    rows = (await db.execute(select(Account).where(Account.counts_in_totals()))).scalars().all()
    held: dict[bool, list[Money | None]] = {False: [], True: []}
    unconvertible: set[str] = set()
    for account in rows:
        figure = card_balance.measured_money(
            account.balance_minor,
            twin_code(account.currency),
            account.manual_account_kind,
            is_manual=bool(account.is_manual),
            source=account.balance_source,
        )
        held[bool(account.is_manual)].append(figure)
        if not account_balances.converts_to_base(twin_code(account.currency), *conversion):
            unconvertible.add(account.currency)

    def in_base(figures: list[Money | None]) -> Money | None:
        if any(figure is None for figure in figures):
            return None
        return fx.sum_to_base([f for f in figures if f is not None], *conversion)

    def exact(figures: list[Money | None]) -> Fraction | None:
        minor: dict[str, int | None] = {}
        for figure in figures:
            if figure is None:
                return None
            minor[figure.currency] = (minor.get(figure.currency) or 0) + to_minor(figure)
        return exact_figures.exact_value(minor, *conversion)

    total = in_base([*held[False], *held[True]])
    lines = [exact(held[manual]) for manual in (False, True)]
    known = [line for line in lines if line is not None]
    spread = exact_figures.spread_signed(total, known) if total is not None and len(known) == 2 else None
    figures: list[Money | None] = (
        list(spread) if spread is not None else [in_base(held[manual]) for manual in (False, True)]
    )
    groups = [
        AccountGroupTotal(group=name, count=len(held[manual]), total_base=figure)
        for (name, manual), figure in zip((("linked", False), ("manual", True)), figures, strict=True)
    ]
    return AccountsSummary(
        base_currency=conversion.base,
        count=len(rows),
        total_base=total,
        groups=groups,
        converted=any(twin_code(account.currency) != conversion.base for account in rows),
        unconvertible_currencies=sorted(unconvertible),
    )


@router.get(
    "/{account_id}",
    response_model=AccountRead,
    summary="Get account",
    responses={404: {"description": "Account not found"}},
)
async def get_account(
    account_id: str,
    db: AsyncSession = Depends(get_db),
) -> AccountRead:
    """Return a single account by id."""
    account = await db.get(Account, account_id)
    if account is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Account not found")
    return await _read(db, account)


@router.post(
    "",
    response_model=AccountRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create manual account",
    description=(
        "Creates a manual account (not via Enable Banking). "
        "Use `?force=true` to overwrite an existing manual account with the same IBAN; a force "
        "that names no currency keeps the account's, and one that names another is refused (409) "
        "while the account holds money in its own. Synced accounts can never be overwritten (409)."
    ),
    responses={409: {"description": "IBAN already exists, or a force names another currency for an account that holds money"}},
)
async def create_manual_account(
    body: ManualAccountCreate,
    response: Response,
    db: AsyncSession = Depends(get_db),
    force: bool = Query(
        default=False,
        description=(
            "When True: overwrite name/balance/flags on an existing manual "
            "account with the same IBAN. Does NOT bypass protection on synced "
            "(non-manual) accounts \u2014 those still return 409."
        ),
    ),
) -> AccountRead:
    """Add a manual account. Balance uses the IBAN to recognize internal
    transfers, without the account being linked via Enable Banking.

    For an existing IBAN:
      * synced (non-manual) account  \u2192 409 Conflict (never overwrite)
      * manual account without ``force``  \u2192 409 Conflict with existing data
      * manual account with ``force=true`` \u2192 update + reactivate
    """
    normalized_iban = _normalize_iban(body.iban)
    # One name per kind, card included.
    default_name = {
        "savings": "Savings account",
        "card": "Credit card",
        "broker": "Broker account",
        "debt": "Loan",
    }.get(body.account_kind or "", "Checking account")
    normalized_name = (body.name or "").strip() or default_name

    existing = await db.execute(
        select(Account).where(Account.iban == normalized_iban)
    )
    existing_account = existing.scalar_one_or_none()

    if existing_account is not None:
        if not existing_account.is_manual:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "message": (
                        "IBAN is already linked to an account synced via Enable "
                        "Banking. Creating it as a manual account is not "
                        "allowed."
                    ),
                    "existing_account": {
                        "id": existing_account.id,
                        "name": existing_account.name,
                        "iban": existing_account.iban,
                        "is_manual": existing_account.is_manual,
                        "is_active": existing_account.is_active,
                    },
                },
            )
        if not force:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "message": (
                        "IBAN is already linked to a manual account. "
                        "Use ?force=true to overwrite name/balance/flags."
                    ),
                    "existing_account": {
                        "id": existing_account.id,
                        "name": existing_account.name,
                        "iban": existing_account.iban,
                        "balance": existing_account.balance,
                        "is_manual": existing_account.is_manual,
                        "is_active": existing_account.is_active,
                    },
                },
            )

        # PER CURRENCY (#1999): a re-create that names none keeps the account's (the import dialog
        # names none), and one that names another is refused while the account holds money in its
        # own, which its restatements and its days follow: a delta across two currencies is no figure.
        held = twin_code(existing_account.currency)
        currency = body.currency.upper() if "currency" in body.model_fields_set else held
        if currency != held and await _holds_money(db, existing_account):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"This account holds money in {held}, so a re-create cannot move it to "
                    f"{currency}. Add the {currency} account under another number."
                ),
            )
        existing_account.is_active = True
        existing_account.name = normalized_name
        # NO INVENTED FIGURE (#629): an omitted balance leaves balance, source and date exactly as
        # they were, so no zero nobody typed is written as `user`; a stated one is a restatement,
        # logged like every other change of the figure.
        if body.balance is not None:
            old_balance = _balance(existing_account).amount
            if body.balance != old_balance:
                db.add(
                    AccountBalanceAdjustment(
                        account_id=existing_account.id,
                        old_balance=to_float_for_unconverted(old_balance),
                        new_balance=to_float_for_unconverted(body.balance),
                        delta=to_float_for_unconverted(body.balance - old_balance),
                        reason="restated on create with force",
                    )
                )
            existing_account.balance = to_float_for_unconverted(body.balance)
            existing_account.balance_source = "user"
            # A restatement, so the anchor moves with the number (#626) — to the day the reader
            # says the figure is true for, and to today when they say nothing (#634).
            existing_account.balance_as_of = body.balance_as_of or today_local()
        existing_account.currency = currency
        existing_account.is_own_account = body.is_own_account
        existing_account.manual_account_kind = body.account_kind
        existing_account.account_kind_source = "user"

        await db.commit()
        await db.refresh(existing_account)
        response.status_code = status.HTTP_200_OK
        return await _read(db, existing_account)

    account = Account(
        id=str(uuid.uuid4()),
        iban=normalized_iban,
        name=normalized_name,
        # A balance nobody stated is `absent`, not zero-typed-by-the-reader (#629): the stored
        # 0.0 is the NOT NULL placeholder, and every total built on it is withheld until the
        # reader states a figure on the account card.
        balance=to_float_for_unconverted(body.balance) if body.balance is not None else 0.0,
        balance_source="user" if body.balance is not None else "absent",
        balance_as_of=(body.balance_as_of or today_local()) if body.balance is not None else None,
        currency=body.currency.upper(),
        is_active=True,
        is_manual=True,
        is_own_account=body.is_own_account,
        manual_account_kind=body.account_kind,
        account_kind_source="user",
    )
    db.add(account)
    try:
        await db.commit()
    except IntegrityError:
        # A concurrent insert of the same IBAN between the SELECT above and this commit (TOCTOU).
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="IBAN was just created by another concurrent request.",
        ) from None
    await db.refresh(account)
    return await _read(db, account)


@router.post(
    "/reorder",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Set the order the accounts stand in",
    description=(
        "Writes `sort_order` as the position of each id in the list given, 0 upward (#1078, F40). "
        "Ids left out keep whatever they had. `GET /accounts` sorts (sort_order, name) with NULLs "
        "last, so an install nobody has reordered reads exactly as it always did. Order only: no "
        "balance, total or figure reads this column.\n\n"
        "THE WHOLE LIST IS SENT, not one move, so the order that lands is the order the reader "
        "was looking at."
    ),
    responses={404: {"description": "One of the ids is not an account; nothing was written"}},
)
async def reorder_accounts(
    body: AccountReorder,
    db: AsyncSession = Depends(get_db),
) -> None:
    """Renumber the accounts panel. Every id is checked before anything is written."""
    found = (
        await db.execute(select(Account).where(Account.id.in_(body.account_ids)))
    ).scalars().all()
    by_id = {account.id: account for account in found}
    if any(account_id not in by_id for account_id in body.account_ids):
        # BEFORE ANYTHING IS WRITTEN. A partial renumber is an order the reader did not choose,
        # and it is the kind that looks deliberate afterwards.
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="One of the ids is not an account",
        )
    for position, account_id in enumerate(body.account_ids):
        by_id[account_id].sort_order = position
    await db.commit()


@router.patch(
    "/{account_id}",
    response_model=AccountRead,
    summary="Update account",
    description=(
        "Changes name, balance, active flag, `is_own_account`, `manual_account_kind`, "
        "savings goal or savings deadline; closes (`closed_on`), reopens (`closed_on: null`) or "
        "leaves out (`counts_in`) the account. A balance change logs an `AccountBalanceAdjustment`. "
        "Changing `is_own_account`, or turning the `payment_service` kind on or off, triggers "
        "rematching in the background."
    ),
    responses={404: {"description": "Account not found"}},
)
async def update_account(
    account_id: str,
    body: AccountUpdate,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
) -> AccountRead:
    """Update an account's name, balance, flags, savings goal or deadline."""
    account = await db.get(Account, account_id)
    if account is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Account not found")

    # The create route refuses a positive loan (#1332); so does every way of arriving at one here —
    # a new balance on a hand-kept debt account, or a hand-kept account holding a positive balance
    # being made a debt; a rename of a loan the transfer pass left a few fils in credit is neither.
    # One check for all of them, the one a typed or moved row and the transfer pass make too (#1574),
    # on a stated balance on its currency's grid (#1870), and a goal and threshold on the base's.
    refuse_off_grid(body.balance, account.currency)
    base = await fx.get_base_currency(db)
    refuse_off_grid(body.savings_goal, base)
    refuse_off_grid(body.low_balance_threshold, base)
    stated = None if body.balance is None else Money(body.balance, twin_code(account.currency))
    kind = body.manual_account_kind or account.manual_account_kind
    if (stated is not None or account.manual_account_kind != "debt") and loan_in_credit(
        is_manual=account.is_manual, kind=kind, balance=_balance(account) if stated is None else stated
    ):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=DEBT_MUST_BE_NEGATIVE)

    rematch_required = False

    if body.name is not None:
        account.name = body.name.strip()
    if body.balance is not None:
        # THE STAMP IS SPLIT FROM THE ADJUSTMENT, the only way out of `absent` (#412): stating the
        # balance is a measurement whether or not the number moved (a placeholder 0 typed as 0);
        # only the CHANGE is logged.
        account.balance_source = "user"
        # AND THE ANCHOR MOVES ON THE SAME SIDE OF THAT SPLIT (#626): confirming an unchanged
        # balance still says "this is true now". "Now" is the reader's to state (#634): a statement
        # of the twentieth typed on the twenty-third is true for the twentieth. `balance_as_of` is
        # read only on this branch, so sending it alone changes nothing.
        account.balance_as_of = body.balance_as_of or today_local()
    stored = None if stated is None else _balance(account)
    if stated is not None and stored is not None and stated != stored:
        adjustment = AccountBalanceAdjustment(
            account_id=account.id,
            old_balance=to_float_for_unconverted(stored.amount),
            new_balance=to_float_for_unconverted(stated.amount),
            delta=to_float_for_unconverted((stated - stored).amount),
            reason=body.balance_change_reason,
        )
        db.add(adjustment)
        account.balance = to_float_for_unconverted(stated.amount)
    if body.is_active is not None:
        account.is_active = body.is_active
    if body.hidden_by_user is not None and body.hidden_by_user != account.hidden_by_user:
        # Hide or restore: the reader's flag, which no sync touches (#579). Works for a manual
        # account too — hiding is the reversible alternative to deleting it with its history.
        account.hidden_by_user = body.hidden_by_user
        # And the FIRST day it was hidden (#1743, `Account.hidden_on`): a restore keeps it and a
        # second hide writes none. A restore from a hide made before this column marks that a hide
        # happened on a day not on file.
        if account.hidden_on is None:
            account.hidden_on = today_local() if body.hidden_by_user else HIDE_DAY_NOT_ON_FILE
    if body.counts_in is not None:
        account.counts_in = body.counts_in
    if "closed_on" in body.model_fields_set:
        account.closed_on = body.closed_on
    if body.is_own_account is not None and body.is_own_account != account.is_own_account:
        account.is_own_account = body.is_own_account
        rematch_required = True
    if body.manual_account_kind is not None:
        # A PAYMENT SERVICE DECIDES WHICH ROWS ARE TRANSFERS (#1395): the matcher takes the bank's
        # payment to it out of spending, and puts it back when the kind goes. So turning the kind on
        # or off re-reads the ledger now, as `is_own_account` and the settlement IBAN do. Any other
        # retype waits for the next sync, as it always has, and costs no re-sort.
        if (body.manual_account_kind == PAYMENT_SERVICE_KIND) != (
            account.manual_account_kind == PAYMENT_SERVICE_KIND
        ):
            rematch_required = True
        # The act records itself (#413). A kind chosen here is neither stated by the bank nor
        # guessed from a name, and the reader who chose it should not be told it was guessed.
        account.account_kind_source = "user"
        # manual_account_kind now types ANY account, synced or manual: a user can mark an
        # Enable-Banking-synced account savings/checking so the savings tile includes it. A
        # user-set value is authoritative — the sync-side seeding only ever writes when this is
        # NULL, so it can never overwrite a choice made here (the sticky-override invariant).
        account.manual_account_kind = body.manual_account_kind
    if "settlement_iban" in body.model_fields_set:
        # NORMALISED THE SAME WAY THE MATCHER NORMALISES A COUNTERPARTY, or the two never meet:
        # a reader types "NL99 ICSB 0000 0000 99" and the comparison is against a stripped,
        # upper-cased string. Empty clears it, which puts the account back in the state the
        # `card_settlement_unknown` alert exists to name.
        raw_settlement = (body.settlement_iban or "").strip()
        normalized_settlement = "".join(raw_settlement.split()).upper() or None
        if normalized_settlement != account.settlement_iban:
            account.settlement_iban = normalized_settlement
            # A settlement IBAN decides which transactions are internal, so the existing rows
            # have to be re-read against it — the same reason `is_own_account` triggers this.
            rematch_required = True
    if "settlement_payee" in body.model_fields_set:
        # Kept as typed, so the reader sees their own words back; Safe to spend compares its name
        # key. A payee with no key would never match anything, silently, so it is refused (#2507).
        payee = " ".join((body.settlement_payee or "").split()) or None
        if payee is not None and normalize_name(payee) is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="settlement_payee needs at least four letters or digits",
            )
        account.settlement_payee = payee
    if body.savings_goal is not None:
        account.savings_goal = to_float_for_unconverted(body.savings_goal) if body.savings_goal > 0 else None
    # `model_fields_set`, not `is not None`: emptying the field sends `null`, which only this test
    # tells apart from "field absent", so a date can be removed as well as set. `savings_goal`
    # keeps its own rule on purpose: zero clears it there, a meaning the frontend relies on.
    if "savings_target_date" in body.model_fields_set:
        account.savings_target_date = body.savings_target_date
    if "low_balance_threshold" in body.model_fields_set:
        threshold = body.low_balance_threshold
        account.low_balance_threshold = None if threshold is None else to_float_for_unconverted(threshold)

    await db.commit()
    await db.refresh(account)

    if rematch_required:
        background_tasks.add_task(_trigger_rematch)
    if {"hidden_by_user", "is_active", "counts_in", "closed_on"} & body.model_fields_set:
        # A hide or a restore takes the account's bookings out of the recurring detector or puts
        # them back (#1621), and so do the other three (#1078); its cached answer goes.
        from app.services.recurring_expenses import invalidate_recurring_cache

        invalidate_recurring_cache()

    return await _read(db, account)


@router.delete(
    "/{account_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete account",
    description=(
        "Manual accounts without transactions are hard-deleted. "
        "Synced accounts are hidden (hidden_by_user=true) and can be restored; a sync never brings them back. "
        "A manual account with transactions returns 409 unless `force=true`, which also "
        "deletes its linked transactions and balance adjustments (FK cascade); copies merged into "
        "those transactions from other accounts come back with their move, the moves its "
        "transactions made on other hand-kept accounts are taken back, and the delete is "
        "refused (422) when the two together would take a hand-kept loan above zero."
    ),
    responses={
        404: {"description": "Account not found"},
        409: {"description": "Account still has transactions"},
        # Widened, not replaced: FastAPI's own validation schema stays on the operation.
        422: {
            "description": (
                "Validation error, or `loan.in_credit`: putting merged copies back and taking back "
                "the moves its transactions made on other hand-kept accounts would take a hand-kept "
                "loan above zero."
            ),
            "content": {"application/json": {"schema": {"$ref": "#/components/schemas/HTTPValidationError"}}},
        },
    },
)
async def delete_account(
    account_id: str,
    db: AsyncSession = Depends(get_db),
    force: bool = Query(default=False, description="Also delete a manual account's linked transactions."),
) -> None:
    """Delete an account (hard delete for manual, soft delete for synced)."""
    account = await db.get(Account, account_id)
    if account is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Account not found")

    if account.is_manual:
        # Item 2.3 — hard-deleting a manual account cascades away transactions and
        # balance adjustments (FK ondelete=CASCADE). Block this by default when transactions
        # still exist so we don't silently erase financial history; `force=true` (an explicit,
        # confirmed user action) deletes the account and its transactions together.
        if not force:
            from app.models.transaction import Transaction as _Txn
            txn_count = await db.scalar(
                select(func.count())
                .select_from(_Txn)
                .where(_Txn.account_id == account_id)
            )
            if txn_count:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=(
                        "Account still has linked transactions. Retry with force=true "
                        "to delete the account and its transactions."
                    ),
                )
        # WHAT LEANED ON ITS ROWS IS FREED (#2270), as deleting one typed row frees it: a bank leg
        # paired with one of them lost only the link and stayed flagged internal, out of every
        # total, and a copy merged into one of them came back on screen without its move.
        from app.api.v1.endpoints.transactions import _unlink_transfer_pair, put_copies_back

        paired = (
            await db.execute(
                select(Transaction).where(
                    Transaction.account_id == account_id, Transaction.matched_transfer_id.is_not(None)
                )
            )
        ).scalars().all()
        for row in paired:
            await _unlink_transfer_pair(db, row)
        # AND THE MOVES ITS ROWS MADE ON OTHER POTS ARE TAKEN BACK (#2779), as deleting one row takes
        # its move back, in the same loan check: the cascade left them on a pot no row named.
        moving = (
            await db.execute(
                select(Transaction).where(
                    Transaction.account_id == account_id,
                    Transaction.moved_manual_account_id.is_not(None),
                    Transaction.moved_manual_account_id != account_id,
                )
            )
        ).scalars().all()
        await put_copies_back(
            db,
            select(Transaction.id).where(Transaction.account_id == account_id),
            deleting=moving,
            gone=account_id,
        )
        await db.delete(account)
    else:
        # Synced accounts: HIDE, on the reader's own flag (#579), since the sync sets `is_active`
        # back to what the bank returns. The day goes with it (#1743) as in `update_account`.
        if not account.hidden_by_user and account.hidden_on is None:
            account.hidden_on = today_local()
        account.hidden_by_user = True

    await db.commit()
    # Its bookings leave the recurring detector (#1621): a hidden account counts nowhere, and a
    # deleted one's rows are gone. The cached answer goes with them, as it does after a sync.
    from app.services.recurring_expenses import invalidate_recurring_cache

    invalidate_recurring_cache()


@router.get(
    "/{account_id}/movements",
    response_model=list[AccountMovementRead],
    summary="Transfers the one-sided pass applied to a hand-kept account",
    description=(
        "The transfers that moved this manual account's balance since the stand the reader last "
        "stated (`balance_as_of`, or the account's creation) — newest first, max 500 via `?limit=`. "
        "Empty for a linked account: nothing moves its balance but the bank."
    ),
    responses={404: {"description": "Account not found"}},
)
async def list_movements(
    account_id: str,
    db: AsyncSession = Depends(get_db),
    limit: int = Query(default=50, ge=1, le=500),
) -> list[AccountMovementRead]:
    """What moved a pot since the stand the reader stated (#1196): the rows the one-sided pass
    marked as having moved THIS account, in the terms the reader lays beside the bank."""
    account = await db.get(Account, account_id)
    if account is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Account not found")
    # The same anchor the pass applies (`transfer_matcher`, #626): the day the balance was stated,
    # else the day the account was made.
    since = account.balance_as_of or local_date_of(account.created_at)
    rows = await db.execute(
        select(Transaction, Account.name)
        .join(Account, Account.id == Transaction.account_id, isouter=True)
        .where(
            Transaction.moved_manual_account_id == account_id,
            Transaction.booking_date >= since,
            Transaction.duplicate_of_id.is_(None),
        )
        .order_by(Transaction.booking_date.desc(), Transaction.id.desc())
        .limit(limit)
    )
    # A TRANSFER IN ANOTHER CURRENCY MOVED THE POT BY ITS AMOUNT IN THE POT'S CURRENCY (#1574), so
    # that is what the list says: the move the pass kept, else the row at the rate that made it
    # (`transfer_matcher.moved_by`), never today's. Where neither reads, the row's own amount and
    # currency rather than a figure nobody measured.
    movements: list[AccountMovementRead] = []
    for txn, source_name in rows.all():
        own = exact_figures.stored(txn.amount_minor, txn.amount, twin_code(txn.currency))
        if own is None:
            continue
        # The pass subtracts the source-side amount from the pot (`balance - txn.amount`), so
        # the pot's own movement is its negation — a sign, not a sum, and no rounding.
        moved = await transfer_matcher.moved_by(db, txn, account)
        amount, currency = (
            (from_minor(-to_minor(own), own.currency), txn.currency)
            if moved is None
            else (from_minor(-to_minor(moved), moved.currency), account.currency)
        )
        movements.append(
            AccountMovementRead(
                transaction_id=txn.id,
                date=txn.booking_date,
                amount=amount,
                currency=currency,
                source_account_id=txn.account_id,
                source_account_name=source_name,
                description=txn.description or txn.counterparty_name,
            )
        )
    return movements


@router.get(
    "/{account_id}/flows",
    response_model=AccountFlows,
    summary="What moved an account in a period, three ways",
    description=(
        "Income, expenses and internal transfers on this account between `from_date` and `to_date` "
        "(the month so far when omitted), and their net, in the base currency: each currency's "
        "total converted once (#1850). Merged duplicates are left out, as the list leaves them out."
    ),
    responses={404: {"description": "Account not found"}},
)
async def account_flows(
    account_id: str,
    from_date: date | None = Query(default=None),
    to_date: date | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
) -> AccountFlows:
    """The three terms `accountMovement` added up in the browser (#556), from the twins (#1850)."""
    if await db.get(Account, account_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Account not found")
    if from_date is not None and to_date is not None and from_date > to_date:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "from_date must not be after to_date.")
    end = to_date or today_local()
    start = from_date or end.replace(day=1)
    rows = (
        await db.execute(
            select(
                Transaction.currency,
                Transaction.is_internal_transfer,
                Transaction.amount > 0,
                func.sum(Transaction.amount_minor),
                func.count(Transaction.amount_minor),
                func.count(),
            )
            .where(
                Transaction.account_id == account_id,
                Transaction.booking_date >= start,
                Transaction.booking_date <= end,
                Transaction.duplicate_of_id.is_(None),
            )
            .group_by(Transaction.currency, Transaction.is_internal_transfer, Transaction.amount > 0)
        )
    ).all()
    conversion = await exact_figures.conversion(db)
    terms: dict[str, list[Money | None]] = {"income": [], "expenses": [], "transfers": []}
    unconvertible: set[str] = set()
    for currency, internal, money_in, minor, twins, count in rows:
        code = twin_code(currency)
        # A row whose twin is missing withholds its term, as everywhere (#1999).
        figure = from_minor(minor or 0, code) if twins == count else None
        terms["transfers" if internal else "income" if money_in else "expenses"].append(figure)
        if not account_balances.converts_to_base(code, *conversion):
            unconvertible.add(currency)
    in_base = {
        name: None if None in figures else fx.sum_to_base([f for f in figures if f is not None], *conversion)
        for name, figures in terms.items()
    }
    return AccountFlows(
        base_currency=conversion.base,
        count=sum(row[5] for row in rows),
        income=in_base["income"],
        expenses=in_base["expenses"],
        transfers=in_base["transfers"],
        net=exact_figures.add(in_base.values(), conversion.base),
        unconvertible_currencies=sorted(unconvertible),
    )


@router.get(
    "/{account_id}/balance-adjustments",
    response_model=list[AccountBalanceAdjustmentRead],
    summary="Balance adjustment audit log",
    description="Returns manual balance adjustments for this account, newest first. Max 500 results via `?limit=`.",
    responses={404: {"description": "Account not found"}},
)
async def list_balance_adjustments(
    account_id: str,
    db: AsyncSession = Depends(get_db),
    limit: int = Query(default=50, ge=1, le=500),
) -> list[AccountBalanceAdjustmentRead]:
    """Audit log of manual balance adjustments for this account."""
    account = await db.get(Account, account_id)
    if account is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Account not found")

    rows = await db.execute(
        select(AccountBalanceAdjustment)
        .where(AccountBalanceAdjustment.account_id == account_id)
        .order_by(AccountBalanceAdjustment.created_at.desc())
        .limit(limit)
    )
    # Each figure is its twin in the account's currency, which the row does not carry (#1850).
    return [
        AccountBalanceAdjustmentRead.model_validate(with_currency(row, account.currency))
        for row in rows.scalars().all()
    ]


@router.get(
    "/{account_id}/balance-trend",
    response_model=list[AccountBalanceTrendPoint],
    summary="Daily balance history",
    description=(
        "Returns the account's daily balance snapshots, oldest first, for the "
        "last `?days=` days (default 90). Backs the per-account balance sparkline. "
        "Snapshots are recorded once per day after each sync, so history builds "
        "up over time and may be empty for newly added accounts."
    ),
    responses={404: {"description": "Account not found"}},
)
async def balance_trend(
    account_id: str,
    db: AsyncSession = Depends(get_db),
    days: int = Query(default=90, ge=2, le=730),
) -> list[AccountBalanceTrendPoint]:
    """Per-account daily balance series for sparklines."""
    account = await db.get(Account, account_id)
    if account is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Account not found")

    cutoff = today_local() - timedelta(days=days)
    rows = await db.execute(
        select(AccountBalanceSnapshot)
        .where(
            AccountBalanceSnapshot.account_id == account_id,
            AccountBalanceSnapshot.snapshot_date >= cutoff,
        )
        .order_by(AccountBalanceSnapshot.snapshot_date.asc())
    )
    code = twin_code(account.currency)
    return [
        AccountBalanceTrendPoint(
            date=row.snapshot_date, balance=exact_figures.stored(row.balance_minor, row.balance, code)
        )
        for row in rows.scalars().all()
    ]


async def _derived_balance(db: AsyncSession, account_id: str) -> tuple[Money, int]:
    """Sum of transaction amounts, in the account's currency, + transaction count for an account:
    on a linked account from its first balance snapshot on (#2825, FUNC-4), the count the rows since.

    Refused (409) when a transaction has no exact amount or its currency no exchange rate on file."""
    from app.models.transaction import Transaction as _Txn
    from app.services.duplicate_pairs import moved_its_balance

    # A TRANSACTION IS IN ITS OWN CURRENCY, which need not be the account's (#1727): each
    # currency's twins are summed and converted into the account's once (#1849). A currency with no
    # rate, or a second code that names none ("€" beside "202", #1886), leaves the sum unanswerable:
    # the comparison and the write refuse it rather than show or store a figure nobody worked out.
    stored = await db.scalar(select(Account.currency).where(Account.id == account_id)) or ""
    own = twin_code(stored)
    conversion = await exact_figures.conversion(db)
    # A BANK LINK BRINGS MONTHS, NOT AN ACCOUNT'S WHOLE LIFE (#2825, FUNC-4): the bank's balance is
    # what the account held before the first synced row plus every row since, so the rows alone
    # showed the opening balance as missing transactions on every linked account, and the write put
    # that partial sum over the bank's own balance. A linked account is anchored on its first
    # balance snapshot, the balance the bank reported on that day, and adds only the rows booked
    # after it. A hand-kept account, or one with no snapshot yet, adds up every row, as before.
    # A FIRST DAY WRITTEN WHILE IT WAS STILL RUNNING IS OPEN: the first sync reconstructs the days
    # before it from the bank's balance after they ended, and those hold every row booked on them,
    # whenever a later refetch writes a row again. A day the walk could not reach (a booking in
    # another currency on the first day ends it, #1559) is the balance at that day's last sync,
    # which rewrites it with every row it brought in; a row booked that day that a later day's
    # sync brought in is in neither, so it is added. Day by local day, as `local_date_of` reads.
    anchor = None
    if not await db.scalar(select(Account.is_manual).where(Account.id == account_id)):
        anchor = (
            await db.execute(
                select(
                    AccountBalanceSnapshot.snapshot_date,
                    AccountBalanceSnapshot.balance_minor,
                    AccountBalanceSnapshot.balance,
                    AccountBalanceSnapshot.created_at,
                )
                .where(AccountBalanceSnapshot.account_id == account_id)
                .order_by(AccountBalanceSnapshot.snapshot_date)
                .limit(1)
            )
        ).first()
    since: list[ColumnElement[bool]] = []
    if anchor is not None:
        after = _Txn.booking_date > anchor.snapshot_date
        if local_date_of(anchor.created_at) <= anchor.snapshot_date:
            next_day = datetime.combine(anchor.snapshot_date + timedelta(days=1), time.min, tzinfo=local_tz())
            after = or_(after, and_(
                _Txn.booking_date == anchor.snapshot_date,
                _Txn.created_at >= next_day.astimezone(UTC).replace(tzinfo=None),
            ))
        since = [after]
    # Every row that moved the balance: a merged copy does not, a bank row the reader hid does (#1345).
    per_currency = (
        await db.execute(
            select(
                _Txn.currency,
                func.sum(_Txn.amount_minor),
                func.count(_Txn.amount_minor),
                func.count(),
            )
            .where(_Txn.account_id == account_id, moved_its_balance(), *since)
            .group_by(_Txn.currency)
        )
    ).all()
    totals: list[Money | None] = (
        [] if anchor is None else [exact_figures.stored(anchor.balance_minor, anchor.balance, own)]
    )
    for currency, minor, twins, rows in per_currency:
        code = twin_code(currency)
        if code == own and not same_currency(currency, stored):
            totals.append(None)
            continue
        # A twin no trigger could write withholds its currency's sum (#1999).
        totals.append(from_minor(minor or 0, code) if twins == rows else None)
    total = None if None in totals else fx.sum_to_base(
        [t for t in totals if t is not None], own, conversion.quotes, conversion.coin_prices
    )
    if total is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "A transaction on this account has no exact amount, or is in a currency with no "
                "exchange rate on file, so the balance its transactions add up to cannot be worked out."
            ),
        )
    return total, sum(rows for *_, rows in per_currency)


@router.get(
    "/{account_id}/reconcile",
    response_model=AccountReconcile,
    summary="Compare stored vs derived balance",
    description="Compares the stored balance with the balance its transactions add up to, each currency converted into the account's before it is added: on a linked account the balance of its first snapshot plus the rows booked after that day (a bank link brings months, not the whole history), otherwise every row. Shows the difference without changing anything.",
    responses={404: {"description": "Account not found"}, 409: {"description": "A transaction has no exact amount, or its currency no exchange rate on file"}},
)
async def reconcile_account(
    account_id: str,
    db: AsyncSession = Depends(get_db),
) -> AccountReconcile:
    """Compare the stored balance with the balance derived from transactions (gap 10)."""
    account = await db.get(Account, account_id)
    if account is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Account not found")

    derived, count = await _derived_balance(db, account_id)
    stored = _balance(account)
    return AccountReconcile(
        account_id=account_id,
        stored_balance=stored,
        derived_balance=derived,
        difference=stored - derived,
        transaction_count=count,
    )


@router.post(
    "/{account_id}/reconcile",
    response_model=AccountRead,
    summary="Reconcile balance to derived balance",
    description="Sets the stored balance equal to the balance its transactions add up to (from its first snapshot on, as the comparison reads it), each currency converted into the account's, and logs the correction in the audit log. No change when the two are equal to the minor unit. Linked accounts only: a manual account's balance is the reader's own statement (409). Refused (409) when a transaction has no exact amount or its currency no exchange rate on file.",
    responses={404: {"description": "Account not found"}, 409: {"description": "Manual account: the balance is the reader's statement, not a sum; or a transaction has no exact amount, or its currency no exchange rate on file"}},
)
async def apply_reconcile(
    account_id: str,
    db: AsyncSession = Depends(get_db),
) -> AccountRead:
    """Set the balance equal to the balance derived from transactions (gap 10).

    Records the correction in the balance audit log.
    """
    account = await db.get(Account, account_id)
    if account is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Account not found")
    if account.is_manual:
        # RECONCILE WRITES TO LINKED ACCOUNTS ONLY (#627, rule B): on a hand-kept account the stored
        # balance is the reader's own statement, which `_derived_balance` would throw away. The
        # comparison (GET) stays readable; the write is refused.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Reconcile applies to linked accounts only: a manual account's balance is the "
                "reader's own statement. Restate it on the account instead."
            ),
        )

    derived, _ = await _derived_balance(db, account_id)
    old_balance = _balance(account)
    if to_minor(derived) != to_minor(old_balance):
        db.add(
            AccountBalanceAdjustment(
                account_id=account.id,
                old_balance=to_float_for_unconverted(old_balance.amount),
                new_balance=to_float_for_unconverted(derived.amount),
                delta=to_float_for_unconverted((derived - old_balance).amount),
                reason="Reconciliation with transaction history",
            )
        )
        account.balance = to_float_for_unconverted(derived.amount)
        # Derived from this account's own transaction history — the same provenance the sync's
        # running-balance rescue records (#412).
        account.balance_source = "transactions"

    # OUTSIDE the branch above, deliberately (#626). A reconcile that finds nothing to
    # correct has still established that the stored figure matches every transaction as of today,
    # and that is the statement the anchor records. Inside the branch it would re-anchor only when
    # the number moved — the same trap the audit log fell into.
    account.balance_as_of = today_local()

    await db.commit()
    await db.refresh(account)
    return await _read(db, account)


@router.get(
    "/{account_id}/settlement-candidates",
    response_model=list[SettlementCandidate],
    summary="Payments that could be this card's settlement",
    description=(
        "Counterparties the reader has actually paid, most-repeated first, so a card's settlement "
        "account can be chosen from their own transactions instead of typed as an IBAN."
    ),
)
async def settlement_candidates(
    account_id: str,
    db: AsyncSession = Depends(get_db),
) -> list[SettlementCandidate]:
    """Candidates for `settlement_iban`, described so a reader can recognise one (#413).

    WHY A LIST AND NOT A FIELD. The fact needed here is the issuer's collection IBAN, and a reader
    does not recognise an IBAN — so they cannot see a typo in one. They do recognise a payment they
    made. Choosing from this list is self-checking; typing eighteen characters off a statement is
    not, and a wrong IBAN fails silently by simply never matching anything.

    THE SELECTION, and every clause earns its place:
      * debits only, on an account that is NOT this card — a settlement leaves a payment account;
      * a counterparty IBAN must exist, because that is the thing being recorded;
      * the counterparty must be EXTERNAL — an issuer is not an account the household holds, and a
        transfer between two own accounts is already handled without any of this;
      * internal transfers and soft-merged duplicates are excluded, so an already-recognised
        settlement does not offer itself again.

    Ordered by how often the reader has paid that counterparty, then by recency: a card settlement
    is a monthly habit, and the habit is the signal. An empty list is a real answer — a card that
    has never been paid from this app has nothing to recognise — and the caller shows the typed
    field instead of an empty list.
    """
    account = await db.get(Account, account_id)
    if account is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Account not found")

    own_ibans = [
        value
        for row in (
            await db.execute(
                select(Account.iban, Account.settlement_iban).where(
                    Account.is_own_account.is_(True)
                )
            )
        ).all()
        for value in row
        if value
    ]

    window_start = today_local() - timedelta(days=365)
    rows = (
        await db.execute(
            select(
                Transaction.counterparty_iban,
                func.count().label("occurrences"),
                func.max(Transaction.booking_date).label("last_date"),
            )
            .where(
                Transaction.account_id != account_id,
                Transaction.amount < 0,
                Transaction.is_internal_transfer.is_(False),
                Transaction.duplicate_of_id.is_(None),
                Transaction.counterparty_iban.is_not(None),
                Transaction.counterparty_iban.notin_(own_ibans),
                Transaction.booking_date >= window_start,
            )
            .group_by(Transaction.counterparty_iban)
            .order_by(func.count().desc(), func.max(Transaction.booking_date).desc())
            .limit(_SETTLEMENT_CANDIDATE_LIMIT)
        )
    ).all()

    candidates: list[SettlementCandidate] = []
    for iban, occurrences, last_date in rows:
        # The most recent payment supplies the name and amount the reader will recognise; the
        # aggregate above supplies the count. Two queries rather than one, because a GROUP BY
        # cannot also hand back the row it grouped.
        latest = (
            await db.execute(
                select(
                    Transaction.counterparty_name,
                    Transaction.amount,
                    Transaction.currency,
                    Transaction.amount_minor,
                )
                .where(
                    Transaction.counterparty_iban == iban,
                    Transaction.booking_date == last_date,
                    Transaction.amount < 0,
                )
                .order_by(Transaction.amount)
                .limit(1)
            )
        ).first()
        last_amount = None if latest is None else exact_figures.stored(
            latest[3], latest[1], twin_code(latest[2])
        )
        if latest is None or last_amount is None:
            continue
        candidates.append(
            SettlementCandidate(
                counterparty_iban=str(iban),
                counterparty_name=latest[0],
                last_date=last_date,
                last_amount=last_amount,
                occurrences=int(occurrences),
                currency=latest[2],
            )
        )
    return candidates
