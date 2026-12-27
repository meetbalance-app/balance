"""The other leg of a transfer, offered to the reader (#1075).

Read-only, and in its own file for that reason: `endpoints/transactions.py` holds the writers the
guard watches, and the list the reader picks from writes nothing. The pick — two rows becoming one
internal transfer — is `POST /transactions/{id}/transfer-partner` in that file, beside the PATCH
that raises the flag on one row.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_overlay_db as get_db
from app.models.transaction import Transaction
from app.schemas.account import twin_code
from app.schemas.transaction import TransferCandidateRead
from app.services.exact_figures import stored
from app.services.transfer_candidates import find_transfer_candidates

router = APIRouter()


@router.get(
    "/{transaction_id}/transfer-candidates",
    response_model=list[TransferCandidateRead],
    summary="Rows that could be this transfer's other leg",
    description=(
        "The rows on another account with the same amount the other way, in the same currency, "
        "within a fortnight, not hidden as a duplicate and not already paired — nearest date first, "
        "at most ten (#1075). The transfer matcher pairs the obvious ones on its own; this is the "
        "list for the one it missed. Picking one is `POST /transactions/{id}/transfer-partner`."
    ),
    responses={404: {"description": "Transaction not found"}},
)
async def list_transfer_candidates(
    transaction_id: str, db: AsyncSession = Depends(get_db)
) -> list[TransferCandidateRead]:
    txn = await db.get(Transaction, transaction_id)
    if txn is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Transaction not found")
    return [
        TransferCandidateRead(
            id=row.id,
            account_id=row.account_id,
            booking_date=row.booking_date,
            amount=stored(row.amount_minor, row.amount, twin_code(row.currency)),
            currency=row.currency,
            counterparty_name=row.counterparty_name,
            description=row.description,
            days_apart=days,
        )
        for row, days in await find_transfer_candidates(db, txn)
    ]
