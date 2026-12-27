"""What the transaction list reads besides its own rows (#1077): the tags there are, for the tag
filter (F43), and the balance corrections, the fourth kind in the kind filter (F44).

A BALANCE CORRECTION IS NOT A BOOKING. The owner decided it on 25 September 2026 ("een eigen soort
in de lijst, geen boeking": a kind of its own in the list, not a booking), and the designer had
read a restatement the same way before (`balance-restatements.tsx`): a stated balance is stated
anew and no money moves. So the corrections are listed from the audit log they already live in,
`account_balance_adjustments`, and never enter `transactions` — no total, no transfer match, no
category.

Outside `endpoints/transactions.py` on purpose: both routes only READ, and that file holds the
balance-moving writers the guard watches.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_overlay_db as get_db
from app.core.timezone import local_date_of
from app.models.account import Account
from app.models.account_balance_adjustment import AccountBalanceAdjustment
from app.models.transaction import Transaction
from app.schemas.account import twin_code
from app.schemas.transaction import (
    BalanceCorrectionRead,
    PaginatedBalanceCorrections,
    TransactionTagCount,
)
from app.services.exact_figures import stored as stored_figure

router = APIRouter()

#: The list's own cap on a comma-separated account filter (`_MAX_FILTER_IDS` there).
_MAX_ACCOUNT_IDS = 100


@router.get(
    "/tags",
    response_model=list[TransactionTagCount],
    summary="The tags the transactions carry",
    description=(
        "Every tag on a listed transaction, with how many rows carry it, by name (#1077, F43). "
        "What the list's tag filter offers. Merged duplicates are not counted, as they are not "
        "listed."
    ),
)
async def list_transaction_tags(db: AsyncSession = Depends(get_db)) -> list[TransactionTagCount]:
    """Count each tag once per row that carries it."""
    stored = (
        await db.execute(
            select(Transaction.tags).where(
                Transaction.tags.is_not(None), Transaction.duplicate_of_id.is_(None)
            )
        )
    ).scalars()
    counts: dict[str, int] = {}
    for tags in stored:
        for name in {str(tag) for tag in (tags or []) if str(tag).strip()}:
            counts[name] = counts.get(name, 0) + 1
    return [
        TransactionTagCount(tag=tag, count=count)
        for tag, count in sorted(counts.items(), key=lambda item: (item[0].casefold(), item[0]))
    ]


@router.get(
    "/balance-corrections",
    response_model=PaginatedBalanceCorrections,
    summary="Balance corrections, the list's fourth kind",
    description=(
        "Every restatement of an account's balance (#1077, F44), dated on the local day it was "
        "made, newest first by default; `sort_by=amount` orders on the change. Filtered by "
        "account and by that day. Not bookings: they are in no total, and "
        "`GET /transactions` never lists them."
    ),
)
async def list_balance_corrections(
    from_date: date | None = Query(default=None),
    to_date: date | None = Query(default=None),
    account_id: str | None = Query(default=None),
    account_ids: str | None = Query(default=None, description="Comma-separated account IDs"),
    sort_by: Literal["booking_date", "amount"] = Query(default="booking_date"),
    sort_dir: Literal["asc", "desc"] = Query(default="desc"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=1000),
    db: AsyncSession = Depends(get_db),
) -> PaginatedBalanceCorrections:
    """The corrections in the filter, one page of them.

    The day is taken in Python, not in SQL: `created_at` is naive UTC and the list's period is in
    local days, so a restatement made at 00:30 in Amsterdam belongs to that day and not to the one
    before (`local_date_of`). The log is short — one row per restatement — so it is read whole.
    """
    if from_date is not None and to_date is not None and from_date > to_date:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="from_date must not be after to_date.",
        )
    ids = [item.strip() for item in (account_ids or "").split(",") if item.strip()]
    if len(ids) > _MAX_ACCOUNT_IDS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Too many account_ids (max {_MAX_ACCOUNT_IDS}).",
        )

    q = select(AccountBalanceAdjustment, Account.currency).join(
        Account, Account.id == AccountBalanceAdjustment.account_id
    )
    if account_id:
        q = q.where(AccountBalanceAdjustment.account_id == account_id)
    if ids:
        q = q.where(AccountBalanceAdjustment.account_id.in_(ids))

    stated: list[tuple[datetime, BalanceCorrectionRead]] = []
    for adjustment, currency in (await db.execute(q)).all():
        day = local_date_of(adjustment.created_at)
        if (from_date is not None and day < from_date) or (to_date is not None and day > to_date):
            continue
        # Each figure its twin, in the account's currency (#1850).
        code = twin_code(currency)
        stated.append(
            (
                adjustment.created_at,
                BalanceCorrectionRead(
                    id=adjustment.id,
                    account_id=adjustment.account_id,
                    day=day,
                    delta=stored_figure(adjustment.delta_minor, adjustment.delta, code),
                    old_balance=stored_figure(adjustment.old_balance_minor, adjustment.old_balance, code),
                    new_balance=stored_figure(adjustment.new_balance_minor, adjustment.new_balance, code),
                    currency=currency.upper(),
                    reason=adjustment.reason,
                ),
            )
        )

    descending = sort_dir == "desc"
    if sort_by == "amount":
        stated.sort(
            key=lambda entry: (entry[1].delta.amount, entry[0], entry[1].id), reverse=descending
        )
    else:
        stated.sort(key=lambda entry: (entry[0], entry[1].id), reverse=descending)

    total = len(stated)
    start = (page - 1) * page_size
    return PaginatedBalanceCorrections(
        items=[correction for _, correction in stated[start : start + page_size]],
        total=total,
        page=page,
        page_size=page_size,
        pages=max(1, -(-total // page_size)),
    )
