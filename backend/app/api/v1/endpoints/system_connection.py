"""`GET /system/connection`: what the installer chose, read back for Settings -> System (#1814).

A module of its own beside `system.py`, and under the same gate: the `/system` prefix, the machine
token or a session (`require_api_token` on the include in `router.py`) and absent from the demo.
It only reads — `.env`, the certificate file, the settings and the passkey count.
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.demo import block_in_demo
from app.api.deps import get_db
from app.api.v1.endpoints.auth import _request_rp_id
from app.core.config import get_settings
from app.models.auth import AuthWebAuthnCredential
from app.schemas.system_connection import ConnectionCertificate, SystemConnection
from app.services.connection_status import (
    name_fits,
    proxies_outside_the_box,
    read_certificate,
    tls_cert_file,
    visit_bypasses_the_proxy,
    visit_name,
)

router = APIRouter(dependencies=[Depends(block_in_demo)])


@router.get(
    "/connection",
    response_model=SystemConnection,
    summary="How this installation is reached",
    description="Whether visitors come in directly or through a proxy, who does HTTPS (this "
    "installation with its own certificate, the proxy, or nobody), the passkey name and the number "
    "of passkeys, and whether a passkey can sign in from the address of this request. Read-only.",
)
async def get_connection(request: Request, db: AsyncSession = Depends(get_db)) -> SystemConnection:
    settings = get_settings()
    proxies = proxies_outside_the_box(settings.TRUSTED_PROXY_IPS)
    cert_file = tls_cert_file()
    certificate: ConnectionCertificate | None = None
    if cert_file:
        facts = read_certificate(cert_file)
        certificate = ConnectionCertificate(
            file=cert_file, readable=facts.readable, names=facts.names, expires_on=facts.expires_on
        )
    configured = settings.WEBAUTHN_RP_ID.strip().lower()  # as `_request_rp_id` reads it (#2146)
    if configured:
        visit = visit_name(request)
    else:
        # Without a configured name the one registration uses IS this visit's name.
        try:
            visit = _request_rp_id(request)
        except HTTPException:
            visit = ""
    count = (await db.execute(select(func.count()).select_from(AuthWebAuthnCredential))).scalar_one()
    misfit = bool(configured and visit and not name_fits(visit, configured, settings.WEBAUTHN_ORIGIN))
    notice: Literal["past_the_proxy", "mismatch", "cannot_add"] | None = None
    if visit_bypasses_the_proxy(request):
        notice = "past_the_proxy"
    elif misfit:
        notice = "mismatch" if count else "cannot_add"
    return SystemConnection(
        reach="proxy" if proxies else "direct",
        # A cloud tenant is told it sits behind a proxy, not the hosting side's network (#2245).
        proxies=[] if settings.BALANCE_DEPLOYMENT == "cloud" else proxies,
        https="local" if cert_file else ("proxy" if proxies else "none"),
        certificate=certificate,
        passkey_name=configured,
        visit_name=visit,
        passkey_count=count,
        passkey_name_mismatch=bool(count and misfit),
        passkey_notice=notice,
    )
