"""SimpleFIN Bridge routes (#1795): connect with the reader's own setup token, read where the
connection stands, sync now, and disconnect.

GET    /api/v1/simplefin/status   — the connection, its institutions and accounts, the bridge's errors
POST   /api/v1/simplefin/connect  — claim a setup token and store the access, encrypted
POST   /api/v1/simplefin/sync     — start a SimpleFIN sync in the background, in the one sync slot
POST   /api/v1/simplefin/accounts/{account_id}/link — the SimpleFIN account takes over a manual one
DELETE /api/v1/simplefin          — forget the access; the accounts and transactions stay

The demo has no bank surface (#1117): every route here answers 404 in the demo subprocess.
"""
from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import _is_demo_subprocess, get_db
from app.models.account import Account
from app.schemas.dashboard import SyncStatus
from app.schemas.simplefin import (
    SimpleFinAccountRead,
    SimpleFinConnectRequest,
    SimpleFinDisconnectRead,
    SimpleFinErrorRead,
    SimpleFinInstitutionRead,
    SimpleFinLinkCandidateRead,
    SimpleFinLinkedRead,
    SimpleFinLinkRequest,
    SimpleFinStatusRead,
)
from app.services import simplefin, simplefin_sync, sync_service
from app.services.activity_log import record_and_commit
from app.services.simplefin import SimpleFinError

logger = logging.getLogger(__name__)


async def _block_in_demo() -> None:
    """#1117: the demo is a sandbox for the data, and it has no bank connection to spend."""
    if _is_demo_subprocess():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found.")


router = APIRouter(dependencies=[Depends(_block_in_demo)])

# How each refusal answers: the code the screen maps to a sentence, and the HTTP status.
_STATUS_OF: dict[str, int] = {
    simplefin.SETUP_INVALID: status.HTTP_400_BAD_REQUEST,
    simplefin.SETUP_CLAIMED: status.HTTP_400_BAD_REQUEST,
    simplefin.DESTINATION_REFUSED: status.HTTP_400_BAD_REQUEST,
    simplefin.UNREACHABLE: status.HTTP_502_BAD_GATEWAY,
    simplefin.PROVIDER_ERROR: status.HTTP_502_BAD_GATEWAY,
    simplefin.ACCESS_REVOKED: status.HTTP_409_CONFLICT,
    simplefin.PAYMENT_REQUIRED: status.HTTP_502_BAD_GATEWAY,
    simplefin_sync.NOT_CONNECTED: status.HTTP_404_NOT_FOUND,
    simplefin_sync.ALREADY_CONNECTED: status.HTTP_409_CONFLICT,
    simplefin_sync.BUDGET_SPENT: status.HTTP_429_TOO_MANY_REQUESTS,
    simplefin_sync.UNREADABLE_ACCESS: status.HTTP_409_CONFLICT,
    simplefin_sync.BUSY: status.HTTP_409_CONFLICT,
    simplefin_sync.UNKNOWN_ACCOUNT: status.HTTP_404_NOT_FOUND,
    simplefin_sync.ALREADY_LINKED: status.HTTP_409_CONFLICT,
    simplefin_sync.NOT_MANUAL: status.HTTP_422_UNPROCESSABLE_CONTENT,
    simplefin_sync.OTHER_CURRENCY: status.HTTP_422_UNPROCESSABLE_CONTENT,
}


def _refused(exc: SimpleFinError) -> HTTPException:
    return HTTPException(
        status_code=_STATUS_OF.get(exc.code, status.HTTP_502_BAD_GATEWAY),
        detail={"code": exc.code, "message": str(exc)},
    )


def _moment(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


def _dict(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


async def _status(db: AsyncSession) -> SimpleFinStatusRead:
    from app.main import next_simplefin_run_at

    connected = await simplefin_sync.is_connected(db)
    state = await simplefin_sync.load_state(db) if connected else {}
    now = datetime.now(tz=UTC)
    known = _dict(state.get("accounts"))
    institutions = _dict(state.get("institutions"))
    stored: dict[str, Account] = {}
    if known:
        stored = {
            account.id: account
            for account in (await db.execute(select(Account).where(Account.id.in_(list(known))))).scalars()
        }

    # What the reader may link each account to (#1838): the manual accounts in its currency, until
    # it took one over.
    links = await simplefin_sync.load_links(db) if known else {}
    manual = await simplefin_sync.manual_accounts(db) if connected else []

    by_conn: dict[str, SimpleFinInstitutionRead] = {}
    names_by_sfin: dict[str, str] = {}
    for local_id, facts in known.items():
        account = stored.get(local_id)
        if account is None:
            continue
        facts = _dict(facts)
        names_by_sfin[str(facts.get("id"))] = account.name
        conn_id = str(facts.get("conn_id") or "")
        institution = _dict(institutions.get(conn_id))
        entry = by_conn.setdefault(
            conn_id,
            SimpleFinInstitutionRead(
                name=str(institution.get("name") or "SimpleFIN"), url=institution.get("url")
            ),
        )
        last = account.last_synced
        link = links.get(str(facts.get("id")))
        currency = (account.currency or "").upper()
        entry.accounts.append(
            SimpleFinAccountRead(
                account_id=local_id,
                name=account.name,
                currency=currency,
                last_synced=last.replace(tzinfo=UTC) if last is not None and last.tzinfo is None else last,
                linked=SimpleFinLinkedRead(
                    name=str(link.get("name") or account.name),
                    history_from=await simplefin_sync.history_from(db, local_id),
                )
                if link
                else None,
                link_candidates=[]
                if link
                else [
                    SimpleFinLinkCandidateRead(
                        account_id=candidate.account_id,
                        name=candidate.name,
                        transactions=candidate.transactions,
                        first_booking=candidate.first_booking,
                        last_booking=candidate.last_booking,
                    )
                    for candidate in manual
                    if candidate.currency == currency
                ],
            )
        )

    errors = [
        SimpleFinErrorRead(
            code=str(entry.get("code") or "gen"),
            message=str(entry.get("message") or ""),
            institution=_dict(institutions.get(str(entry.get("conn_id")))).get("name"),
            account_name=names_by_sfin.get(str(entry.get("account_id"))),
        )
        for entry in map(_dict, state.get("errors") or [])
        if entry
    ]
    revoked = _dict(state.get("revoked"))
    last_error = _dict(state.get("last_error"))
    return SimpleFinStatusRead(
        connected=connected,
        connected_at=_moment(state.get("connected_at")),
        revoked=bool(revoked),
        revoked_message=str(revoked.get("message")) if revoked else None,
        last_sync_at=_moment(state.get("last_sync_at")),
        last_error=str(last_error.get("message")) if last_error else None,
        errors=errors,
        institutions=sorted(by_conn.values(), key=lambda institution: institution.name.casefold()),
        history_complete=bool(state.get("history_done")),
        requests_last_day=simplefin_sync.DAILY_REQUEST_BUDGET - simplefin_sync.requests_left(state, now),
        request_budget=simplefin_sync.DAILY_REQUEST_BUDGET,
        next_request_at=simplefin_sync.next_request_at(state, now),
        next_sync_at=next_simplefin_run_at() if connected and not revoked else None,
        has_manual_accounts=bool(manual),
    )


@router.get(
    "/status",
    response_model=SimpleFinStatusRead,
    summary="SimpleFIN connection status",
    description=(
        "Whether a SimpleFIN Bridge access is stored, which institutions and accounts it syncs, "
        "when it last synced, and the bridge's last errors, cleaned. The access itself is never "
        "returned."
    ),
)
async def get_status(db: AsyncSession = Depends(get_db)) -> SimpleFinStatusRead:
    return await _status(db)


@router.post(
    "/connect",
    response_model=SimpleFinStatusRead,
    status_code=status.HTTP_201_CREATED,
    summary="Connect SimpleFIN Bridge",
    description=(
        "Claims the reader's own SimpleFIN setup token (one POST to the claim URL it carries) and "
        "stores the access URL it answers with, encrypted. The token works once. A 403 at the "
        "claim answers `simplefin.token_claimed`: the token may have leaked. One connection per "
        "installation; the first sync starts in the background when no other sync runs."
    ),
)
async def connect(
    body: SimpleFinConnectRequest,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
) -> SimpleFinStatusRead:
    try:
        state = await simplefin_sync.connect(db, body.setup_token)
    except SimpleFinError as exc:
        raise _refused(exc) from None
    await record_and_commit(
        db, kind="setting", event="setting.changed", detail={"keys": "simplefin", "count": 1}
    )
    from app.main import rearm_simplefin_job

    await rearm_simplefin_job(simplefin_sync.schedule_slot(state))
    if await sync_service.reserve_sync_run(phase="queued", message="Sync scheduled"):
        background_tasks.add_task(simplefin_sync.run_and_record, reserved=True, scheduled=False)
    return await _status(db)


@router.post(
    "/sync",
    response_model=SyncStatus,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Sync SimpleFIN now",
    description=(
        "Starts a SimpleFIN sync in the background, in the one sync slot an Enable Banking sync "
        "uses too, and returns 202 at once; `GET /sync/status` follows it. 409 while another sync "
        "runs or after SimpleFIN refused the access, 429 when the day's request budget is spent."
    ),
)
async def sync_now(
    background_tasks: BackgroundTasks, db: AsyncSession = Depends(get_db)
) -> SyncStatus:
    if not await simplefin_sync.is_connected(db):
        raise _refused(simplefin_sync.NotConnectedError())
    state = await simplefin_sync.load_state(db)
    revoked = state.get("revoked")
    if isinstance(revoked, dict):
        raise _refused(
            SimpleFinError(simplefin.ACCESS_REVOKED, str(revoked.get("message") or "SimpleFIN refused access."))
        )
    now = datetime.now(tz=UTC)
    if simplefin_sync.requests_left(state, now) <= 0:
        raise _refused(simplefin_sync.budget_spent_error(state, now))
    if not await sync_service.reserve_sync_run(phase="queued", message="Sync scheduled"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "simplefin.busy", "message": "A sync is already in progress."},
        )
    background_tasks.add_task(simplefin_sync.run_and_record, reserved=True, scheduled=False)
    current = sync_service.get_sync_status()
    return current.model_copy(update={"is_syncing": True})


@router.post(
    "/accounts/{account_id}/link",
    response_model=SimpleFinStatusRead,
    summary="Link a manual account to a SimpleFIN account",
    description=(
        "The SimpleFIN account `account_id` takes over the manual account `manual_account_id` "
        "(#1838): a statement imported by hand before the connection and the bank's own listing "
        "become one account, under the manual account's id, as the Enable Banking sync keeps the "
        "existing account with an equal IBAN. The SimpleFIN account's transactions and balance "
        "history move to it, it becomes a synced account with the bank's balance, every later sync "
        "writes to it, and a booking both sources brought stands behind the statement's row "
        "(the same-booking check). One transaction, in the one sync slot. It cannot be undone. "
        "404 for an account SimpleFIN does not sync or no account at all, 409 when this SimpleFIN "
        "account already took one over or a sync runs, 422 for an account that is not kept by hand "
        "or is in another currency."
    ),
)
async def link_account(
    account_id: str, body: SimpleFinLinkRequest, db: AsyncSession = Depends(get_db)
) -> SimpleFinStatusRead:
    from app.api.v1.endpoints.transactions import _invalidate_duplicate_cache

    try:
        await simplefin_sync.link_manual_account(db, account_id, body.manual_account_id)
    except SimpleFinError as exc:
        raise _refused(exc) from None
    _invalidate_duplicate_cache()
    await record_and_commit(
        db, kind="setting", event="setting.changed", detail={"keys": "simplefin", "count": 1}
    )
    return await _status(db)


@router.delete(
    "",
    response_model=SimpleFinDisconnectRead,
    summary="Disconnect SimpleFIN Bridge",
    description=(
        "Forgets the stored access and stops the scheduled SimpleFIN sync. The accounts and their "
        "transactions stay. Revoking the access at SimpleFIN Bridge is done there, by the reader."
    ),
)
async def disconnect(db: AsyncSession = Depends(get_db)) -> SimpleFinDisconnectRead:
    if not await simplefin_sync.disconnect(db):
        raise _refused(simplefin_sync.NotConnectedError())
    await record_and_commit(
        db, kind="setting", event="setting.changed", detail={"keys": "simplefin", "count": 1}
    )
    from app.main import rearm_simplefin_job

    await rearm_simplefin_job()
    return SimpleFinDisconnectRead(
        status="ok",
        message=(
            "The SimpleFIN access was forgotten; your accounts and transactions stay. Revoke the "
            "access at SimpleFIN Bridge too."
        ),
    )
