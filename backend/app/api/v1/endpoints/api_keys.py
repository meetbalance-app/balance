from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import _machine_token_ok, get_current_session, get_db, require_api_token
from app.api.v1.endpoints.auth import (
    _client_ip,
    _enforce_login_rate,
    _reissue_session,
    _security_event,
    _step_code_ok,
    _user_agent,
)
from app.core import security
from app.schemas.api_key import ApiKeyCreate, ApiKeyCreated, ApiKeyRead
from app.services import api_key_service, auth_service

router = APIRouter(prefix="/apikeys", tags=["api-keys"])


@router.post(
    "",
    response_model=ApiKeyCreated,
    status_code=status.HTTP_201_CREATED,
    summary="Create a named API key",
    description=(
        "Returns the plaintext key **once** in `plaintext_key`. "
        "Store it immediately — only the prefix will be visible afterwards. "
        "A key is made in a signed-in session only: the machine token and a named key make none. "
        "Once setup is complete, `current_password` and the current authenticator code in "
        "`totp_code` are verified first (a step-up, as for a new passkey). A refusal answers 403; "
        "a refused step-up and a new key are written to the login audit."
    ),
    responses={
        403: {"description": "Not a signed-in session, or the password or code is incorrect"}
    },
)
async def create_key(
    body: ApiKeyCreate,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
    _auth: None = Depends(require_api_token),
) -> ApiKeyCreated:
    """Create a named API key and return its plaintext value once.

    The plaintext key is returned only in this response; afterwards only the
    prefix is retained. A duplicate name yields a 409 conflict.
    """
    # A KEY SIGNS IN ON ITS OWN (#1584, the owner's decision of 26 September 2026): no password and
    # no code, for as long as it exists. So a key is made in a signed-in session only, behind the
    # step-up a new passkey asks for (#1353): braked by the login's rate limit, the code accepted
    # once, a refusal audited. The machine API_TOKEN cannot answer a step-up, so it makes no key,
    # before setup or after; neither does a named key. 403 where the passkey answers 401: this
    # route is called through the frontend's own request layer, which reads a 401 as an ended
    # session and shows the sign-in screen. Before setup there is no account to ask, and only
    # development and the demo leave the API open then.
    machine = _machine_token_ok(request)
    # The session is read before the user: its idle-window touch commits, and a touch it has to
    # roll back would expire a user loaded first.
    session = None if machine else await get_current_session(request, db)
    user = await auth_service.get_user(db)
    if machine or (user is not None and user.totp_enabled and session is None):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="An API key is made in a signed-in session, from Settings.",
        )
    if user is not None and user.totp_enabled:
        _enforce_login_rate(request, user.username)
        password_ok = body.current_password is not None and security.verify_password(
            user.password_hash, body.current_password
        )
        if not (
            password_ok
            and body.totp_code is not None
            and await _step_code_ok(db, user, body.totp_code)
        ):
            await auth_service.record_audit(
                db, username=user.username, event="api_key_create_refused", success=False,
                ip_address=_client_ip(request), user_agent=_user_agent(request),
            )
            await db.commit()
            _security_event(request, "step_up_refused", user.username, "api_key_create_refused")
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Password or authenticator code is incorrect.",
            )
    try:
        key, plaintext = await api_key_service.create_api_key(db, body)
    except HTTPException:
        raise
    except Exception as exc:
        if "UNIQUE constraint" in str(exc):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"An API key named '{body.name}' already exists.",
            ) from exc
        raise
    # A new way in is written down, as a new passkey is (#1584).
    await auth_service.record_audit(
        db, username=user.username if user else None, event="api_key_created", success=True,
        ip_address=_client_ip(request), user_agent=_user_agent(request),
    )
    if user is not None and user.totp_enabled:
        # A passed step-up renews the session token, as every step-up does (#1767).
        await _reissue_session(request, response, db, user)
    await db.commit()
    return ApiKeyCreated(
        **ApiKeyRead.model_validate(key).model_dump(),
        plaintext_key=plaintext,
    )


@router.get(
    "",
    response_model=list[ApiKeyRead],
    summary="List API keys",
)
async def list_keys(
    db: AsyncSession = Depends(get_db),
    _auth: None = Depends(require_api_token),
) -> list[ApiKeyRead]:
    """List all API keys with their metadata (name and prefix only, never the secret)."""
    keys = await api_key_service.list_api_keys(db)
    return [ApiKeyRead.model_validate(k) for k in keys]


@router.delete(
    "/{key_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete an API key",
)
async def delete_key(
    key_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    _auth: None = Depends(require_api_token),
) -> None:
    """Delete the API key with the given id; returns 404 if it does not exist."""
    deleted = await api_key_service.delete_api_key(db, key_id)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="API key not found."
        )
    # Revoking a way in is written down too (#1584), as deleting a passkey is.
    user = await auth_service.get_user(db)
    await auth_service.record_audit(
        db, username=user.username if user else None, event="api_key_deleted", success=True,
        ip_address=_client_ip(request), user_agent=_user_agent(request),
    )
    await db.commit()
