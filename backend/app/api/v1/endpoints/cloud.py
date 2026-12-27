"""A Balance Cloud tenant's erase request (#2208), which a self-hosted box does not need.

`GET` and `POST /cloud/erase-request` are the tenant's own: the request to erase their account,
behind the step-up a backup download asks, recorded for the hosting side (`services/erase_request`).
Only in cloud mode; on a self-hosted box erasure is the operator's script, and the route is absent.
The waker's background status beside it is `cloud_status.py`, outside /api/v1.

A module of its own, not in the system endpoints: it does not reach the host, and that file is
guarded. Absent from the demo, as `/system` is.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, Form, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import _is_demo_subprocess, get_db
from app.api.v1.endpoints.auth import _client_ip, _user_agent
from app.api.v1.endpoints.system import _require_database_step_up
from app.core.config import get_settings
from app.schemas.cloud import EraseRequest
from app.services import auth_service, erase_request

logger = logging.getLogger(__name__)


async def _cloud_only() -> None:
    if _is_demo_subprocess() or get_settings().BALANCE_DEPLOYMENT != "cloud":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found.")


router = APIRouter(dependencies=[Depends(_cloud_only)])


@router.get(
    "/erase-request",
    response_model=EraseRequest,
    summary="Whether an erase of this account was requested",
    description="The moment of the tenant's erase request, or null. Only on a cloud tenant.",
    responses={404: {"description": "Not a cloud tenant"}},
)
async def get_erase_request() -> EraseRequest:
    return EraseRequest(requested_at=erase_request.requested_at())


@router.post(
    "/erase-request",
    response_model=EraseRequest,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Ask for this account to be erased",
    description=(
        "Records the request for the hosting side, which removes the instance, its data and its "
        "backups. A second request keeps the first moment. The form fields `current_password` and "
        "`totp_code` (the password alone while the account has no authenticator) are verified "
        "first; a refusal answers 403 and is written to the login audit."
    ),
    responses={403: {"description": "Password or authenticator code incorrect"}, 404: {"description": "Not a cloud tenant"}},
)
async def post_erase_request(
    request: Request,
    current_password: str | None = Form(None, max_length=256),
    totp_code: str | None = Form(None, max_length=8),
    db: AsyncSession = Depends(get_db),
) -> EraseRequest:
    user = await _require_database_step_up(request, db, current_password, totp_code, "erase_request_refused")
    moment = erase_request.record()
    logger.warning("Erase of this instance requested; the hosting side removes it.")
    # In the activity log beside the sign-ins, as the refusal is (`access.erase_requested`).
    await auth_service.record_audit(
        db, username=user.username if user else None, event="erase_requested", success=True,
        ip_address=_client_ip(request), user_agent=_user_agent(request),
    )
    await db.commit()
    return EraseRequest(requested_at=moment)
