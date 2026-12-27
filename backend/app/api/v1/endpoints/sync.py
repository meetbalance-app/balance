"""
Sync endpoints.

GET  /api/v1/sync/connect          — start Enable Banking OAuth flow (returns redirect URL)
GET  /api/v1/sync/callback         — OAuth callback (captures code, creates session)
POST /api/v1/sync/trigger          — start a background sync
GET  /api/v1/sync/status           — current sync state + token expiry
POST /api/v1/sync/match-transfers  — rerun the internal-transfer algorithm
POST /api/v1/sync/recategorize     — rerun the categorization engine
"""
from __future__ import annotations

import asyncio
import logging
import re
import secrets
import time
from collections import deque
from datetime import UTC, date, datetime
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, status
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import _is_demo_subprocess, get_db
from app.core import region
from app.core.client_ip import network_key, resolve_client_ip
from app.core.config import eb_app_id_configured, get_settings
from app.core.redaction import redact_sensitive_text
from app.models.account import Account
from app.models.enable_banking_session import EnableBankingSession, EnableBankingSessionAccount
from app.schemas.dashboard import SyncStatus
from app.schemas.sync import (
    AspspListRead,
    BankSessionRead,
    CallbackRead,
    ConnectRead,
    DisconnectRead,
    SessionsListRead,
)
from app.services import simplefin_sync, sync_service
from app.services.categorization import recategorize_all
from app.services.database_backup import NoRoomForCopy
from app.services.enable_banking import (
    EnableBankingCertError,
    EnableBankingClient,
    EnableBankingError,
    EnableBankingNotConfiguredError,
)
from app.services.session_store import (
    get_session_accounts,
    load_sessions_db,
    remove_session_db,
    upsert_session_db,
)
from app.services.transfer_matcher import match_internal_transfers

logger = logging.getLogger(__name__)

# Per-client sliding window in-memory, keyed on the address the trusted frontend proxy names, not
# on the proxy's own (#2021). Sufficient for a single-instance deployment; with multiple workers you
# lose accuracy but the safety ceiling stays acceptable. No external dependency (Redis/slowapi)
# wanted for this self-hosted single-user setup.
_TRIGGER_RATE_LIMIT = 5
_TRIGGER_RATE_WINDOW_S = 60
_trigger_history: dict[str, deque[float]] = {}


def _client_key(request: Request) -> str:
    """What the brake counts a client under: an IPv6 one by its /48, an IPv4 one by its address
    (#2835), so an address stepped through its /64s gets no fresh budget."""
    return network_key(resolve_client_ip(request), ipv4_bits=32)


def _check_rate_limit(client_ip: str) -> bool:
    now = time.monotonic()
    cutoff = now - _TRIGGER_RATE_WINDOW_S
    # Item 3.5 — evict stale IP buckets so the dict does not grow unbounded.
    for ip in [ip for ip, hist in _trigger_history.items() if not hist or hist[-1] < cutoff]:
        if ip != client_ip:
            del _trigger_history[ip]
    history = _trigger_history.setdefault(client_ip, deque())
    while history and history[0] < cutoff:
        history.popleft()
    if len(history) >= _TRIGGER_RATE_LIMIT:
        return False
    history.append(now)
    return True


# /sync/connect issues a random nonce as `state` and stores it server-side
# briefly; /sync/callback verifies the returned state against that store.
# This prevents an attacker from exchanging their own auth code via the
# callback (CSRF). The `:batch` suffix encodes batch recovery mode.
_OAUTH_STATE_TTL_S = 900  # 15 min: ample for a bank authorisation
_BATCH_SUFFIX = ":batch"
_oauth_states: dict[str, tuple[float, str | None, str | None]] = {}  # nonce → (expiry, aspsp_name, aspsp_country)


def _issue_oauth_state(*, batch: bool, aspsp_name: str | None = None, aspsp_country: str | None = None) -> str:
    now = time.monotonic()
    for nonce in [n for n, data in _oauth_states.items() if data[0] < now]:
        del _oauth_states[nonce]
    nonce = secrets.token_urlsafe(32)
    _oauth_states[nonce] = (now + _OAUTH_STATE_TTL_S, aspsp_name, aspsp_country)
    return f"{nonce}{_BATCH_SUFFIX}" if batch else nonce


def _consume_oauth_state(state: str | None) -> tuple[bool, bool, str | None, str | None]:
    """Verify and consume an issued state. Returns (valid, batch_mode, aspsp_name, aspsp_country)."""
    if not state:
        return (False, False, None, None)
    batch = state.endswith(_BATCH_SUFFIX)
    nonce = state[: -len(_BATCH_SUFFIX)] if batch else state
    entry = _oauth_states.pop(nonce, None)
    if entry is None or entry[0] < time.monotonic():
        return (False, batch, None, None)
    return (True, batch, entry[1], entry[2])


_UUID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$",
    re.IGNORECASE,
)

# Some ASPSPs (e.g. PayPal) put a session to AUTHORIZED but deliver the
# account list slightly later. Poll briefly during the callback.
_CALLBACK_ACCOUNT_POLL_ATTEMPTS = 3
_CALLBACK_ACCOUNT_POLL_DELAY_SECONDS = 1.5


def _normalize_iban(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = "".join(value.split()).upper()
    return normalized or None


def _is_uuid_like(value: str | None) -> bool:
    return bool(value and _UUID_RE.match(value))


def _mask_identifier(value: str) -> str:
    """Build a readable masked label from a non-IBAN identifier.

    Email addresses (common for PayPal) are partially masked; other identifiers
    keep only the final 4 characters visible.
    """
    cleaned = value.strip()
    if not cleaned:
        return ""
    if "@" in cleaned:
        local, _, domain = cleaned.partition("@")
        masked_local = f"{local[0]}••" if local else "••"
        return f"{masked_local}@{domain}"
    if len(cleaned) <= 4:
        return cleaned
    return f"••{cleaned[-4:]}"


def _extract_alt_identification(raw: object) -> str | None:
    """Build a readable label for accounts without an IBAN (for example PayPal).

    Looks for non-IBAN identifiers in ``all_account_ids`` or ``account_id`` and
    returns a masked label such as ``"BBAN ••3456"`` or ``"j••@mail.com"``.
    """
    if not isinstance(raw, dict):
        return None

    all_ids = raw.get("all_account_ids")
    if isinstance(all_ids, list):
        for item in all_ids:
            if not isinstance(item, dict):
                continue
            scheme = str(item.get("scheme_name") or "").upper()
            ident = item.get("identification")
            if scheme and scheme != "IBAN" and ident:
                masked = _mask_identifier(str(ident))
                return f"{scheme} {masked}".strip() if masked and "@" not in masked else masked or scheme

    account_id = raw.get("account_id")
    if isinstance(account_id, dict):
        for key, value in account_id.items():
            if key == "iban" or not value:
                continue
            masked = _mask_identifier(str(value))
            label = str(key).upper()
            return f"{label} {masked}".strip() if masked and "@" not in masked else masked or label

    return None


async def _missing_nonmanual_accounts(
    db: AsyncSession,
    sessions: list[dict],
) -> list[Account]:
    represented_account_ids: set[str] = set()
    represented_ibans: set[str] = set()

    for session in sessions:
        for acc in get_session_accounts(session):
            uid_value = str(acc.get("uid") or "")
            if uid_value:
                represented_account_ids.add(uid_value)

            normalized_iban = _normalize_iban(acc.get("iban"))
            if normalized_iban is not None:
                represented_ibans.add(normalized_iban)

    for linked_ids in (await _hash_linked_account_ids(db, sessions)).values():
        represented_account_ids.update(linked_ids)
    # An account SimpleFIN syncs has its link there (#1795): it is not one a bank consent lost.
    represented_account_ids.update(await simplefin_sync.account_ids(db))

    result = await db.execute(
        select(Account).where(
            Account.is_manual.is_(False),
            Account.is_active.is_(True),
        )
    )
    accounts = result.scalars().all()

    missing: list[Account] = []
    for account in accounts:
        account_id_str = str(account.id)
        normalized_iban = _normalize_iban(account.iban)

        if account_id_str in represented_account_ids:
            continue
        if normalized_iban is not None and normalized_iban in represented_ibans:
            continue

        missing.append(account)

    return missing


async def _count_missing_nonmanual_accounts(
    db: AsyncSession,
    sessions: list[dict],
) -> int:
    return len(await _missing_nonmanual_accounts(db, sessions))


async def _hash_linked_account_ids(
    db: AsyncSession,
    sessions: list[dict],
) -> dict[str, set[str]]:
    """Per entry uid of the open sessions: the ids of stored session entries — any session, the
    closed ones included — that carry the same `identification_hash`.

    An account without an IBAN (PayPal identifies by e-mail) has no other key that survives a
    consent: the row an earlier consent created keeps its id, the new consent lists the same
    account under a new uid, and `_upsert_accounts` folds the two by this hash (#1179). The
    panel and the missing-count read the same key here, or the folded row is listed a second
    time as "local only" and the counter says a link has run out that has not.
    """
    hashes_by_uid: dict[str, set[str]] = {}
    for session in sessions:
        for acc in get_session_accounts(session):
            uid_value = str(acc.get("uid") or "")
            hashes = set(_extract_identification_hashes(acc.get("raw")))
            if uid_value and hashes:
                hashes_by_uid[uid_value] = hashes
    if not hashes_by_uid:
        return {}
    all_hashes: set[str] = set().union(*hashes_by_uid.values())
    hash_column = EnableBankingSessionAccount.raw_payload["identification_hash"].as_string()
    rows = (
        await db.execute(
            select(
                EnableBankingSessionAccount.uid,
                EnableBankingSessionAccount.account_id,
                hash_column,
            ).where(hash_column.in_(all_hashes))
        )
    ).all()
    ids_by_hash: dict[str, set[str]] = {}
    for row_uid, row_account_id, row_hash in rows:
        ids_by_hash.setdefault(str(row_hash), set()).update({row_uid, row_account_id or row_uid})
    return {
        uid_value: set().union(*(ids_by_hash.get(h, set()) for h in hashes))
        for uid_value, hashes in hashes_by_uid.items()
    }


def _attach_single_missing_account_metadata(
    session_data: dict,
    missing_account: Account,
) -> None:
    """Hydrate opaque single-account callback payload with known missing IBAN.

    Some providers return only account UID/hash in callback/session payloads.
    If exactly one non-manual active account is still missing, we can
    deterministically enrich this single-account payload to avoid stuck
    ``database_only`` reconnect state.
    """
    account_entries = get_session_accounts(session_data)
    if len(account_entries) != 1:
        return

    current_iban = _normalize_iban(account_entries[0].get("iban"))
    if current_iban and not _is_uuid_like(current_iban):
        return

    raw_accounts = session_data.get("accounts")
    if not isinstance(raw_accounts, list) or len(raw_accounts) != 1:
        return

    first = raw_accounts[0]
    if isinstance(first, str):
        hydrated = {
            "uid": first,
            "name": missing_account.name,
            "account_id": {"iban": missing_account.iban},
            "currency": missing_account.currency,
        }
        session_data["accounts"] = [hydrated]
        session_data["accounts_data"] = [dict(hydrated)]
        return

    if not isinstance(first, dict):
        return

    account_id = first.get("account_id")
    if not isinstance(account_id, dict):
        account_id = {}
    account_id["iban"] = missing_account.iban
    first["account_id"] = account_id

    current_name = first.get("name")
    if not isinstance(current_name, str) or not current_name.strip() or _is_uuid_like(current_name.strip()):
        first["name"] = missing_account.name

    if not first.get("currency"):
        first["currency"] = missing_account.currency

    session_data["accounts_data"] = [first]


def _extract_identification_hashes(account_data: dict | None) -> list[str]:
    if not isinstance(account_data, dict):
        return []

    single_hash = account_data.get("identification_hash")
    if isinstance(single_hash, str) and single_hash:
        return [single_hash]
    return []

async def _block_in_demo() -> None:
    """#1117: the demo subprocess inherits the operator's Enable Banking app-id and certificate,
    and `enforce_auth` lets everyone in there — so this router, which would spend that key at
    the bank, does not exist in the demo. 404 like `/system/*`, and for the same reason: a public
    sandbox is a sandbox for the data, not for the operator's credentials."""
    if _is_demo_subprocess():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found.")


router = APIRouter(dependencies=[Depends(_block_in_demo)])


def _sync_error(code: str, message: str) -> dict[str, str]:
    return {"code": code, "message": message}


async def _private_key_readable() -> None:
    """#1099: the two entry routes build the client OUTSIDE their `try`, so an unreadable key file
    was a 500 with a traceback where the docs promised a coded error. Building one here — the
    constructor checks the app id (#2251) and reads the file, nothing else — turns that into a 400
    that names the setting."""
    try:
        EnableBankingClient()
    except EnableBankingNotConfiguredError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=_not_configured()
        ) from exc
    except EnableBankingCertError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=_sync_error("sync.cert_missing", str(exc)),
        ) from exc


def _not_configured() -> dict[str, str]:
    """No Enable Banking app id, or only the placeholder (#2251): a setting on this machine, a 400
    that says where to enter it, and nothing sent to Enable Banking."""
    return _sync_error(
        "sync.not_configured",
        "Enable Banking is not configured: enter the app ID under Settings → Enable Banking.",
    )


def _refused_by_provider(exc: EnableBankingError) -> HTTPException:
    """#1106: a 401 or 403 from Enable Banking on a call that carries nothing but our signature means
    the key and the app-id do not belong together — measured on the maintainer's dev box, 2,540
    times since August: `401 {"code":401,"message":"Wrong signature"}` on every call from a key
    that is not the one behind the certificate registered under the app-id. That is a setting on
    this machine, not a provider outage, and it gets its own code with the provider's own words in
    the sentence; every other refusal stays the 502 `sync.provider_error` it always was."""
    if exc.status_code in (401, 403):
        app_id = (get_settings().ENABLE_BANKING_APP_ID or "").strip()
        masked = f"****{app_id[-4:]}" if app_id else "(not set)"
        return HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=_sync_error(
                "sync.key_rejected",
                f"Enable Banking did not accept the signature for app-id {masked} ({exc}): the "
                "uploaded key does not belong to the certificate registered under that app-id. "
                "Under Settings → Enable Banking, upload the matching key or set the app-id the "
                "certificate belongs to.",
            ),
        )
    return HTTPException(
        status_code=status.HTTP_502_BAD_GATEWAY,
        detail=_sync_error("sync.provider_error", str(exc)),
    )


def _failed_return(detail: dict[str, str], *, redirect: bool) -> JSONResponse | RedirectResponse:
    """A bank return that links nothing (#1102). With `redirect` the browser lands on the
    callback page with `?failed=<code>`, and that page tells the dialog over the connect channel
    — the same channel `connected` travels on; without it, a 400 carrying the same code."""
    if redirect:
        return RedirectResponse(url=f"/connected?failed={quote(detail['code'])}", status_code=303)
    return JSONResponse(status_code=status.HTTP_400_BAD_REQUEST, content={"detail": detail})


async def _run_sync() -> None:
    """Background task wrapper with its own DB session.

    The request-bound session may already be closed while sync continues.
    """
    from app.api.v1.endpoints.transactions import _invalidate_duplicate_cache
    from app.core.database import AsyncSessionLocal
    from app.services.activity_log import record_and_commit
    from app.services.sync_history import announce_failed_round, record_sync_outcome

    # THE ONE BUTTON SYNCS EVERY BANK CONNECTION (#1795). An install that reaches its banks through
    # SimpleFIN alone has no Enable Banking session, and the button would run a round that can only
    # fail: the SimpleFIN round takes the slot this route reserved instead. With both linked, the
    # SimpleFIN round follows once the Enable Banking round has let the slot go.
    async with AsyncSessionLocal() as probe:
        simplefin_on = await simplefin_sync.is_active(probe)
        enable_banking_on = not simplefin_on or (
            eb_app_id_configured(get_settings().ENABLE_BANKING_APP_ID)
            and bool(await load_sessions_db(probe))
        )
    if not enable_banking_on:
        await simplefin_sync.run_and_record(reserved=True, scheduled=False)
        return

    async with AsyncSessionLocal() as session:
        try:
            outcome = await sync_service.sync_all_accounts(session, sync_reserved=True)
            _invalidate_duplicate_cache()
        except EnableBankingError as exc:
            logger.exception("Background sync failed due to provider error.")
            await record_and_commit(
                session, kind="sync", event="sync.failed",
                detail={"error": redact_sensitive_text(str(exc), max_length=200)}, failed=True,
            )
            await announce_failed_round(session, "Enable Banking")
        except SQLAlchemyError as exc:
            logger.exception("Background sync failed due to database error.")
            await record_and_commit(
                session, kind="sync", event="sync.failed",
                detail={"error": redact_sensitive_text(str(exc), max_length=200)}, failed=True,
            )
            await announce_failed_round(session, "Enable Banking")
        except Exception as exc:
            logger.exception("Background sync failed due to unexpected error.")
            await record_and_commit(
                session, kind="sync", event="sync.failed",
                detail={"error": redact_sensitive_text(str(exc), max_length=200)}, failed=True,
            )
            await announce_failed_round(session, "Enable Banking")
        else:
            # THE LOG SAYS WHAT HAPPENED, in the reader's words (activity log, 19 September 2026):
            # the button pressed, how many accounts and transactions, or the error that stopped it.
            # One definition with the scheduled job (#1296): a round that synced no account while a
            # bank is linked is a failure, though `sync_all_accounts` returned rather than raised.
            await record_sync_outcome(session, outcome, scheduled=False)
    if simplefin_on and await sync_service.reserve_sync_run(phase="queued", message="Sync scheduled"):
        await simplefin_sync.run_and_record(reserved=True, scheduled=False)



@router.get(
    "/list-aspsps",
    response_model=AspspListRead,
    summary="List available banks",
    description="Returns banks that can be linked via Enable Banking (AIS only, filtered by PSU type).",
    dependencies=[Depends(_private_key_readable)],
)
async def list_aspsps(
    country: str | None = Query(
        default=None,
        description="Country (2-letter ISO); omitted, the installation's when Enable Banking covers it, else NL.",
    ),
    psu_type: str = Query(default="personal", description="PSU type filter ('personal' or 'business')."),
) -> AspspListRead:
    """List banks that can be linked via Enable Banking (AIS only, filtered by PSU type)."""
    country = country or region.enable_banking_country()
    async with EnableBankingClient() as client:
        try:
            # Pass service=AIS to exclude PIS-only banks, and psu_type so the API
            # pre-filters by account type (avoids showing banks not usable for the
            # selected psu_type).
            data = await client._get(
                "/aspsps", country=country, psu_type=psu_type, service="AIS"
            )
        except EnableBankingError as e:
            raise _refused_by_provider(e) from e
    aspsps = data.get("aspsps", data) if isinstance(data, dict) else data
    names: list[str] = []
    seen: set[str] = set()
    # The bank's own consent maximum, in days, beside its name (#1038) — null when the bank does
    # not say. `connect` asks the client for it again at link time; this is for the screen.
    consent_days: dict[str, int | None] = {}
    for a in aspsps:
        name = a.get("name")
        if not name or name in seen:
            continue
        names.append(name)
        seen.add(name)
        seconds = a.get("maximum_consent_validity")
        consent_days[name] = max(1, int(seconds // 86400)) if isinstance(seconds, int | float) and seconds > 0 else None
    return AspspListRead(country=country, aspsps=names, consent_days=consent_days)


@router.get(
    "/connect",
    response_model=ConnectRead,
    summary="Start Enable Banking OAuth flow",
    description=(
        "Returns a URL. Open that URL in your browser to link your bank account. "
        "Use ?aspsp_name=&aspsp_country= to choose the bank. "
        "Send ?redirect=true to redirect immediately."
    ),
    dependencies=[Depends(_private_key_readable)],
)
async def connect(
    aspsp_name: str = Query(default="ABN AMRO", description="Bank name"),
    aspsp_country: str = Query(default="NL", description="Country (2-letter ISO)"),
    redirect: bool = Query(default=False, description="Redirect directly to the bank"),
    batch: bool = Query(default=False, description="Batch recovery mode for missing links"),
    psu_type: str = Query(default="personal", description="PSU type: 'personal' or 'business'. Per the Enable Banking spec a mismatch causes inability to see accounts."),
) -> ConnectRead | RedirectResponse:
    """Start the Enable Banking OAuth flow and return the bank authorisation URL."""
    settings = get_settings()

    # After the non-root/loopback hardening the backend binds 127.0.0.1 only, so an Enable
    # Banking redirect URL that still points at the backend port :8000 can never be reached by
    # the user's browser — the callback would fail with a bare "connection refused" the app
    # never sees. Catch it here, BEFORE redirecting to the bank, with an actionable in-app error.
    # Only in production: local dev may legitimately reach :8000 directly.
    if (
        getattr(settings, "ENVIRONMENT", "development").lower() == "production"
        and ":8000/" in settings.ENABLE_BANKING_REDIRECT_URL
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=_sync_error(
                "sync.redirect_url_outdated",
                "The Enable Banking redirect URL still points at port :8000, which is no longer "
                "reachable from your browser since the security update. Change it to your "
                "dashboard's :3000 address under Settings → Enable Banking, then register that exact "
                "URL in your Enable Banking application. See docs/self-hosting/enable-banking.md.",
            ),
        )

    oauth_state = _issue_oauth_state(batch=batch, aspsp_name=aspsp_name, aspsp_country=aspsp_country)

    async with EnableBankingClient() as client:
        try:
            auth_url = await client.start_auth(
                aspsp_name=aspsp_name,
                aspsp_country=aspsp_country,
                redirect_url=settings.ENABLE_BANKING_REDIRECT_URL,
                state=oauth_state,
                psu_type=psu_type,
            )
        except EnableBankingError as e:
            raise _refused_by_provider(e) from e

    if redirect:
        return RedirectResponse(url=auth_url)
    return ConnectRead(auth_url=auth_url, message="Open this URL in your browser.")


@router.get(
    "/callback",
    response_model=CallbackRead,
    response_model_exclude_none=True,
    summary="OAuth callback — link bank account",
    description="Called automatically by Enable Banking after authorisation.",
)
async def callback(
    # `Annotated` rather than `= Query(...)`: the hardening tests call this function directly,
    # and a `Query` default is then a truthy FieldInfo where the code reads `error or not code`.
    code: Annotated[str | None, Query(description="Auth code from Enable Banking")] = None,
    error: Annotated[str | None, Query(description="What the bank returned instead of a code")] = None,
    redirect: bool = Query(default=True, description="Redirect back to dashboard"),
    batch: bool = Query(default=False, description="Batch recovery mode"),
    state: str | None = Query(default=None, description="OAuth state"),
    db: AsyncSession = Depends(get_db),
) -> CallbackRead | JSONResponse | RedirectResponse:
    """Handle the Enable Banking OAuth callback: exchange the code and create a session."""
    settings = get_settings()

    # Item 1.4 — verify the OAuth state against a server-side issued nonce
    # before exchanging a code (CSRF protection on the connect flow).
    state_valid, state_batch, state_aspsp_name, state_aspsp_country = _consume_oauth_state(state)
    if not state_valid:
        logger.warning("OAuth callback rejected: invalid or expired state.")
        return _failed_return(
            _sync_error(
                "sync.invalid_oauth_state",
                "Invalid or expired OAuth state. Please restart the connection flow.",
            ),
            redirect=redirect,
        )
    # The bank came back with an error instead of a code (#1102): the reader cancelled on the
    # bank's page, or the bank refused. The state is consumed above, so the link is closed, and
    # the dialog that started it hears `failed` from the callback page instead of spinning.
    if error or not code:
        logger.warning("OAuth callback without a code: error=%s", (error or "(none)")[:64])
        return _failed_return(
            _sync_error(
                "sync.bank_declined",
                "The bank returned without an authorization code. Start again from Link bank.",
            ),
            redirect=redirect,
        )

    # Ensure legacy file sessions are imported into the DB before adding a new
    # callback session; otherwise the batch counter can be too high.
    sessions_before = await load_sessions_db(
        db,
        fallback_file=settings.ENABLE_BANKING_SESSION_FILE,
    )

    missing_before = await _missing_nonmanual_accounts(db, sessions_before)

    try:
        eb_client = EnableBankingClient()
    except EnableBankingNotConfiguredError:
        # The app id went away between the link and the return (#2251): the code cannot be
        # exchanged.
        return _failed_return(_not_configured(), redirect=redirect)
    async with eb_client as client:
        try:
            session_data = await client.create_session(code)
        except EnableBankingError as e:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=_sync_error("sync.provider_error", str(e)),
            ) from e

        session_id = str(session_data.get("session_id") or "")
        if not session_id:
            # Item 3.7 — no session_id means a corrupt/empty response.
            # Better to fail immediately than persist a half session without an ID.
            # Log only the shape of the response (its keys), never the payload itself:
            # a create_session body carries accounts, owner names and IBANs, and this
            # error path runs precisely when the response is malformed/unexpected.
            logger.error(
                "Enable Banking callback: create_session returned no session_id. keys=%s",
                sorted(session_data) if isinstance(session_data, dict) else type(session_data).__name__,
            )
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=_sync_error(
                    "sync.invalid_provider_payload",
                    "Enable Banking did not return a valid session_id.",
                ),
            )
        try:
            refreshed = await client.get_session(session_id)
        except EnableBankingError:
            logger.warning(
                "Could not refresh session %s immediately after callback.",
                session_id,
            )
        else:
            original_accounts = session_data.get("accounts", [])
            original_accounts_data = session_data.get("accounts_data", [])
            session_data.update(refreshed)
            refreshed_accounts = refreshed.get("accounts", [])
            if original_accounts and (
                not refreshed_accounts or all(isinstance(a, str) for a in refreshed_accounts)
            ):
                # POST /sessions delivered the full AccountResource list — IBAN, name,
                # identification_hash — exactly once. GET /sessions/{id} returns `accounts`
                # as uid strings (and `accounts_data` as uid + hash), or nothing at all, and
                # either one used to overwrite the POST list here: the session was stored
                # without an IBAN, the panel showed the uid and "never synced", and the
                # stored account it belongs to counted as missing (#1176). Same guard as the
                # refresh in `sync_all_accounts`.
                session_data["accounts"] = original_accounts
                if original_accounts_data and not refreshed.get("accounts_data"):
                    session_data["accounts_data"] = original_accounts_data

        # Some ASPSPs (e.g. PayPal) put the session to AUTHORIZED but deliver
        # the account list only a moment later. Poll briefly before persisting
        # an empty session — otherwise the link gets stuck on "reconnect needed"
        # with no accounts to sync.
        if str(session_data.get("status") or "").upper() == "AUTHORIZED" and not get_session_accounts(
            session_data
        ):
            for attempt in range(_CALLBACK_ACCOUNT_POLL_ATTEMPTS):
                await asyncio.sleep(_CALLBACK_ACCOUNT_POLL_DELAY_SECONDS)
                try:
                    polled = await client.get_session(session_id)
                except EnableBankingError:
                    break
                if get_session_accounts(polled):
                    session_data.update(polled)
                    logger.info(
                        "Session %s returned %d account(s) after poll attempt %d.",
                        session_id,
                        len(get_session_accounts(session_data)),
                        attempt + 1,
                    )
                    break
            else:
                logger.warning(
                    "Session %s remains AUTHORIZED with no accounts after %d polls "
                    "(ASPSP=%s). User must reconnect.",
                    session_id,
                    _CALLBACK_ACCOUNT_POLL_ATTEMPTS,
                    (session_data.get("aspsp") or {}).get("name"),
                )

    if len(missing_before) == 1:
        _attach_single_missing_account_metadata(session_data, missing_before[0])

    # Reconnect deduplication: close any existing AUTHORIZED session for the same
    # ASPSP (bank name + country) before inserting the new one.  This prevents
    # duplicate sessions when a user re-connects bunq or any other bank.
    new_aspsp = session_data.get("aspsp") or {}
    new_aspsp_name = new_aspsp.get("name") or state_aspsp_name
    new_aspsp_country = new_aspsp.get("country") or state_aspsp_country
    new_session_id = session_data.get("session_id")
    if new_aspsp_name and new_aspsp_country:
        dup_result = await db.execute(
            select(EnableBankingSession).where(
                EnableBankingSession.aspsp_name == new_aspsp_name,
                EnableBankingSession.aspsp_country == new_aspsp_country,
                EnableBankingSession.session_id != new_session_id,
                EnableBankingSession.closed.is_(False),
            )
        )
        # ONLY WHAT THE NEW CONSENT MAKES REDUNDANT (#1177). Some banks grant one account per
        # consent (ABN AMRO), and the panel says "repeat the restore until the counter reaches
        # 0" — while this loop closed every open session of the bank, so each round undid the
        # previous one and the counter never fell below N−1 (measured on the maintainer's
        # install, 4 and 15 September 2026). An old session is closed when every account it
        # holds is in the new session (identification_hash, else IBAN) or when its consent has
        # already run out; one that still holds another account stays open.
        new_entries = get_session_accounts(session_data)
        new_hashes = {
            ident_hash
            for entry in new_entries
            for ident_hash in _extract_identification_hashes(entry.get("raw"))
        }
        new_ibans = {
            normalized
            for entry in new_entries
            if (normalized := _normalize_iban(entry.get("iban"))) is not None
        }
        now_utc = datetime.now(UTC).replace(tzinfo=None)
        for old_session in dup_result.scalars().all():
            old_rows = (
                await db.execute(
                    select(EnableBankingSessionAccount).where(
                        EnableBankingSessionAccount.session_id == old_session.session_id
                    )
                )
            ).scalars().all()
            old_valid_until = old_session.valid_until
            if old_valid_until is not None and old_valid_until.tzinfo is not None:
                old_valid_until = old_valid_until.astimezone(UTC).replace(tzinfo=None)
            expired = old_valid_until is not None and old_valid_until <= now_utc
            covered = all(
                bool(set(_extract_identification_hashes(row.raw_payload)) & new_hashes)
                or _normalize_iban(row.iban) in new_ibans
                for row in old_rows
            )
            if not expired and not covered:
                logger.info(
                    "Reconnect: keeping session %s for %s/%s — it holds an account the new session %s does not",
                    old_session.session_id,
                    new_aspsp_name,
                    new_aspsp_country,
                    new_session_id,
                )
                continue
            logger.info(
                "Reconnect: closing stale session %s for %s/%s in favour of new session %s",
                old_session.session_id,
                new_aspsp_name,
                new_aspsp_country,
                new_session_id,
            )
            old_session.closed = True
            old_session.authorized = False

    await upsert_session_db(db, session_data)
    n_accounts = len(session_data.get("accounts", []))
    sessions = await load_sessions_db(
        db,
        fallback_file=settings.ENABLE_BANKING_SESSION_FILE,
    )
    sessions_total = len(sessions)

    batch_mode = batch or state_batch

    remaining: int | None = None
    if batch_mode:
        remaining = await _count_missing_nonmanual_accounts(db, sessions)

    await db.commit()

    if redirect:
        if batch_mode and remaining is not None:
            return RedirectResponse(
                url=f"/connected?batch=1&remaining={remaining}",
                status_code=303,
            )
        return RedirectResponse(url="/connected", status_code=303)

    return CallbackRead(
        status="ok",
        message=f"Session created. {n_accounts} account(s) linked. Total linked: {sessions_total}.",
        session_id=session_data.get("session_id"),
        accounts=session_data.get("accounts", []),
        total_sessions=sessions_total,
        remaining=remaining,
    )


@router.get(
    "/list-sessions",
    response_model=SessionsListRead,
    summary="List linked accounts",
    description="Returns all Enable Banking-linked sessions with their accounts, sync status and token expiry.",
)
async def list_sessions(
    db: AsyncSession = Depends(get_db),
) -> SessionsListRead:
    """List all linked Enable Banking sessions with their accounts, sync status and token expiry."""
    # Item 3.4 — read-only GET: the one-time legacy bootstrap happens at
    # application startup (see app.main lifespan), so no file-import/commit here.
    sessions = await load_sessions_db(db)

    represented_account_ids: set[str] = set()
    represented_ibans: set[str] = set()
    hash_linked = await _hash_linked_account_ids(db, sessions)
    stored_rows = (
        await db.execute(
            select(Account.id, Account.iban).where(
                Account.is_manual.is_(False),
                Account.is_active.is_(True),
            )
        )
    ).all()
    stored_active_ids = {row_id for row_id, _ in stored_rows}
    stored_id_by_iban = {
        normalized: row_id
        for row_id, row_iban in stored_rows
        if (normalized := _normalize_iban(row_iban)) is not None
    }

    # Build an alias map from identification_hash -> account metadata so that
    # opaque UUID entries can still display a readable IBAN.
    hash_alias_map: dict[str, dict[str, str]] = {}
    for session in sessions:
        for acc in get_session_accounts(session):
            iban = acc.get("iban")
            if not iban or _UUID_RE.match(str(iban)):
                continue
            raw = acc.get("raw")
            for ident_hash in _extract_identification_hashes(raw):
                hash_alias_map[ident_hash] = {
                    "iban": iban,
                    "name": acc.get("name") or "",
                }

    result = []
    for s in sessions:
        accounts = []
        reconnect_required = False
        for acc in get_session_accounts(s):
            uid_value = str(acc.get("uid") or "")
            if uid_value:
                represented_account_ids.add(uid_value)

            iban = acc.get("iban")
            name = acc.get("name")

            if not iban or _UUID_RE.match(str(iban)):
                raw = acc.get("raw")
                for ident_hash in _extract_identification_hashes(raw):
                    alias = hash_alias_map.get(ident_hash)
                    if alias is None:
                        continue
                    iban = alias.get("iban") or iban
                    if not name or _UUID_RE.match(str(name)) or name == acc.get("uid"):
                        name = alias.get("name") or name
                    break

            visible_iban = None if (not iban or _UUID_RE.match(str(iban))) else iban

            # Non-IBAN providers (e.g. PayPal) identify accounts via a different
            # scheme (email/PAN/BBAN). Build a readable label so the account
            # remains visible without showing the opaque UUID.
            alt_identification = None
            if visible_iban is None:
                alt_identification = _extract_alt_identification(acc.get("raw"))

            # THE STORED ROW THIS ENTRY STANDS FOR (#1179): its own uid when a row carries it,
            # else the row an earlier consent created for the same account (by hash), else the
            # row with its IBAN. The frontend reads the name and the sync date from it; an entry
            # without an IBAN had nothing to match on and read "never synced" beside a row that
            # synced this morning.
            linked_ids = hash_linked.get(uid_value, set())
            represented_account_ids.update(linked_ids)
            stored_id = next(
                (cid for cid in [uid_value, *sorted(linked_ids)] if cid in stored_active_ids),
                None,
            )
            if stored_id is None:
                normalized_visible = _normalize_iban(visible_iban)
                if normalized_visible is not None:
                    stored_id = stored_id_by_iban.get(normalized_visible)

            accounts.append(
                {
                    "uid": uid_value,
                    "name": name,
                    "iban": visible_iban,
                    "identification": alt_identification,
                    "account_id": stored_id,
                }
            )

            normalized_iban = _normalize_iban(accounts[-1]["iban"])
            if normalized_iban is not None:
                represented_ibans.add(normalized_iban)

            # Reconnect is only needed when there is no usable identification at
            # all (no IBAN, no alternative identification, and no uid). A missing
            # IBAN alone is no longer a reason for "reconnect needed".
            if not accounts[-1]["iban"] and not alt_identification and not uid_value:
                reconnect_required = True

        if not accounts:
            reconnect_required = True

        # Authorised by the bank with no accounts (e.g. PayPal without a balance account) is a
        # bank/consent limitation, not a local "reconnect" problem.
        status_value = str(s.get("status") or "").upper()
        no_accounts_from_bank = not accounts and status_value == "AUTHORIZED"
        # A session the bank no longer authorizes is one the sync skips (#1972): it asks for a new link.
        if status_value and status_value != "AUTHORIZED":
            reconnect_required = True

        result.append({
            "session_id": s.get("session_id"),
            "accounts": accounts,
            "valid_until": s.get("access", {}).get("valid_until") or s.get("valid_until"),
            "reconnect_required": reconnect_required,
            "no_accounts_from_bank": no_accounts_from_bank,
            "aspsp_name": (s.get("aspsp") or {}).get("name"),
            "aspsp_country": (s.get("aspsp") or {}).get("country"),
            "psu_type": s.get("psu_type") or "personal",
            "can_disconnect": True,
            "source": "session",
        })

    # The accounts SimpleFIN syncs are listed on its own screen, not as a lost consent (#1795).
    represented_account_ids.update(await simplefin_sync.account_ids(db))
    db_accounts_result = await db.execute(
        select(Account)
        .where(
            Account.is_manual.is_(False),
            Account.is_active.is_(True),
        )
        .order_by(Account.is_active.desc(), Account.updated_at.desc())
    )
    db_accounts = db_accounts_result.scalars().all()

    for account in db_accounts:
        account_id = str(account.id)
        normalized_iban = _normalize_iban(account.iban)

        if account_id in represented_account_ids:
            continue
        if normalized_iban is not None and normalized_iban in represented_ibans:
            continue

        safe_name = account.name
        if not safe_name or _UUID_RE.match(str(safe_name)):
            safe_name = "Unknown account"

        visible_iban = account.iban
        if _UUID_RE.match(str(visible_iban)):
            visible_iban = None

        result.append(
            {
                "session_id": f"db-only:{account_id}",
                "accounts": [
                    {
                        "uid": account_id,
                        "name": safe_name,
                        "iban": visible_iban,
                        "identification": None,
                        "account_id": account_id,
                    }
                ],
                "valid_until": None,
                "reconnect_required": True,
                "no_accounts_from_bank": False,
                "aspsp_name": None,
                "aspsp_country": None,
                "can_disconnect": False,
                "source": "database_only",
            }
        )
    # Validated on the way out (#1030): a key this route stops sending, or sends in another shape,
    # is a 500 here rather than a silent drift into the dialog that types it by hand.
    return SessionsListRead(sessions=[BankSessionRead(**entry) for entry in result], total=len(result))


@router.delete(
    "/disconnect/{session_id}",
    response_model=DisconnectRead,
    # The wire keeps its old shape: `warning` is present only when there is one (#1101's test
    # reads its absence), and the model says so with a null it does not send.
    response_model_exclude_none=True,
    summary="Disconnect an account",
    description=(
        "Revokes consent at the bank via Enable Banking DELETE /sessions/{id} "
        "and removes the local session. A `db-only:` ID names a local-only account, which has "
        "no bank session to disconnect: refused with 400 `sync.disconnect_not_supported`; the "
        "account and its transactions stay."
    ),
)
async def disconnect(
    session_id: str,
    force: bool = Query(
        default=False,
        description="Remove the local session even when Enable Banking refuses to close it (#1101).",
    ),
    db: AsyncSession = Depends(get_db),
) -> DisconnectRead:
    """Revoke consent at the bank and remove the local session; a db-only id is refused (#1094)."""
    settings = get_settings()

    # Spec: DELETE /sessions/{session_id} closes both our session and — where
    # possible — the underlying consent at the ASPSP. Without this call the
    # bank consent keeps running until its natural expiry, even after the
    # user has disconnected on our side.
    aspsp_warning: str | None = None
    if not session_id.startswith("db-only:"):
        try:
            async with EnableBankingClient() as client:
                await client.delete_session(session_id)
        except EnableBankingError as e:
            # 404 means: the session no longer existed at Enable Banking
            # (already expired/revoked). That is not a blocker for local cleanup.
            if e.status_code == 404:
                logger.info(
                    "Enable Banking session %s already expired/unknown at provider; "
                    "proceeding with local removal.",
                    session_id,
                )
            elif force:
                logger.warning(
                    "DELETE /sessions/%s at Enable Banking failed: %s — removed locally on request.",
                    session_id,
                    e,
                )
                aspsp_warning = (
                    "Removed locally, but bank consent could not be revoked at "
                    "Enable Banking. Please check your bank app."
                )
            elif isinstance(e, EnableBankingNotConfiguredError):
                # Nothing was sent (#2251): a setting on this machine, not the provider's refusal.
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST, detail=_not_configured()
                ) from e
            else:
                # Anything but 404 — 401/403 after a key or certificate change, a 5xx at the
                # provider — leaves the row where it is (#1101). The consent at the bank keeps
                # running, and the row is exactly what a later retry needs; removing it under a
                # warning nobody reads twice made "disconnected" a word for "forgotten".
                logger.warning("DELETE /sessions/%s at Enable Banking failed: %s", session_id, e)
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail=_sync_error(
                        "sync.provider_error",
                        f"Enable Banking did not close this session ({e}); nothing was removed. "
                        "Try again later, or once the app-id and certificate are right again.",
                    ),
                ) from e

    # db-only: IDs point to an Account row that has no corresponding session. Disconnecting
    # is removing a link, not a history: this branch used to delete the row, and
    # Transaction.account_id cascades, so one call emptied the account (#1094). The screen never
    # offers it (`can_disconnect: False`); the route now refuses it the same way.
    if session_id.startswith("db-only:"):
        account_id = session_id[len("db-only:"):]
        if await db.get(Account, account_id) is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=_sync_error("sync.session_not_found", f"Account {account_id!r} not found."),
            )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=_sync_error(
                "sync.disconnect_not_supported",
                "Local-only accounts have no bank session to disconnect; hide the account instead.",
            ),
        )

    removed = await remove_session_db(
        db,
        session_id,
        fallback_file=settings.ENABLE_BANKING_SESSION_FILE,
    )
    if not removed:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=_sync_error("sync.session_not_found", f"Session {session_id!r} not found."),
        )
    await db.commit()

    return DisconnectRead(status="ok", message=f"Session {session_id} removed.", warning=aspsp_warning)


@router.post(
    "/trigger",
    response_model=SyncStatus,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Trigger bank sync",
    description=(
        "Starts a full sync cycle in the background. "
        "Returns 202 immediately. "
        "Check GET /sync/status to track progress."
    ),
)
async def trigger_sync(
    request: Request,
    background_tasks: BackgroundTasks,
) -> SyncStatus:
    """Start a full sync cycle in the background and return 202 immediately."""
    # Item 3.4 — per-client rate limit supplementing the mutex that blocks concurrent
    # syncs. Guards against burst calls (e.g. an impatient user clicking 20 times)
    # that would otherwise produce 20 × 409 responses and log noise.
    if not _check_rate_limit(_client_key(request)):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many sync requests. Max {_TRIGGER_RATE_LIMIT} per {_TRIGGER_RATE_WINDOW_S}s.",
        )
    # Without an app id only SimpleFIN can sync (#2251); with neither, the round is not started.
    if not eb_app_id_configured(get_settings().ENABLE_BANKING_APP_ID):
        from app.core.database import AsyncSessionLocal

        async with AsyncSessionLocal() as probe:
            if not await simplefin_sync.is_active(probe):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST, detail=_not_configured()
                )

    reserved = await sync_service.reserve_sync_run(
        phase="queued",
        message="Sync scheduled",
    )
    if not reserved:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A sync is already in progress.",
        )

    current = sync_service.get_sync_status()
    background_tasks.add_task(_run_sync)
    return SyncStatus(
        status=current.status,
        days_until_expiry=current.days_until_expiry,
        expiry_date=current.expiry_date,
        last_sync_at=current.last_sync_at,
        accounts_synced=current.accounts_synced,
        is_syncing=True,
    )


@router.get(
    "/status",
    response_model=SyncStatus,
    summary="Get sync status",
    description="Returns the current sync state, token expiry, and last sync timestamp.",
)
async def get_status(db: AsyncSession = Depends(get_db)) -> SyncStatus:
    """Return the current sync state, token expiry, and last sync timestamp.

    The in-process fields come from `sync_service`; the three durable ones — the newest sync that
    fetched an account, and the attempt after it when that failed — from the ledger (#1296).
    """
    from app.services.sync_history import durable_sync_history

    current = sync_service.get_sync_status()
    return current.model_copy(update=await durable_sync_history(db))


class _CountResult(BaseModel):
    """Result of rerunning the internal-transfer matcher."""

    matched: int = Field(
        description="Number of transactions newly linked as internal transfers during this run."
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "matched": 12,
            }
        }
    )


@router.post(
    "/match-transfers",
    response_model=_CountResult,
    summary="Rerun the internal-transfer algorithm",
    description=(
        "Scans all unmatched transactions and links internal transfers "
        "between your own accounts. Idempotent."
    ),
)
async def run_match_transfers(
    db: AsyncSession = Depends(get_db),
) -> _CountResult:
    """Scan unmatched transactions and link internal transfers between own accounts."""
    matched = await match_internal_transfers(db)
    await db.commit()
    return _CountResult(matched=matched)


class _RecategorizeResult(BaseModel):
    """Result of rerunning the categorization engine."""

    changed: int = Field(
        description="Number of transactions whose category changed during this recategorization run."
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "changed": 37,
            }
        }
    )


@router.post(
    "/recategorize",
    response_model=_RecategorizeResult,
    summary="Rerun the categorization engine",
    description=(
        "Reapplies all active rules to transactions without a manual override. "
        "Idempotent."
    ),
)
async def run_recategorize(
    db: AsyncSession = Depends(get_db),
) -> _RecategorizeResult:
    """Reapply all active rules to transactions without a manual override."""
    try:
        changed = await recategorize_all(db)
        await db.commit()
        return _RecategorizeResult(changed=changed)
    except SQLAlchemyError as exc:
        await db.rollback()
        logger.exception("Recategorize failed due to database error.")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=_sync_error(
                "sync.database_error",
                "Recategorization failed due to a database error.",
            ),
        ) from exc
    except Exception as exc:
        await db.rollback()
        logger.exception("Recategorize failed due to unexpected error.")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=_sync_error("sync.unexpected_error", "Recategorization failed."),
        ) from exc


class _RematchAllResult(BaseModel):
    """Result of a full rematch: transfer matcher followed by recategorization."""

    matched: int = Field(
        description="Number of transactions newly linked as internal transfers by the matcher."
    )
    recategorized: int = Field(
        description="Number of transactions whose category changed during the subsequent recategorization."
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "matched": 8,
                "recategorized": 25,
            }
        }
    )


@router.post(
    "/rematch-all",
    response_model=_RematchAllResult,
    summary="Full rematch: transfer matcher + recategorization",
    description=(
        "Runs `match_internal_transfers` followed by `recategorize_all` "
        "within a single transaction. Use this after changes to your own "
        "accounts (is_own_account flip), new rules, or bulk import. "
        "Idempotent."
    ),
)
async def run_rematch_all(
    db: AsyncSession = Depends(get_db),
) -> _RematchAllResult:
    """Run the transfer matcher followed by recategorization in a single transaction."""
    try:
        matched = await match_internal_transfers(db)
        changed = await recategorize_all(db)
        await db.commit()
        return _RematchAllResult(matched=matched, recategorized=changed)
    except SQLAlchemyError as exc:
        await db.rollback()
        logger.exception("Rematch-all failed due to database error.")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=_sync_error(
                "sync.database_error",
                "Rematch-all failed due to a database error.",
            ),
        ) from exc
    except Exception as exc:
        await db.rollback()
        logger.exception("Rematch-all failed due to unexpected error.")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=_sync_error("sync.unexpected_error", "Rematch-all failed."),
        ) from exc


class _BootstrapMemoryResult(BaseModel):
    """Result of seeding category memory from overrides and consistent history."""

    transactions_scanned: int = Field(
        description="Total number of override transactions and counterparties inspected while seeding category memory."
    )
    memory_rows_touched: int = Field(
        description="Number of category-memory rows created or updated during seeding."
    )
    recategorized: int = Field(
        description="Number of transactions whose category changed during the follow-up recategorization."
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "transactions_scanned": 420,
                "memory_rows_touched": 58,
                "recategorized": 73,
            }
        }
    )


@router.post(
    "/bootstrap-category-memory",
    response_model=_BootstrapMemoryResult,
    summary="Seed category memory from existing overrides and consistent categorisation history",
    description=(
        "Iterates all `is_manual_override=True` transactions and all counterparties "
        "that consistently (≥2 transactions, ≥80% consensus) map to the same category, "
        "and populates `category_memory`. Afterwards `recategorize_all` is run so "
        "existing uncategorised transactions immediately benefit. Idempotent."
    ),
)
async def bootstrap_category_memory(
    db: AsyncSession = Depends(get_db),
) -> _BootstrapMemoryResult:
    """Seed category memory from overrides and consistent history, then recategorize."""
    from app.services.categorization_ml import retrain_model
    from app.services.category_memory import (
        bootstrap_from_consistent_history,
        bootstrap_from_overrides,
    )

    try:
        # Step 1: seed memory from overrides + consistent history
        stats_overrides = await bootstrap_from_overrides(db)
        stats_history = await bootstrap_from_consistent_history(db)

        # Step 2: retrain ML on the now-updated dataset
        await retrain_model(db)

        # Step 3: recategorize with the freshly trained model
        recategorized = await recategorize_all(db)
        await db.commit()
        return _BootstrapMemoryResult(
            transactions_scanned=stats_overrides["transactions_scanned"] + stats_history["counterparties_scanned"],
            memory_rows_touched=stats_overrides["memory_rows_touched"] + stats_history["memory_rows_touched"],
            recategorized=recategorized,
        )
    except SQLAlchemyError as exc:
        await db.rollback()
        logger.exception("Bootstrap category memory failed due to database error.")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=_sync_error(
                "sync.database_error",
                "Bootstrap category memory failed due to a database error.",
            ),
        ) from exc
    except Exception as exc:
        await db.rollback()
        logger.exception("Bootstrap category memory failed due to unexpected error.")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=_sync_error("sync.unexpected_error", "Bootstrap category memory failed."),
        ) from exc


class _ForceResyncResult(BaseModel):
    """Result of forcing a resync for a single account."""

    account_id: str = Field(
        description="Identifier of the account that was resynced."
    )
    from_date: str = Field(
        description="Start date (YYYY-MM-DD) from which transactions were reloaded."
    )
    cleared: bool = Field(
        description="Whether existing non-override transactions were deleted before the resync."
    )
    deleted: int = Field(
        description="Number of existing transactions deleted prior to the resync."
    )
    inserted: int = Field(
        description="Number of transactions inserted from the bank provider during the resync."
    )
    matched: int = Field(
        description="Number of transactions newly linked as internal transfers after the resync."
    )
    recategorized: int = Field(
        description="Number of transactions whose category changed during the follow-up recategorization."
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "account_id": "acc_123",
                "from_date": "2026-01-01",
                "cleared": True,
                "deleted": 142,
                "inserted": 150,
                "matched": 6,
                "recategorized": 22,
            }
        }
    )


@router.post(
    "/force/{session_id}",
    response_model=_ForceResyncResult,
    status_code=status.HTTP_200_OK,
    summary="Force resync for one account",
    description=(
        "Reloads transactions for a specific account. "
        "With ``clear=true`` existing non-override transactions are deleted first. "
        "``from_date`` overrides the default history duration. "
        "Use this for recovery after data outages or to reload an account. "
        "An account the reader closed is refused with 409: no sync reads it."
    ),
)
async def force_sync(
    session_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
    account_uid: str = Query(..., description="Enable Banking account UID"),
    clear: bool = Query(False, description="Delete existing non-override transactions before syncing"),
    from_date: date | None = Query(None, description="Start date (YYYY-MM-DD); default: history_days ago"),
) -> _ForceResyncResult:
    """Reload transactions for a specific account, optionally clearing existing rows first."""
    if not _check_rate_limit(_client_key(request)):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many sync requests. Max {_TRIGGER_RATE_LIMIT} per {_TRIGGER_RATE_WINDOW_S}s.",
        )

    if not eb_app_id_configured(get_settings().ENABLE_BANKING_APP_ID):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=_not_configured())

    try:
        result = await sync_service.force_sync_account(
            db,
            session_id=session_id,
            account_uid=account_uid,
            from_date=from_date,
            clear=clear,
        )
    except NoRoomForCopy as exc:  # the copy before a clearing reload did not fit; nothing deleted (#2324)
        raise HTTPException(status_code=status.HTTP_507_INSUFFICIENT_STORAGE, detail=str(exc)) from exc
    except sync_service.SyncBusyError as exc:
        # The same answer `/trigger` gives when the slot is taken (#1022).
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A sync is already in progress.",
        ) from exc
    except sync_service.AccountClosedError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=_sync_error("sync.session_not_found", str(exc)),
        ) from exc
    except EnableBankingError as exc:
        logger.warning(
            "force_sync provider error for session=%s account=%s: %s",
            session_id,
            account_uid,
            exc,
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=_sync_error("sync.provider_error", "Force resync failed at bank provider."),
        ) from exc
    except SQLAlchemyError as exc:
        logger.exception("force_sync database error for session=%s account=%s", session_id, account_uid)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=_sync_error("sync.database_error", "Force resync failed due to a database error."),
        ) from exc
    except Exception as exc:
        logger.exception(
            "force_sync failed for session=%s account=%s due to unexpected error",
            session_id,
            account_uid,
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=_sync_error("sync.unexpected_error", "Force resync failed. See backend logs."),
        ) from exc

    return _ForceResyncResult(**result)
