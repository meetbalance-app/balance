"""System / settings endpoints — manage Enable Banking config, restart, backup, version."""
from __future__ import annotations

import asyncio
import contextlib
import errno
import fcntl
import io
import json
import logging
import os
import re
import shutil
import signal
import sqlite3
import struct
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import zipfile
from collections.abc import Iterator
from contextlib import closing
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path

from cryptography.fernet import InvalidToken
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
    status,
)
from fastapi.responses import FileResponse, Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.background import BackgroundTask

from app.api.deps import _is_demo_subprocess, get_db, require_api_token
from app.api.v1.endpoints.auth import (
    _client_ip,
    _reissue_session,
    _require_step_up,
    _user_agent,
    refuse_without_the_setup_token,
)

# The repo's one shape for a coded error, so `ApiError.code` can route on it and
# `check_help_ids.py` obliges this file to document any code it raises. `sync.py` is
# untouched — only the helper travels.
from app.api.v1.endpoints.sync import _sync_error
from app.core import database, key_rotation, write_stamp
from app.core.client_ip import (
    TrustedProxiesError,
    forwarded_headers_trusted,
    normalise_trusted_proxies,
    resolve_client_ip,
)
from app.core.config import (
    BASE_DIR,
    CERTS_DIR,
    Settings,
    data_dir,
    eb_app_id_configured,
    env_file_path,
    fixed_by_hosting_side,
    get_settings,
)
from app.core.database import AsyncSessionLocal
from app.core.env_lines import env_lines, format_env_value
from app.core.frontend_env import write_frontend_env
from app.core.logging import default_log_file
from app.core.redaction import redact_sensitive_text
from app.core.security import (
    BACKUP_HKDF_INFO,
    decrypt_fernet_file,
    derive_fernet_key,
    encrypt_fernet_file,
)
from app.core.timezone import now_utc
from app.core.version import current_version, origin_slug
from app.models.auth import AuthUser
from app.models.enable_banking_session import EnableBankingSession
from app.schemas.system import (
    IntegrationCatalog,
    IntegrationItem,
    OcrRuntimeHealth,
    RecoveryKeyMade,
    RecoveryKeyStatus,
    SystemConfigRead,
    SystemConfigUpdate,
    SystemRestartResponse,
    SystemRestoreResponse,
    SystemVersion,
    UpdateApplyResponse,
    UpdateCheckResponse,
    UpdateStatusResponse,
)
from app.services import (
    auth_service,
    backup_cipher,
    backup_recovery_key,
    capability_health,
    database_backup,
    disk_space,
    exact_figures,
    fx,
    llm_providers,
    outbound_destination,
    restore_checks,
)
from app.services.activity_log import record_and_commit
from app.services.enable_banking import MIN_RSA_KEY_BITS
from app.services.model_proposals import proposals_key
from app.services.receipt_ocr import get_ocr_runtime_health
from app.services.settings_store import DB_MANAGED_KEYS, set_setting_overrides

logger = logging.getLogger(__name__)


async def _block_in_demo() -> None:
    """/system/* exposes host/system introspection (version, config,
    backups, restart). The demo subprocess is deliberately unauthenticated (a
    login-free browsing experience over synthetic data), but that exemption must
    not extend to this router -- host-level info isn't made synthetic just because
    the transaction data is. 404, not 403: don't even confirm the router exists."""
    if _is_demo_subprocess():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found.")


_CLOUD_REFUSAL = (
    "Balance Cloud runs this instance: updates, restarts, logs, the proxy settings, the mail "
    "server and the bank return address are done by the hosting side."
)
# An Ollama server on the box has no meaning in a hosted container (#2328): the provider is not
# offered there, and its address is not saved.
_CLOUD_OLLAMA_REFUSAL = "Balance Cloud offers Anthropic and OpenAI as the assistant's engine, not Ollama."


async def _operator_actions_only() -> None:
    """#1120: a route that reaches the host — systemctl, systemd-run, journald, the shared tree —
    does not exist on an instance with OPERATOR_ACTIONS off. A Balance Cloud container has none
    of those and the handlers failed silently (the restart answers 202 and swallows every error
    after it). 404 like the demo block, for the same reason: don't confirm the route exists. The
    config, the certificate, a restore and the backup downloads are the customer's and stay.

    A cloud tenant (BALANCE_DEPLOYMENT=cloud, #2208) is told instead: 403 with the sentence, as the
    tenant's own screen hides these and an API caller there should learn who does them."""
    if get_settings().BALANCE_DEPLOYMENT == "cloud":
        raise HTTPException(status.HTTP_403_FORBIDDEN, _CLOUD_REFUSAL)
    if not get_settings().OPERATOR_ACTIONS:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found.")


router = APIRouter(dependencies=[Depends(_block_in_demo)])

# Module-load time — basis for uptime in GET /version.
_PROCESS_START = time.monotonic()

ENV_FILE = env_file_path()
# THE RING LIVES OUTSIDE `data/` (#1115, owner's decision of 19 September 2026, form A). A copy of
# `.env` carries SECRET_KEY, API_TOKEN, the VAPID private key and the app id in clear text, and
# `data/` is the directory the docs say to back up whole, `VACUUM INTO` and `scp` copy whole —
# so up to ten keys travelled with every copy of the data. `backend/.env-backups/` sits BESIDE the
# file it copies (a harness that names another `.env` through BALANCE_ENV_FILE gets its ring next
# to that one), and outside every backup path. The hardened unit must list it in
# `ReadWritePaths`; on a box whose unit does not yet, `_keep_a_copy` falls back to the old place
# and says so, because a save without its safety net is the worse failure.
ENV_BACKUP_DIR = ENV_FILE.parent / ".env-backups"
_ENV_BACKUP_FALLBACK_DIR = ENV_FILE.parent / "data" / "env-backups"
ENV_BACKUP_KEEP = 10
MAX_CERT_BYTES = 64 * 1024  # 64 KB is more than enough for a PEM with key+cert.

_ENV_LINE_RE = re.compile(r"^(?:export[ \t]+)?(?P<key>[A-Za-z_][A-Za-z0-9_]*)\s*=(?P<value>.*)$")  # as dotenv (#2170)
# The address must END in the callback path (#1105): a typo there used to surface only on the
# way back from the bank, as a 404 on the reader's own frontend, with nothing pointing at the
# setting. The `:8000` trap stays where it is, in `connect`, because it is about the port.
_REDIRECT_URL_RE = re.compile(r"^https?://[^\s]+/api/v1/sync/callback$", re.IGNORECASE)


def _format_env_value(value: str | int) -> str:
    """`env_lines.format_env_value`, the rule every writer of `.env` shares (#1739, #1998, #2102): a
    value that is not one line of UTF-8 text is refused with a 422."""
    try:
        return format_env_value(value)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None


def _keep_a_copy(previous: str) -> None:
    """Put a copy of the current `.env` in its ring before the original is truncated.

    NOT A NICETY. `.env` carries SECRET_KEY, API_TOKEN and the VAPID private key, so a write that
    dies half-way does not lose a setting — it loses the key every at-rest secret is encrypted with.
    On a hardened install the atomic write-and-rename is unavailable (see `_write_env_in_place`), so
    the copy IS the safety net rather than a belt beside one.

    `backend/.env-backups/` since #1115, outside `data/`: a copy of the data is no copy of the keys.
    Best-effort, logged and never raised, so the save the reader asked for goes on; a ring the unit
    cannot create or write in (its `ReadWritePaths` not yet updated) falls back to `data/` with a
    warning, so the safety net never silently disappears during a rollout.
    """
    stamp = now_utc().strftime("%Y%m%dT%H%M%S%f")
    for ring in (ENV_BACKUP_DIR, _ENV_BACKUP_FALLBACK_DIR):
        copy = ring / f".env.{stamp}"
        try:
            ring.mkdir(parents=True, exist_ok=True)
            fd = os.open(copy, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(previous)
            break
        except OSError as exc:
            failure = exc
            with contextlib.suppress(OSError):
                copy.unlink(missing_ok=True)  # half-written, it would be the ring's newest copy (#2155)
    else:
        logger.warning("Could not keep a copy of .env before rewriting it.", exc_info=failure)
        return
    if ring != ENV_BACKUP_DIR:
        logger.warning(
            "The .env backup ring at %s is not writable; keeping the copy under data/ — "
            "add the directory to the unit's ReadWritePaths (#1115).",
            ENV_BACKUP_DIR,
        )
    try:
        # Its own stamp only, the newest `ENV_BACKUP_KEEP`: the sidecars keep their own count (#2102).
        for stale in sorted(ring.glob(".env.[0-9]*"))[:-ENV_BACKUP_KEEP]:
            stale.unlink(missing_ok=True)
    except OSError:
        logger.warning("Could not prune the .env backup ring.", exc_info=True)


def _write_env_in_place(content: str, *, previous: str) -> None:
    """Rewrite `.env` through the file itself — never through a sibling.

    THE SANDBOX ALLOWS THE FILE AND NOT ITS DIRECTORY. `balance.service` grants
    `ReadWritePaths=… /opt/balance/backend/.env`, which makes that one inode writable while
    `/opt/balance/backend/` stays read-only under `ProtectSystem=strict`. The previous version wrote
    `.env.env.tmp` beside it and renamed it over the target; on every hardened install that died
    with `OSError: [Errno 30] Read-only file system` and reached the reader as
    "Internal server error." — so no setting outside the DB-managed ones could be saved at all.

    ATOMICITY IS NOT RECOVERABLE HERE, and it is worth saying why rather than leaving the loss
    looking careless: `.env` is a FILE bind mount, so `rename(2)` over it cannot work even if the
    directory were writable. `_keep_a_copy` is what stands in for it.

    `os.open` with the mode in the call rather than `chmod` afterwards: the old order left the
    file readable for the moment between creating and tightening it.
    """
    _keep_a_copy(previous)
    try:
        fd = os.open(ENV_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
    except OSError as exc:
        # The backend knew what went wrong and the screen said "Internal server error." This is the
        # same shape `sync.py` uses, so `ApiError.code` can route on it and the help page for the
        # code is offered beside the sentence.
        logger.error("Could not write %s: %s", ENV_FILE, exc)
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            _sync_error(
                "config.env_not_writable",
                f"Balance could not write its configuration file at {ENV_FILE}: {exc.strerror}. "
                "The service is sandboxed and may only write that file and its data directory; "
                "nothing was changed.",
            ),
        ) from exc


def _upsert_env(updates: dict[str, str | int]) -> None:
    """Set each key on every line it has, its name in any case, as the app reads (#2114, #2226); comments stay."""
    if not ENV_FILE.exists():
        ENV_FILE.write_text("", encoding="utf-8")

    original = ENV_FILE.read_text(encoding="utf-8")
    lines = env_lines(original)
    remaining = dict(updates)
    named = {key.upper(): key for key in updates}
    new_lines: list[str] = []
    for line in lines:
        match = _ENV_LINE_RE.match(line.strip())
        if match and match.group("key").upper() in named:
            key = named[match.group("key").upper()]
            new_lines.append(f"{key}={_format_env_value(updates[key])}")
            remaining.pop(key, None)
        else:
            new_lines.append(line)

    if remaining:
        if new_lines and new_lines[-1].strip() != "":
            new_lines.append("")
        for key, value in remaining.items():
            new_lines.append(f"{key}={_format_env_value(value)}")

    _write_env_in_place("\n".join(new_lines).rstrip("\n") + "\n", previous=original)
    # The frontend's lines follow the save (#1765): it reads `.env.frontend`, never this file. A
    # failure here does not undo the save that landed; the next backend start rewrites it anyway.
    try:
        write_frontend_env(ENV_FILE)
    except OSError:
        logger.warning("Could not rewrite the frontend's settings file after a save.", exc_info=True)

    # Settings are lru_cached; after an `.env` mutation the cache must be cleared so
    # follow-up reads (config response and per-request readers like the
    # salary cycle) see the new values immediately without a backend restart.
    get_settings.cache_clear()


def _masked_app_id(app_id: str | None) -> str:
    """The app-id as the screen may show it (#1095): the last four characters behind `****`, or
    "" when none is configured. The schema promised "masked if set" and the handler sent the whole
    value — on a self-hosted box the owner's own secret, on a shared host a customer's, and every
    logged-in session (and every leaked session cookie) could read it in clear."""
    value = (app_id or "").strip()
    if not eb_app_id_configured(value):
        return ""
    return f"****{value[-4:]}"


def _fresh_settings_view() -> dict[str, object]:
    """Read fresh values from `.env` without mutating the cached Settings."""
    settings = get_settings()
    cloud = settings.BALANCE_DEPLOYMENT == "cloud"
    cert_path = Path(settings.ENABLE_BANKING_CERT_PATH) if settings.ENABLE_BANKING_APP_ID else CERTS_DIR / "balance.pem"
    return {
        "enable_banking_app_id": _masked_app_id(settings.ENABLE_BANKING_APP_ID),
        "enable_banking_app_id_set": eb_app_id_configured(settings.ENABLE_BANKING_APP_ID),
        "enable_banking_redirect_url": settings.ENABLE_BANKING_REDIRECT_URL,
        # A cloud tenant's bank return address is the hosting side's (#2329): shown, not editable.
        "enable_banking_redirect_url_editable": not cloud,
        # The customer's settings the hosting side fixes (#2331): drawn read-only, a save is a 403.
        "fixed_settings": sorted(name.lower() for name in fixed_by_hosting_side(settings)),
        "enable_banking_cert_uploaded": cert_path.exists(),
        "enable_banking_cert_path": "" if cloud else str(cert_path),
        "sync_interval_hours": settings.SYNC_INTERVAL_HOURS,
        "transaction_history_mode": settings.TRANSACTION_HISTORY_MODE,
        "transaction_history_days": settings.TRANSACTION_HISTORY_DAYS,
        "transaction_sync_overlap_days": settings.TRANSACTION_SYNC_OVERLAP_DAYS,
        "transfer_match_window_days": settings.TRANSFER_MATCH_WINDOW_DAYS,
        "salary_cycle_enabled": settings.SALARY_CYCLE_ENABLED,
        "salary_day_auto": settings.SALARY_DAY_AUTO,
        "salary_day": settings.SALARY_DAY,
        "salary_detect_window_days": settings.SALARY_DETECT_WINDOW_DAYS,
        "forecast_income_category_ids": settings.FORECAST_INCOME_CATEGORY_IDS,
        "low_balance_auto": settings.LOW_BALANCE_AUTO,
        "forecast_income_auto": settings.FORECAST_INCOME_AUTO,
        "fx_auto_refresh": settings.FX_AUTO_REFRESH,
        "demo_mode": settings.DEMO_INSTANCE,
        "environment": settings.ENVIRONMENT,
        "api_token_set": bool(settings.API_TOKEN),
        "cors_origins": list(settings.CORS_ORIGINS),
        "trusted_proxy_ips": "" if cloud else settings.TRUSTED_PROXY_IPS,
        "trusted_proxy_ips_editable": settings.OPERATOR_ACTIONS and settings.BALANCE_DEPLOYMENT != "cloud",
        "deployment": settings.BALANCE_DEPLOYMENT,
        "ml_auto_retrain": settings.ML_AUTO_RETRAIN,
        "category_proposals_enabled": settings.CATEGORY_PROPOSALS_ENABLED,
        # A cloud tenant's mail server is the hosting side's (#2328): not shown to the customer.
        "smtp_host": "" if cloud else settings.SMTP_HOST,
        "smtp_port": Settings.model_fields["SMTP_PORT"].default if cloud else settings.SMTP_PORT,
        "smtp_user": "" if cloud else settings.SMTP_USER,
        "smtp_from": "" if cloud else settings.SMTP_FROM,
        "alert_email_to": settings.ALERT_EMAIL_TO,
        "alert_email_enabled": settings.ALERT_EMAIL_ENABLED,
        "assistant_provider": settings.ASSISTANT_PROVIDER,
        # The key the copilot would send, stripped, the legacy one for its own provider only: one
        # rule, `llm_providers.provider_key` (#1468, #1539; a key of spaces is none, #2114).
        "assistant_api_key_anthropic_set": bool(proposals_key(settings)),
        "assistant_api_key_openai_set": bool(llm_providers.provider_key(settings, "openai")),
        "assistant_ollama_url": "" if cloud else settings.ASSISTANT_OLLAMA_URL,
        "assistant_model": settings.ASSISTANT_MODEL,
        "assistant_share_transactions": settings.ASSISTANT_SHARE_TRANSACTIONS,
        "assistant_insights": settings.ASSISTANT_INSIGHTS,
    }


PROXY_TRUST_HEADER = "x-balance-trusted-proxies"


def _entries(raw: str) -> set[str]:
    return {part.strip() for part in raw.split(",") if part.strip()}


def _installation_origin(request: Request) -> str:
    """The address the reader reached this install on — scheme and host, nothing after.

    WHY THE SCREEN WANTS IT (her panel 2, 20 September 2026): the redirect address is the one
    setting a fresh install cannot fill in for itself, and the compiled default is `localhost`,
    which is right only for a browser on the machine itself. The one thing the server does know is
    what THIS request was addressed to, so the screen proposes that and the reader corrects it.

    THREE READINGS, the browser's `Origin` first — the settings screen is a fetch from the
    frontend, so that IS the address the reader is on — then the forwarded scheme and host,
    believed only from a trusted proxy (#1116), then the request line. Not `auth._request_origin`,
    whose host is the RP ID's and only the port the request's (#2020), nor its `WEBAUTHN_ORIGIN`,
    a passkey setting with no business seeding a bank redirect. Empty when none of those yields a
    host; the screen then falls back to the stored value and proposes nothing.
    """
    origin = request.headers.get("origin", "").strip()
    if origin:
        return origin.rstrip("/")
    proto = request.url.scheme
    host = ""
    if forwarded_headers_trusted(request):
        proto = request.headers.get("x-forwarded-proto", proto).split(",", 1)[0].strip() or proto
        host = request.headers.get("x-forwarded-host", "").split(",", 1)[0].strip()
    if not host:
        host = request.headers.get("host", "").strip()
    return f"{proto}://{host}" if host else ""


def _config_view(request: Request, **extra: object) -> SystemConfigRead:
    """The settings view plus what the frontend proxy in front of THIS request trusts.

    The bundled proxy puts the list it is applying on every request it forwards (#1116 follow-up),
    so a save that reached the backend and not the proxy — a container where the proxy takes its
    value from the environment, a file the proxy cannot read — shows here as `in_sync: false`
    instead of being assumed away. No header: the request did not come through the proxy.
    """
    view = _fresh_settings_view()
    # THE COMPILED DEFAULT IS A PLACEHOLDER, NOT A CHOICE. `localhost:3000` is what `.env` holds
    # until somebody types an address, and the screen may only propose one while that is so — a
    # reader who deliberately saved `localhost` gets no suggestion, because the two strings are
    # then equal for a different reason and the server cannot tell them apart.
    # On a cloud tenant the address is the hosting side's and never a proposal (#2329).
    cloud = get_settings().BALANCE_DEPLOYMENT == "cloud"
    view["enable_banking_redirect_url_is_default"] = not cloud and (
        str(view["enable_banking_redirect_url"]) == Settings.model_fields["ENABLE_BANKING_REDIRECT_URL"].default
    )
    view["enable_banking_installation_origin"] = "" if cloud else _installation_origin(request)
    proxy = request.headers.get(PROXY_TRUST_HEADER)
    # A cloud tenant is not shown the hosting side's proxy list, from the setting or the header (#2245).
    if proxy is not None and get_settings().BALANCE_DEPLOYMENT != "cloud":
        view["trusted_proxy_ips_proxy"] = proxy
        view["trusted_proxy_ips_in_sync"] = _entries(proxy) == _entries(str(view["trusted_proxy_ips"]))
    view.update(extra)
    return SystemConfigRead(**view)


async def _base_figures(db: AsyncSession) -> dict[str, object]:
    """The low-balance threshold as `Money` in the base it is kept in, and that base (#1850)."""
    base = await fx.get_base_currency(db)
    threshold = exact_figures.read(get_settings().LOW_BALANCE_THRESHOLD, base)
    return {"base_currency": base, "low_balance_threshold": threshold}


async def _open_sessions_not_under(db: AsyncSession, app_id: str) -> int:
    """How many open bank sessions were made under another app-id than `app_id` (#1104) — a row
    without one counts too: it predates the column and was never backfilled, so "not this one" is
    all that can be said of it. Whether Enable Banking still honours them under the new key is its
    answer to give; the count is what the save can say today."""
    result = await db.execute(
        select(func.count())
        .select_from(EnableBankingSession)
        .where(
            EnableBankingSession.closed.is_(False),
            or_(EnableBankingSession.app_id.is_(None), EnableBankingSession.app_id != app_id),
        )
    )
    return int(result.scalar_one())


@router.get(
    "/config",
    response_model=SystemConfigRead,
    summary="Read system configuration",
    description="Returns all currently active settings (from `.env` + defaults). Requires admin authentication.",
)
async def get_system_config(request: Request, db: AsyncSession = Depends(get_db)) -> SystemConfigRead:
    """Return all currently active settings (from `.env` plus defaults)."""
    return _config_view(request, **await _base_figures(db))


@router.put(
    "/config",
    response_model=SystemConfigRead,
    summary="Save system configuration",
    description="Saves the provided settings: user preferences to the database (`app_settings`), secrets + bootstrap to `.env` (0600). Only changed fields are saved. Module-level bindings (CORS, scheduler) require a restart.",
    responses={400: {"description": "No changes or invalid values"}},
)
async def update_system_config(
    request: Request,
    payload: SystemConfigUpdate,
    db: AsyncSession = Depends(get_db),
) -> SystemConfigRead:
    """Save changed settings — user prefs to the DB (app_settings), secrets +
    bootstrap to `.env` (0600). Module-level bindings (CORS, scheduler) still
    require a restart."""
    updates: dict[str, str | int] = {}
    sessions_under_previous: int | None = None

    if payload.enable_banking_app_id is not None:
        app_id = payload.enable_banking_app_id.strip()
        if not app_id:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "App ID must not be empty.")
        updates["ENABLE_BANKING_APP_ID"] = app_id
        sessions_under_previous = await _open_sessions_not_under(db, app_id)

    if payload.enable_banking_redirect_url is not None:
        if get_settings().BALANCE_DEPLOYMENT == "cloud":
            # Where a bank returns a cloud tenant's customer is the hosting side's (#2329): the
            # environment it starts the tenant with, refused at the start when it is missing.
            raise HTTPException(status.HTTP_403_FORBIDDEN, _CLOUD_REFUSAL)
        url = payload.enable_banking_redirect_url.strip()
        if not _REDIRECT_URL_RE.match(url):
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "Redirect URL must be your dashboard's address ending in /api/v1/sync/callback, "
                "for example http://<host>:3000/api/v1/sync/callback.",
            )
        updates["ENABLE_BANKING_REDIRECT_URL"] = url

    if payload.sync_interval_hours is not None:
        updates["SYNC_INTERVAL_HOURS"] = payload.sync_interval_hours
    if payload.transaction_history_mode is not None:
        updates["TRANSACTION_HISTORY_MODE"] = payload.transaction_history_mode
    if payload.transaction_history_days is not None:
        updates["TRANSACTION_HISTORY_DAYS"] = payload.transaction_history_days
    if payload.transaction_sync_overlap_days is not None:
        updates["TRANSACTION_SYNC_OVERLAP_DAYS"] = payload.transaction_sync_overlap_days
    if payload.transfer_match_window_days is not None:
        updates["TRANSFER_MATCH_WINDOW_DAYS"] = payload.transfer_match_window_days

    if payload.salary_cycle_enabled is not None:
        updates["SALARY_CYCLE_ENABLED"] = "true" if payload.salary_cycle_enabled else "false"
    if payload.salary_day_auto is not None:
        updates["SALARY_DAY_AUTO"] = "true" if payload.salary_day_auto else "false"
    if payload.salary_day is not None:
        updates["SALARY_DAY"] = payload.salary_day
    if payload.salary_detect_window_days is not None:
        updates["SALARY_DETECT_WINDOW_DAYS"] = payload.salary_detect_window_days
    if payload.forecast_income_category_ids is not None:
        updates["FORECAST_INCOME_CATEGORY_IDS"] = payload.forecast_income_category_ids
    if payload.low_balance_auto is not None:
        updates["LOW_BALANCE_AUTO"] = "true" if payload.low_balance_auto else "false"
    if payload.forecast_income_auto is not None:
        updates["FORECAST_INCOME_AUTO"] = "true" if payload.forecast_income_auto else "false"

    if payload.low_balance_threshold is not None:
        updates["LOW_BALANCE_THRESHOLD"] = str(payload.low_balance_threshold)

    if payload.fx_auto_refresh is not None:
        updates["FX_AUTO_REFRESH"] = "true" if payload.fx_auto_refresh else "false"

    if payload.demo_mode is not None:
        if get_settings().BALANCE_DEPLOYMENT == "cloud":
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Demo mode is not available on a cloud tenant.")
        updates["DEMO_INSTANCE"] = "true" if payload.demo_mode else "false"

    if payload.trusted_proxy_ips is not None:
        # SERVER-SIDE, NOT ONLY IN THE SCREEN. A PUT that omits loopback comes back normalised,
        # never accepted as sent: dropping the frontend proxy from the list breaks the rate-limit
        # buckets, the passkey RP ID and the cookie's Secure flag at once (#1116 follow-up).
        if get_settings().BALANCE_DEPLOYMENT == "cloud":
            raise HTTPException(status.HTTP_403_FORBIDDEN, _CLOUD_REFUSAL)
        if not get_settings().OPERATOR_ACTIONS:
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                "TRUSTED_PROXY_IPS is set by your operator on this instance.",
            )
        try:
            updates["TRUSTED_PROXY_IPS"] = normalise_trusted_proxies(
                payload.trusted_proxy_ips, resolve_client_ip(request)
            )
        except TrustedProxiesError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc

    if payload.ml_auto_retrain is not None:
        updates["ML_AUTO_RETRAIN"] = "true" if payload.ml_auto_retrain else "false"

    if payload.category_proposals_enabled is not None:
        updates["CATEGORY_PROPOSALS_ENABLED"] = "true" if payload.category_proposals_enabled else "false"

    smtp_fields = (payload.smtp_host, payload.smtp_port, payload.smtp_user, payload.smtp_pass, payload.smtp_from)
    if get_settings().BALANCE_DEPLOYMENT == "cloud" and any(field is not None for field in smtp_fields):
        # The hosting side provides outgoing mail on a cloud tenant (#2328); its values come from
        # the environment alone (`Settings._take_mail_server_from_the_environment`).
        raise HTTPException(status.HTTP_403_FORBIDDEN, _CLOUD_REFUSAL)
    if payload.smtp_host is not None or payload.smtp_port is not None:
        # The mail server meets the rule every destination does (#1779), on the pair it will be.
        smtp_host = get_settings().SMTP_HOST if payload.smtp_host is None else payload.smtp_host
        smtp_port = get_settings().SMTP_PORT if payload.smtp_port is None else payload.smtp_port
        try:
            await asyncio.to_thread(outbound_destination.check_address, smtp_host, smtp_port)
        except ValueError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    if payload.smtp_host is not None:
        updates["SMTP_HOST"] = payload.smtp_host
    if payload.smtp_port is not None:
        updates["SMTP_PORT"] = payload.smtp_port
    if payload.smtp_user is not None:
        updates["SMTP_USER"] = payload.smtp_user
    if payload.smtp_pass is not None:
        updates["SMTP_PASS"] = payload.smtp_pass
    if payload.smtp_from is not None:
        updates["SMTP_FROM"] = payload.smtp_from
    if payload.alert_email_to is not None:
        updates["ALERT_EMAIL_TO"] = payload.alert_email_to
    if payload.alert_email_enabled is not None:
        updates["ALERT_EMAIL_ENABLED"] = "true" if payload.alert_email_enabled else "false"
    if payload.assistant_provider is not None:
        provider = payload.assistant_provider.strip().lower()
        if provider and provider not in {"anthropic", "openai", "ollama"}:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                "assistant_provider must be empty or one of: anthropic, openai, ollama.",
            )
        if provider == "ollama" and get_settings().BALANCE_DEPLOYMENT == "cloud":
            raise HTTPException(status.HTTP_403_FORBIDDEN, _CLOUD_OLLAMA_REFUSAL)
        updates["ASSISTANT_PROVIDER"] = provider
    if payload.assistant_api_key_anthropic is not None:
        updates["ASSISTANT_API_KEY_ANTHROPIC"] = payload.assistant_api_key_anthropic.strip()
    if payload.assistant_api_key_openai is not None:
        updates["ASSISTANT_API_KEY_OPENAI"] = payload.assistant_api_key_openai.strip()
    if payload.assistant_ollama_url is not None:
        if get_settings().BALANCE_DEPLOYMENT == "cloud":
            raise HTTPException(status.HTTP_403_FORBIDDEN, _CLOUD_OLLAMA_REFUSAL)
        url = payload.assistant_ollama_url.strip()
        if url and not url.startswith(("http://", "https://")):
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                "assistant_ollama_url must start with http:// or https://.",
            )
        if url:
            # No query or fragment, and not a link-local address or this app's own port, also
            # after resolving the name (#1768, #1730). A local or LAN Ollama stays allowed.
            try:
                await asyncio.to_thread(
                    outbound_destination.check_destination, llm_providers._ollama_base(url)
                )
            except ValueError as exc:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
        updates["ASSISTANT_OLLAMA_URL"] = url
    if payload.assistant_model is not None:
        updates["ASSISTANT_MODEL"] = payload.assistant_model.strip()
    if payload.assistant_share_transactions is not None:
        updates["ASSISTANT_SHARE_TRANSACTIONS"] = str(payload.assistant_share_transactions).lower()
    if payload.assistant_insights is not None:
        updates["ASSISTANT_INSIGHTS"] = str(payload.assistant_insights).lower()

    if not updates:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "No changes provided.")

    # User preferences go to the DB (app_settings); secrets + bootstrap stay in
    # `.env`. The DB layer overrides `.env`, so the two never conflict.
    db_updates = {k: str(v) for k, v in updates.items() if k in DB_MANAGED_KEYS}
    env_updates = {k: v for k, v in updates.items() if k not in DB_MANAGED_KEYS}
    # THE DATABASE HALF FIRST, and the order is the whole point. There is no transaction spanning a
    # file and a table, so one of the two goes first and the other can still fail. When `.env` went
    # first, a refused write took the DB-managed settings down with it — settings the sandbox would
    # have allowed. This way the half that can be saved is saved, and the error names the half that
    # was not.
    if db_updates:
        await set_setting_overrides(db, db_updates)
    if env_updates:
        _upsert_env(env_updates)
    if "SYNC_INTERVAL_HOURS" in updates:
        # Re-apply the sync interval to the running scheduler so it takes effect
        # without a backend restart.
        from app.main import reschedule_sync_job

        reschedule_sync_job()
    logger.info("System config updated: %s", ", ".join(sorted(updates.keys())))
    # The activity log (19 September 2026): WHICH settings, never their values — half of them are
    # secrets, and the rest the reader can read on the screen that changed them.
    if updates:
        await record_and_commit(
            db,
            kind="setting",
            event="setting.changed",
            detail={"keys": ", ".join(sorted(updates.keys())), "count": len(updates)},
        )
    return _config_view(
        request, **await _base_figures(db), enable_banking_sessions_under_previous_app_id=sessions_under_previous
    )


PEM_PREVIOUS_KEEP = 3


def _keep_previous_pem(target: Path) -> None:
    """Before a new PEM replaces `target`, rename the one that is there to `<name>.prev-<stamp>`
    and keep the newest PEM_PREVIOUS_KEEP of those (#1097).

    The upload goes out the moment a file is chosen — the screen has no Save button — so a wrong
    pick replaced the working key with nothing to go back to; `.env` gets a copy before every
    rewrite, the key did not. A rename keeps the inode and with it the 0600 the file already had.
    """
    if not target.exists():
        return
    stamp = now_utc().strftime("%Y%m%dT%H%M%S.%fZ")
    os.replace(target, target.with_name(f"{target.name}.prev-{stamp}"))
    for stale in sorted(target.parent.glob(f"{target.name}.prev-*"))[:-PEM_PREVIOUS_KEEP]:
        stale.unlink(missing_ok=True)


def _cert_refused(
    code: str, message: str, status_code: int = status.HTTP_422_UNPROCESSABLE_CONTENT
) -> HTTPException:
    """A key file refused, with a code beside the sentence (#1794), the shape of `_sync_error`.

    The sentence is the server's own, in English; the settings section shows a sentence of its own
    for each code (`CERT_REFUSALS` in `sections/enable-banking.tsx`), and could not tell the reasons
    apart while the answer was one string. That table already holds `cert.key_too_short`, for a
    refusal of an RSA key below the minimum length.
    """
    return HTTPException(status_code=status_code, detail={"code": code, "message": message})


@router.post(
    "/cert",
    response_model=SystemConfigRead,
    summary="Upload Enable Banking private key",
    description="Uploads a PEM file with the private key for JWT signing towards Enable Banking. Max 64 KB. Stored in `data/certs/` with chmod 0600.",
    responses={413: {"description": "File too large"}, 422: {"description": "Invalid PEM file"}},
)
async def upload_certificate(file: UploadFile = File(...), db: AsyncSession = Depends(get_db)) -> SystemConfigRead:
    """Upload and validate the Enable Banking private key PEM, storing it with chmod 0600."""
    settings = get_settings()
    raw = await file.read()
    if not raw:
        raise _cert_refused("cert.empty", "File is empty.")
    if len(raw) > MAX_CERT_BYTES:
        raise _cert_refused(
            "cert.too_large",
            f"File larger than {MAX_CERT_BYTES} bytes.",
            status.HTTP_413_CONTENT_TOO_LARGE,
        )
    text = raw.decode("utf-8", errors="replace")
    if "BEGIN" not in text or "END" not in text:
        raise _cert_refused("cert.not_pem", "PEM file contains no valid BEGIN/END sections.")
    if "PRIVATE KEY" not in text:
        raise _cert_refused(
            "cert.no_private_key",
            "PEM file contains no private key (expected: BEGIN PRIVATE KEY / RSA PRIVATE KEY).",
        )

    # Item 1.5 — real key parse, not just substring checks. A broken key
    # would otherwise silently break sync.
    try:
        key = serialization.load_pem_private_key(raw, password=None)
    except Exception as exc:
        logger.warning("Cert upload rejected: private key not parseable (%s).", exc)
        raise _cert_refused("cert.unreadable", "Private key could not be parsed; check the PEM file.") from exc
    # RS256 IS THE ONLY ALGORITHM THE CLIENT SIGNS WITH (#1106): `_make_jwt` in enable_banking.py.
    # An EC or Ed25519 key parses here and fails at the first bank call as a 502 carrying the
    # provider's text — indistinguishable, on the screen, from "the bank is down". Say it now.
    if not isinstance(key, rsa.RSAPrivateKey):
        logger.warning("Cert upload rejected: %s is not an RSA key.", type(key).__name__)
        raise _cert_refused(
            "cert.not_rsa",
            "The private key is not an RSA key. Enable Banking requests are signed RS256, so the "
            "key must be the RSA key that belongs to the certificate in your Control Panel.",
        )
    # AT LEAST MIN_RSA_KEY_BITS (#1791), the floor the client signs with: a shorter key would be
    # stored here and then refused at every load, so it is refused before it replaces anything.
    if key.key_size < MIN_RSA_KEY_BITS:
        logger.warning(
            "Cert upload rejected: RSA key of %d bits, below the %d-bit minimum.",
            key.key_size,
            MIN_RSA_KEY_BITS,
        )
        raise _cert_refused(
            "cert.key_too_short",
            f"The private key is an RSA key of {key.key_size} bits; Balance accepts RSA keys of "
            f"{MIN_RSA_KEY_BITS} bits or more. Create a longer key, register its certificate in "
            "your Control Panel, and upload that key.",
        )

    CERTS_DIR.mkdir(parents=True, exist_ok=True)
    target = Path(settings.ENABLE_BANKING_CERT_PATH)
    if not str(target).startswith(str(CERTS_DIR)):
        target = CERTS_DIR / "balance.pem"

    tmp = target.with_suffix(target.suffix + ".tmp")
    # Private from the moment it exists (#1100): the mode goes in the `os.open` call, the way
    # `_write_env_in_place` and `local_files.py` already do it — a key file that is briefly
    # world-readable is a key file that leaked, and no later `chmod` closes that window.
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(raw)
    _keep_previous_pem(target)
    os.replace(tmp, target)
    os.chmod(target, 0o600)

    _upsert_env(
        {
            "ENABLE_BANKING_CERT_PATH": str(target),
        }
    )
    logger.info(
        "Enable Banking certificate uploaded (%s, %d bytes)",
        target.name,
        len(raw),
    )
    return SystemConfigRead(**_fresh_settings_view(), **await _base_figures(db))


@lru_cache(maxsize=1)
def _alembic_head() -> str | None:
    """The head REVISION of the migration graph, not the last filename (a00d6ded6a4d was the head
    while d323fc53fa64 sorted later). Read once per process (#2138): 125 files blocked the loop."""
    try:
        from alembic.config import Config as AlembicConfig
        from alembic.script import ScriptDirectory

        cfg = AlembicConfig(str(BASE_DIR / "alembic.ini"))
        cfg.set_main_option("script_location", str(BASE_DIR / "alembic"))
        return ScriptDirectory.from_config(cfg).get_current_head()
    except Exception:  # noqa: BLE001 — a missing or unreadable migration tree means the head is unknown, not a failed page
        return None


def _db_path() -> Path | None:
    settings = get_settings()
    url = settings.DATABASE_URL
    if not url.startswith("sqlite"):
        return None
    return Path(url.split(":///", 1)[-1])



_LOG_LEVEL_MAP = {
    "0": "EMERGENCY", "1": "ALERT", "2": "CRITICAL", "3": "ERROR",
    "4": "WARNING", "5": "NOTICE", "6": "INFO", "7": "DEBUG",
}

_IBAN_RE = re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{10,30}\b")
_EMAIL_RE = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE)
_SECRET_KV_RE = re.compile(
    r"(?i)(api[_-]?token|authorization|bearer|password|secret|csrf|session|cookie)\s*[:=]\s*[^\s,;]+"
)
_LONG_NUMBER_RE = re.compile(r"\b\d{8,}\b")


def _sanitize_log_message(message: str) -> str:
    text = _SECRET_KV_RE.sub(lambda m: f"{m.group(1)}=[REDACTED]", message)
    text = _IBAN_RE.sub("[REDACTED_IBAN]", text)
    text = _EMAIL_RE.sub("[REDACTED_EMAIL]", text)
    text = _LONG_NUMBER_RE.sub("[REDACTED_NUMBER]", text)
    # Also run the central redactor: it consumes a bare "Bearer <token>" (the local
    # _SECRET_KV_RE only redacts up to the next space, leaving the token), plus URL
    # credentials, name and amount fields in any quoting, an amount beside a currency sign or
    # code, and a "[parameters: (…)]" line's amounts, shops and people (#1616).
    return redact_sensitive_text(text)


async def _read_journal_entries(
    unit: str,
    *,
    lines: int,
    level: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    newest_first: bool = False,
    cap: int = 500,
) -> list[dict[str, str]]:
    """The last `lines` entries the unit's journal can give, oldest first unless `newest_first`.

    `since` / `until` are handed to journalctl as its own `--since` / `--until` (aware or naive
    UTC, spelled out in UTC), so the activity log's technical kind reads a DAY RANGE instead of
    the newest few hundred lines; `cap` is the reader's ceiling and stays 500 for the system
    screen, which promises "Max 500" in its contract.
    """
    lines = min(max(1, lines), cap)
    cmd = [
        "journalctl", "-u", unit,
        "-n", str(lines * 3),
        "-o", "json",
        "--no-pager",
        "--output-fields=__REALTIME_TIMESTAMP,PRIORITY,SYSLOG_IDENTIFIER,MESSAGE",
    ]
    if newest_first:
        cmd.append("-r")
    for flag, stamp in (("--since", since), ("--until", until)):
        if stamp is not None:
            aware = stamp if stamp.tzinfo is not None else stamp.replace(tzinfo=UTC)
            cmd.extend([flag, aware.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S UTC")])

    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=10)
    except (TimeoutError, FileNotFoundError) as exc:
        raise HTTPException(status_code=503, detail=f"journalctl unavailable: {exc}") from exc

    result: list[dict[str, str]] = []
    for raw_line in stdout.splitlines():
        raw_line = raw_line.strip()
        if not raw_line:
            continue
        try:
            entry = json.loads(raw_line)
        except Exception:  # noqa: S112 — intentional best-effort skip
            continue

        msg: str = entry.get("MESSAGE", "")
        if not msg:
            continue

        parsed_level = "INFO"
        parsed_logger = ""
        parsed_msg = msg
        if msg.startswith("{"):
            try:
                inner = json.loads(msg)
                parsed_level = inner.get("level", "INFO").upper()
                parsed_logger = inner.get("logger", "")
                parsed_msg = inner.get("message", msg)
                exc_text: str = inner.get("exception", "")
                if exc_text:
                    exc_lines = [ln.strip() for ln in exc_text.splitlines() if ln.strip()]
                    last_exc = next((ln for ln in reversed(exc_lines) if "Error" in ln or "Exception" in ln), "")
                    if last_exc:
                        parsed_msg = f"{parsed_msg} — {last_exc}"
            except Exception:  # noqa: S110 — intentional best-effort; failure must not break the flow
                pass
        else:
            prio = entry.get("PRIORITY", "6")
            parsed_level = _LOG_LEVEL_MAP.get(str(prio), "INFO")

        if level:
            want = level.upper()
            if want == "ERROR" and parsed_level not in ("ERROR", "CRITICAL", "EMERGENCY", "ALERT"):
                continue
            if want == "WARNING" and parsed_level not in (
                "ERROR", "CRITICAL", "EMERGENCY", "ALERT", "WARNING", "NOTICE"
            ):
                continue

        ts_us = entry.get("__REALTIME_TIMESTAMP", "0")
        try:
            ts = datetime.fromtimestamp(int(ts_us) / 1_000_000, tz=UTC).isoformat()
        except Exception:  # noqa: BLE001 — a journal line with an unreadable stamp keeps its message; the stamp is display-only
            ts = ""

        result.append(
            {
                "timestamp": ts,
                "level": parsed_level,
                "logger": parsed_logger,
                "message": parsed_msg,
            }
        )
        if len(result) >= lines:
            break

    return result


@router.get(
    "/logs",
    response_model=list[dict[str, object]],
    summary="System log (journald)",
    description="Returns the last N log lines of the backend service via journald. Max 500.",
    dependencies=[Depends(_operator_actions_only)],
)
async def get_system_logs(
    lines: int = 200,
    level: str | None = None,  # "info" | "warning" | "error"
) -> list[dict[str, str]]:
    """Return the last N log lines of the backend service (SERVICE_UNIT_NAME) via journald."""
    rows = await _read_journal_entries(get_settings().SERVICE_UNIT_NAME, lines=lines, level=level)
    for row in rows:
        row["message"] = _sanitize_log_message(row.get("message", ""))
    return rows


_LOG_FILE_PATH = default_log_file()


def _read_log_file_entries(path: Path, *, lines: int) -> list[dict[str, str]]:
    """Last N entries from the rotating JSON log file (the durable copy written by
    configure_logging, every record through the redaction filter). The logpack's first source
    (#1616); the activity log's fallback when journald didn't capture the uvicorn process output."""
    if not path.exists():
        return []
    try:
        raw = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    out: list[dict[str, str]] = []
    for line in raw[-lines:]:
        line = line.strip()
        if not line:
            continue
        try:
            entry = json.loads(line)
        except Exception:  # noqa: S112 — intentional best-effort skip
            continue
        # The traceback's last line joins the message, as `_read_journal_entries` does for a JSON
        # journal row (#1616): the logpack reads this file first, and an error row without it says
        # only what the caller wrote.
        message = str(entry.get("message", ""))
        exc_lines = [ln.strip() for ln in str(entry.get("exception", "")).splitlines() if ln.strip()]
        last_exc = next((ln for ln in reversed(exc_lines) if "Error" in ln or "Exception" in ln), "")
        if last_exc:
            message = f"{message} — {last_exc}"
        out.append({
            "timestamp": str(entry.get("timestamp", "")),
            "level": str(entry.get("level", "INFO")).upper(),
            "logger": str(entry.get("logger", "")),
            "message": message,
        })
    return out


async def _safe_journal(unit: str, *, lines: int) -> list[dict[str, str]]:
    """journald read that degrades to [] instead of raising, so one missing source never
    aborts the whole logpack."""
    try:
        return await _read_journal_entries(unit, lines=lines)
    except HTTPException:
        return []


def _config_snapshot() -> dict[str, object]:
    """Non-secret configuration so a logpack answers 'is this instance set up correctly'.
    Only booleans / names / paths — never keys, tokens or secrets."""
    s = get_settings()
    return {
        "environment": s.ENVIRONMENT,
        "debug": s.DEBUG,
        "log_format": s.LOG_FORMAT,
        "slow_request_ms": s.SLOW_REQUEST_MS,
        "database_url": redact_sensitive_text(s.DATABASE_URL),
        "api_token_set": bool(s.API_TOKEN),
        "enable_banking_configured": eb_app_id_configured(s.ENABLE_BANKING_APP_ID),
        "enable_banking_redirect_url": s.ENABLE_BANKING_REDIRECT_URL,
        "transaction_history_mode": getattr(s, "TRANSACTION_HISTORY_MODE", None),
        "assistant_provider": s.ASSISTANT_PROVIDER or "(none)",
        "assistant_key_present": bool(llm_providers.provider_key(s, s.ASSISTANT_PROVIDER)),
        "assistant_ollama_url": s.ASSISTANT_OLLAMA_URL if s.ASSISTANT_PROVIDER == "ollama" else "(n/a)",
        "assistant_model": s.ASSISTANT_MODEL or "(default)",
        "assistant_share_transactions": s.ASSISTANT_SHARE_TRANSACTIONS,
        "low_balance_threshold": s.LOW_BALANCE_THRESHOLD,
        "fx_auto_refresh": getattr(s, "FX_AUTO_REFRESH", None),
        "salary_cycle_enabled": getattr(s, "SALARY_CYCLE_ENABLED", None),
    }


def _sync_snapshot() -> dict[str, object]:
    """Bank-sync health: consent status, expiry, last error and per-account errors — the
    first thing to check when 'my data isn't loading'."""
    try:
        from app.services import sync_service

        return sync_service.get_sync_status().model_dump(mode="json")
    except Exception as exc:  # noqa: BLE001 — the diagnostics page shows the error as its answer
        return {"error": str(exc)[:200]}


async def _service_status() -> dict[str, object]:
    """systemd state + RESOURCE usage per unit — the figures `systemctl status` shows: a crash
    loop (n_restarts), memory growth (memory_peak_mb), CPU burn and the live PID/exit status."""
    out: dict[str, object] = {}
    settings = get_settings()
    if settings.BALANCE_DEPLOYMENT == "cloud":
        return out
    props = [
        "ActiveState", "SubState", "NRestarts", "ActiveEnterTimestamp",
        "MainPID", "ExecMainStatus", "TasksCurrent",
        "MemoryCurrent", "MemoryPeak", "CPUUsageNSec",
    ]
    for unit in (settings.SERVICE_UNIT_NAME, settings.FRONTEND_UNIT_NAME):
        raw: dict[str, str] = {}
        try:
            proc = await asyncio.create_subprocess_exec(
                "systemctl", "show", unit, *(f"--property={p}" for p in props),
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
            )
            stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=5)
            for line in stdout.decode().splitlines():
                key, sep, value = line.partition("=")
                if sep:
                    raw[key.strip()] = value.strip()
        except Exception:  # noqa: BLE001,S110 — intentional best-effort; failure must not break the flow
            pass

        def _num(key: str, _raw: dict[str, str] = raw) -> int | None:
            value = _raw.get(key, "")
            return int(value) if value.isdigit() else None

        mem, peak, cpu = _num("MemoryCurrent"), _num("MemoryPeak"), _num("CPUUsageNSec")
        out[unit] = {
            "active": raw.get("ActiveState", ""),
            "sub": raw.get("SubState", ""),
            "n_restarts": raw.get("NRestarts", ""),
            "active_since": raw.get("ActiveEnterTimestamp", ""),
            "main_pid": raw.get("MainPID", ""),
            "exec_main_status": raw.get("ExecMainStatus", ""),
            "tasks": raw.get("TasksCurrent", ""),
            "memory_mb": round(mem / 1_048_576, 1) if mem else None,
            "memory_peak_mb": round(peak / 1_048_576, 1) if peak else None,
            "cpu_seconds": round(cpu / 1_000_000_000, 1) if cpu else None,
        }
    return out


def _storage_info() -> dict[str, object]:
    """DB size + free disk — catches 'disk full' and a runaway database."""
    out: dict[str, object] = {}
    settings = get_settings()
    url = settings.DATABASE_URL
    cloud = settings.BALANCE_DEPLOYMENT == "cloud"
    db_path: Path | None = None
    if "sqlite" in url and ":///" in url:
        raw = url.split(":///", 1)[1]
        p = Path(raw)
        if not p.is_absolute():
            p = (BASE_DIR / raw).resolve()
        db_path = p
        if not cloud:
            out["db_path"] = str(p)
        if p.exists():
            out["db_size_bytes"] = p.stat().st_size
            for suffix in ("-wal", "-shm"):
                wal = Path(str(p) + suffix)
                if wal.exists():
                    out[f"db{suffix}_bytes"] = wal.stat().st_size
    if cloud:
        # The node's filesystem is shared with other tenants (#2330): the disk figures are the
        # quota the hosting side sets and what this tenant holds, from the one measurement the
        # disk alerts read. No quota, no disk figures.
        disk = disk_space.measure()
        if disk is not None:
            out["disk_free_bytes"] = disk.free_bytes
            out["disk_total_bytes"] = disk.total_bytes
            out["disk_used_pct"] = disk.used_pct
        return out

    try:
        target = db_path.parent if db_path and db_path.parent.exists() else BASE_DIR
        usage = shutil.disk_usage(target)
        out["disk_free_bytes"] = usage.free
        out["disk_total_bytes"] = usage.total
        out["disk_used_pct"] = round((usage.total - usage.free) / usage.total * 100, 1) if usage.total else None
    except Exception:  # noqa: BLE001,S110 — intentional best-effort; failure must not break the flow
        pass
    return out


def _migration_state() -> dict[str, object]:
    """DB schema revision vs the code's head — drift here explains a lot of 500s."""
    try:
        from alembic.config import Config as AlembicConfig
        from alembic.runtime.migration import MigrationContext
        from alembic.script import ScriptDirectory
        from sqlalchemy import create_engine

        cfg = AlembicConfig(str(BASE_DIR / "alembic.ini"))
        cfg.set_main_option("script_location", str(BASE_DIR / "alembic"))
        head = ScriptDirectory.from_config(cfg).get_current_head()
        sync_url = get_settings().DATABASE_URL.replace("+aiosqlite", "")
        with create_engine(sync_url).connect() as conn:
            current = MigrationContext.configure(conn).get_current_revision()
        return {"db_revision": current, "head_revision": head, "up_to_date": current == head}
    except Exception as exc:  # noqa: BLE001 — the diagnostics page shows the error as its answer
        return {"error": str(exc)[:200]}


def _error_summary(entries: list[dict[str, str]]) -> dict[str, object]:
    """A quick count + the most recent errors so a triager sees the problem at a glance."""
    errors = [e for e in entries if e.get("level") in ("ERROR", "CRITICAL", "EMERGENCY", "ALERT")]
    warnings = [e for e in entries if e.get("level") in ("WARNING", "NOTICE")]
    return {
        "error_count": len(errors),
        "warning_count": len(warnings),
        "recent_errors": [
            {"timestamp": e.get("timestamp", ""), "logger": e.get("logger", ""),
             "message": _sanitize_log_message(e.get("message", ""))[:300]}
            for e in errors[-10:]
        ],
    }


@router.get(
    "/logpack",
    summary="Download sanitized diagnostics logpack",
    description=(
        "Downloads a ZIP with privacy-safe diagnostics (sanitized service logs + runtime metadata) "
        "for troubleshooting without exposing sensitive financial values."
    ),
    dependencies=[Depends(require_api_token), Depends(_operator_actions_only)],
)
async def download_logpack(
    lines: int = Query(default=300, ge=50, le=500),
    include_frontend: bool = Query(default=True),
) -> Response:
    """Download a ZIP with sanitized service logs plus runtime metadata for diagnostics."""
    # Backend logs: prefer the durable JSON file (#1616). Every line in it passed the redaction
    # filter as one whole record; journald also holds what reached stderr beside the app's own
    # logging, and splits a multi-line record into lines the sanitizer below sees one at a time.
    # The journal is the fallback for a host where the file is missing or empty.
    settings = get_settings()
    backend_journal = await _safe_journal(settings.SERVICE_UNIT_NAME, lines=lines)
    backend_file = _read_log_file_entries(_LOG_FILE_PATH, lines=lines)
    backend_logs = backend_file if backend_file else backend_journal
    frontend_logs = (
        await _safe_journal(settings.FRONTEND_UNIT_NAME, lines=lines) if include_frontend else []
    )

    for row in backend_logs:
        row["message"] = _sanitize_log_message(row.get("message", ""))
    for row in frontend_logs:
        row["message"] = _sanitize_log_message(row.get("message", ""))

    version = await get_version()
    ocr = get_ocr_runtime_health()
    config = _config_snapshot()
    sync = _sync_snapshot()
    services = await _service_status()
    storage = _storage_info()
    migrations = _migration_state()
    error_summary = _error_summary(backend_logs)
    generated_at = datetime.now(UTC).isoformat()

    log_source = "file" if backend_file else ("journald" if backend_journal else "none")
    manifest = {
        "generated_at": generated_at,
        "scope": "sanitized_diagnostics",
        "app_version": version.app_version,
        "environment": version.environment,
        "python_version": version.python_version,
        "alembic_head": version.alembic_head,
        "ocr_ready": ocr.get("ready", False),
        "backend_log_source": log_source,
        "included_logs": {
            "backend": len(backend_logs),
            "backend_file": len(backend_file),
            "frontend": len(frontend_logs),
        },
        "error_summary": error_summary,
        "redaction": {
            "iban": True,
            "email": True,
            "token_like_fields": True,
            "euro_amounts": True,
            "amount_fields": True,
            "long_numeric_sequences": True,
        },
    }

    def _jsonl(rows: list[dict[str, str]]) -> str:
        return "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n"

    output = io.BytesIO()
    with zipfile.ZipFile(output, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", json.dumps(manifest, indent=2, ensure_ascii=False))
        zf.writestr("system/version.json", version.model_dump_json(indent=2))
        zf.writestr("system/ocr-health.json", json.dumps(ocr, indent=2, ensure_ascii=False))
        zf.writestr("system/config.json", json.dumps(config, indent=2, ensure_ascii=False))
        zf.writestr("system/sync-status.json", _sanitize_log_message(json.dumps(sync, indent=2, ensure_ascii=False)))
        zf.writestr("system/services.json", json.dumps(services, indent=2, ensure_ascii=False))
        zf.writestr("system/storage.json", json.dumps(storage, indent=2, ensure_ascii=False))
        zf.writestr("system/migrations.json", json.dumps(migrations, indent=2, ensure_ascii=False))
        zf.writestr("logs/backend.jsonl", _jsonl(backend_logs))
        if include_frontend:
            zf.writestr("logs/frontend.jsonl", _jsonl(frontend_logs))

    timestamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    filename = f"balance-logpack-{timestamp}.zip"
    return Response(
        content=output.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get(
    "/version",
    response_model=SystemVersion,
    summary="Application version and environment info",
    description="Returns the version (MAJOR.MINOR.patch+hash), Python version, Alembic head, DB size and uptime.",
)
async def get_version() -> SystemVersion:
    """Return version, Python version, Alembic head, DB size and uptime info."""
    settings = get_settings()
    db_path = _db_path()

    # Merchant count, best-effort and in a worker thread: a new connection parses the schema (#2138)
    def count_merchants() -> int:
        try:
            if db_path and db_path.exists():
                with closing(sqlite3.connect(str(db_path))) as conn:
                    return int(conn.execute("SELECT COUNT(*) FROM merchants").fetchone()[0])
        except Exception:  # noqa: S110 — intentional best-effort; failure must not break the flow
            pass
        return 0

    merchant_count = await asyncio.to_thread(count_merchants)

    cloud = settings.BALANCE_DEPLOYMENT == "cloud"
    return SystemVersion(
        app_version=current_version(),
        environment=settings.ENVIRONMENT,
        python_version=f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
        alembic_head=_alembic_head(),
        db_size_bytes=db_path.stat().st_size if db_path and db_path.exists() else 0,
        db_path="" if cloud else (str(db_path) if db_path else ""),
        uptime_seconds=time.monotonic() - _PROCESS_START,
        merchant_count=merchant_count,
    )


def _memory_info() -> dict[str, object]:
    """Total/available system RAM (Linux /proc/meminfo) — best-effort, empty off-Linux."""
    out: dict[str, object] = {}
    if get_settings().BALANCE_DEPLOYMENT == "cloud":
        return out
    try:
        values: dict[str, str] = {}
        for line in Path("/proc/meminfo").read_text().splitlines():
            key, sep, value = line.partition(":")
            if sep:
                values[key.strip()] = value.strip()
    except OSError:
        return out

    def _bytes(key: str) -> int | None:
        parts = values.get(key, "").split()
        return int(parts[0]) * 1024 if parts and parts[0].isdigit() else None

    total, available = _bytes("MemTotal"), _bytes("MemAvailable")
    if total:
        out["total_mb"] = round(total / 1_048_576, 1)
    if available is not None:
        out["available_mb"] = round(available / 1_048_576, 1)
    if total and available is not None:
        out["used_pct"] = round((total - available) / total * 100, 1)
    return out


@router.get(
    "/health",
    response_model=dict[str, object],
    summary="System health snapshot",
    description="A small system monitor: disk usage, system memory, database size, the systemd "
    "service state (incl. memory/CPU), OCR runtime health and the version. Read-only.",
)
async def get_system_health() -> dict[str, object]:
    """Return a compact system-health snapshot for the Settings monitor widget."""
    version = await get_version()
    # WHAT THIS INSTALL LETS THE SERVICE WRITE. Everything else on this card describes the machine;
    # this describes what the sandbox allows, which is the one thing that decides whether pressing
    # Save can work at all. It belongs beside the disk figure rather than in an error nobody sees
    # until they have already tried.
    writes = capability_health.collect()
    # Imported here, like `reschedule_sync_job` below: `app.main` imports this router, so a
    # module-level import closes the circle.
    from app.main import next_sync_run_at

    next_sync = next_sync_run_at()
    cloud = get_settings().BALANCE_DEPLOYMENT == "cloud"
    return {
        "version": version.model_dump(mode="json"),
        "storage": _storage_info(),
        "memory": _memory_info(),
        "services": await _service_status(),
        "ocr": get_ocr_runtime_health(),
        "writable": {
            "all_ok": writes.all_writable,
            # A cloud tenant is told whether it can write, not the container's paths (#2330).
            "targets": []
            if cloud
            else [
                {"name": t.name, "path": t.path, "writable": t.writable, "reason": t.reason}
                for t in writes.targets
            ],
        },
        "disk_alert_threshold_pct": get_settings().DISK_ALERT_THRESHOLD_PCT,
        # WHEN THE SYNC JOB IS NEXT DUE. APScheduler has always known it and nothing asked, so
        # "every 6 hours" was an interval with no moment attached — the settings panel now turns
        # it into "4x a day, next at 20:15". None when no scheduler is running or the job is
        # parked for having no linked bank, which is the honest answer rather than a computed
        # guess. It rides on health rather than on SyncStatus because that model is served from
        # `endpoints/sync.py`, a protected path, and this is a machine fact like uptime and disk.
        "next_sync_at": next_sync.isoformat() if next_sync else None,
    }


@router.get(
    "/ocr/health",
    response_model=OcrRuntimeHealth,
    summary="OCR runtime health",
    description="Reports whether local OCR dependencies are available on this host (tesseract and pdftoppm).",
)
async def get_ocr_health() -> OcrRuntimeHealth:
    """Report whether local OCR dependencies (tesseract, pdftoppm) are available."""
    return OcrRuntimeHealth(**get_ocr_runtime_health())


@router.get(
    "/integrations",
    response_model=IntegrationCatalog,
    summary="External services Balance may call",
    description=(
        "Lists every third-party API Balance may contact at runtime — with its purpose, the "
        "data sent, the auth method, and the per-install status (in use / available / off). A "
        "read-only transparency view for the self-hosting owner."
    ),
)
async def list_integrations(db: AsyncSession = Depends(get_db)) -> IntegrationCatalog:
    """Return the catalog of external (outbound) integrations with their per-install status."""
    from app.services.integrations_catalog import build_integration_catalog

    items = await build_integration_catalog(db)
    return IntegrationCatalog(items=[IntegrationItem(**item) for item in items])


@router.get(
    "/fx/rates",
    response_model=dict[str, object],
    summary="Current exchange rates",
    description="Returns the cached exchange rates (sourced from the ECB) as units of the installation's base "
    "currency per 1 unit of each currency, and the base they are in. `without_a_quote` lists the currencies "
    "whose rate was typed without an ECB quote: no figure the server makes converts at it, so a figure in "
    "such a currency is withheld. Use `POST /fx/refresh` to refresh.",
)
async def get_fx_rates(db: AsyncSession = Depends(get_db)) -> dict[str, object]:
    """Current exchange rates (base per 1 unit of currency) including the update time.

    IN THE INSTALLATION'S BASE (#1851): `fx.load_rates` holds euros per unit; each is divided by the
    base's own, so a euro base gets them as they are and a dollar base gets dollars per unit. A
    base whose own rate is missing converts nothing, so only the base itself is listed. A rate typed
    without an ECB quote is marked (`without_a_quote`, #1849): the server withholds what it holds,
    and the mark says which currency stopped it."""
    from sqlalchemy import select as sa_select

    from app.models.exchange_rate import ExchangeRate
    from app.services import fx, fx_health

    base = await fx.get_base_currency(db)
    eur_rates = await fx.load_rates(db)
    per_base = eur_rates.get(base)
    rates = {code: rate / per_base for code, rate in eur_rates.items()} if per_base else {}
    rates[base] = 1.0
    rows = await db.execute(sa_select(ExchangeRate.currency, ExchangeRate.updated_at))
    updated_at = {r.currency: r.updated_at.isoformat() for r in rows.all() if r.updated_at}
    without_a_quote = sorted(await fx_health.rates_without_a_quote(db))
    return {"base": base, "rates": rates, "updated_at": updated_at, "without_a_quote": without_a_quote}


@router.post(
    "/fx/refresh",
    response_model=dict[str, int],
    summary="Refresh exchange rates",
    description="Fetches current EUR-based exchange rates from the ECB and saves them to the database.",
)
async def refresh_fx_rates(db: AsyncSession = Depends(get_db)) -> dict[str, int]:
    """Refresh the exchange rates from the ECB eurofxref daily feed (F7), then judge a month kept
    open for want of a rate again, as the daily refresh does (#2240)."""
    from app.main import _scheduled_close_past_months
    from app.services import fx, month_catch_up

    try:
        updated = await fx.refresh_rates(db)
    except fx.FxRefreshError as exc:
        # 502: the ECB is upstream of us and it is upstream that failed. A 200 with a zero in it
        # was the same answer as "nothing to update", and the screen showed the same nothing for
        # both. Nothing was written, so the rates on file are still the last good ones.
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    if updated > 0 and await month_catch_up.kept_open_for_a_rate(db):
        await _scheduled_close_past_months()
    return {"updated": updated}


def _restart_command() -> list[str]:
    """`sudo -n systemctl restart <SERVICE_UNIT_NAME>` (#1114) — the unit comes from config, so a
    renamed or templated unit is restarted rather than answered with a 202 that does nothing."""
    return ["sudo", "-n", "/bin/systemctl", "restart", get_settings().SERVICE_UNIT_NAME]


def _do_restart() -> None:
    """Fires the restart command. The process terminates itself."""
    try:
        subprocess.run(  # noqa: S603 — subprocess: list-form, no shell, controlled PATH
            _restart_command(),
            check=True,
            timeout=15,
        )
    except Exception:
        logger.exception("Restart command failed.")


async def _delayed_restart() -> None:
    await asyncio.sleep(0.5)
    await asyncio.to_thread(_do_restart)


# How long a cloud tenant's backend may take to stop on its own before it is ended outright: an
# answer still streaming (the assistant's) would otherwise hold the old database open (#2231).
_CLOUD_EXIT_GRACE_S = 30.0


def _hard_exit() -> None:
    os._exit(0)


async def _delayed_exit() -> None:
    """A cloud tenant has no systemd (#2231): the backend stops itself once the answer is out, and
    the container's supervisor starts it again, on the database just put in place. SIGTERM is the
    server's own graceful stop (open answers finish, the shutdown hooks run); a stop that has not
    ended the process within the grace ends it outright."""
    await asyncio.sleep(0.5)
    timer = threading.Timer(_CLOUD_EXIT_GRACE_S, _hard_exit)
    timer.daemon = True
    timer.start()
    os.kill(os.getpid(), signal.SIGTERM)


# Item 1.7 — restart-rate-limit: prevent restart-DoS from rapid repetition.
_RESTART_MIN_INTERVAL_S = 30.0
_last_restart_request = 0.0


@router.post(
    "/restart",
    response_model=SystemRestartResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Restart backend service",
    description="Triggers `sudo systemctl restart <SERVICE_UNIT_NAME>` in the background. Rate-limited to 1 call per 30 seconds.",
    responses={429: {"description": "Too soon after previous restart"}, 503: {"description": "systemctl unavailable"}},
    dependencies=[Depends(_operator_actions_only)],
)
async def restart_backend(background: BackgroundTasks) -> SystemRestartResponse:
    """Trigger a backend service restart in the background (rate-limited)."""
    global _last_restart_request
    if shutil.which("systemctl") is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "systemctl unavailable.")
    now = time.monotonic()
    if now - _last_restart_request < _RESTART_MIN_INTERVAL_S:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Restart requested too recently; try again in a few seconds.",
        )
    _last_restart_request = now
    background.add_task(_delayed_restart)
    return SystemRestartResponse(accepted=True, detail="Backend restarting in a few seconds.")


class _VacuumResult(BaseModel):
    """Result of running SQLite VACUUM, reporting database file size before and after."""

    size_before_mb: float = Field(
        description="Database file size in megabytes before the VACUUM operation."
    )
    size_after_mb: float = Field(
        description="Database file size in megabytes after the VACUUM operation."
    )
    saved_mb: float = Field(
        description="Disk space reclaimed in megabytes (size before minus size after)."
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "size_before_mb": 12.5,
                "size_after_mb": 9.8,
                "saved_mb": 2.7,
            }
        }
    )


@router.post(
    "/vacuum",
    summary="Run SQLite VACUUM",
    description="Reclaims free pages from the database file. Safe to run at any time; takes a few seconds on large databases.",
    dependencies=[Depends(require_api_token), Depends(_operator_actions_only)],
)
async def run_vacuum() -> _VacuumResult:
    """Run SQLite VACUUM to reclaim free pages from the database file."""
    db_path = _db_path()
    if not db_path or not db_path.exists():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Database file not found.")

    size_before = db_path.stat().st_size

    def _vacuum() -> None:
        con = sqlite3.connect(str(db_path))
        try:
            con.execute("VACUUM")
            con.commit()
        finally:
            con.close()

    loop = asyncio.get_event_loop()
    await loop.run_in_executor(None, _vacuum)

    size_after = db_path.stat().st_size
    before_mb = size_before / 1_048_576
    after_mb = size_after / 1_048_576
    saved_mb = (size_before - size_after) / 1_048_576
    return _VacuumResult(
        size_before_mb=round(before_mb, 2),
        size_after_mb=round(after_mb, 2),
        saved_mb=round(saved_mb, 2),
    )


async def _require_database_step_up(
    request: Request,
    db: AsyncSession,
    current_password: str | None,
    totp_code: str | None,
    refused_event: str,
) -> AuthUser | None:
    """The step-up before the whole database is downloaded or replaced (#1759, #1959).

    The account's password and current code — the password alone while it has no authenticator —
    whatever let the request in: a session, the machine `API_TOKEN`, a named key. 403 rather than
    401, which the frontend reads as an ended session. Before setup there is no account to ask.
    """
    user = await auth_service.get_user(db)
    if user is not None:
        await _require_step_up(
            request, db, user, current_password, totp_code, refused_event=refused_event,
            refusal_status=status.HTTP_403_FORBIDDEN, code_required=user.totp_enabled,
        )
    # The spent code is written, and this request's connection let go, before the file is touched.
    await db.commit()
    return user


async def _renewed_session_cookie(
    request: Request, db: AsyncSession, user: AuthUser | None
) -> list[tuple[bytes, bytes]]:
    """The `Set-Cookie` of the new token a passed step-up issues (#1767), committed once the act is
    done: an error answer carries no cookie, so a token replaced before it signed the reader out."""
    held = Response()
    if user is not None:
        await _reissue_session(request, held, db, user)
        await db.commit()
    return [header for header in held.headers.raw if header[0] == b"set-cookie"]


_STEP_UP_FORM = (
    " The form fields `current_password` and `totp_code` (the current authenticator code; the "
    "password alone while the account has none) are verified first, once an account exists; a "
    "refusal answers 403 and is written to the login audit. The machine `API_TOKEN` is not exempt."
)


#: Room a download's work asks beside the database, as a multiple of the database (its log included):
#: the copy, and for `/backup/online` the gzip'd tarball beside it until the copy goes. Half the copy
#: again holds the tarball of a database that packs to under half its size, as SQLite files do.
_DOWNLOAD_ROOM = 1.5
#: And on top of the work, what stays free for the live database's own writes meanwhile.
_DOWNLOAD_FLOOR = 64 * 1_048_576
#: One download is built at a time, so two cannot both count on the same free space.
_DOWNLOAD_BUILD = asyncio.Lock()


def _require_room(folder: Path, work_bytes: int, doing: str = "build the backup") -> None:
    """507 unless `folder`'s disk holds `work_bytes` and the floor beside them."""
    needed = work_bytes + _DOWNLOAD_FLOOR
    free = shutil.disk_usage(folder).free
    if free < needed:
        raise HTTPException(
            status.HTTP_507_INSUFFICIENT_STORAGE,
            f"Not enough free disk space to {doing}: it needs about {needed // 1_048_576} MiB "
            f"beside the database, and {free // 1_048_576} MiB are free.",
        )


def _download_work_dir(db_path: Path) -> Path:
    """The folder one download is built in: on the database's own disk, never in /tmp.

    Where /tmp is a tmpfs (a Balance Cloud tenant's is, and counts against its memory) a copy there
    is a copy in memory, and with the daily copies off in the cloud this download is the owner's own
    copy on demand, so its size must follow the disk, not the memory. A hidden `.part` folder under
    `backups/`: the walks over the copies skip it, and the start's `_wipe_unfinished_backups`
    removes one a stopped process left. A disk without the room is refused with 507 before anything
    is written: a copy must not fill the disk the live database writes on. Called under
    `_DOWNLOAD_BUILD`.
    """
    database_bytes = sum(
        path.stat().st_size for path in (db_path, db_path.with_name(f"{db_path.name}-wal")) if path.exists()
    )
    _require_room(db_path.parent, int(database_bytes * _DOWNLOAD_ROOM))
    folder = db_path.parent / "backups"
    folder.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix=".download-", suffix=".part", dir=folder))


@router.post(
    "/backup",
    response_class=FileResponse,
    summary="Download database backup",
    description="Creates a consistent snapshot via `VACUUM INTO` (no live WAL streaming) and sends it as a file. Filename: `balance-YYYYMMDD-HHMMSS.db`." + _STEP_UP_FORM,
    responses={
        403: {"description": "Password or authenticator code incorrect"},
        404: {"description": "Database not found"},
        500: {"description": "Backup failed"},
        507: {"description": "Not enough free disk space beside the database to build the backup"},
    },
    dependencies=[Depends(require_api_token)],
)
async def download_backup(
    request: Request,
    current_password: str | None = Form(None, max_length=256),
    totp_code: str | None = Form(None, max_length=8),
    db: AsyncSession = Depends(get_db),
) -> FileResponse:
    """Create a consistent database snapshot via `VACUUM INTO` and send it as a file."""
    user = await _require_database_step_up(request, db, current_password, totp_code, "backup_refused")
    db_path = _db_path()
    if not db_path or not db_path.exists():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Database file not found.")
    timestamp = time.strftime("%Y%m%d-%H%M%S")
    filename = f"balance-{timestamp}.db"

    # A consistent snapshot, never the live file beside a WAL that a write may be halfway through.
    async with _DOWNLOAD_BUILD:
        snapshot_dir = _download_work_dir(db_path)
        snapshot_path = snapshot_dir / filename
        try:
            await _vacuum_into(db_path, snapshot_path)
        except BaseException as exc:  # a request cancelled meanwhile (a client gone, a stop) too (#2171)
            shutil.rmtree(snapshot_dir, ignore_errors=True)
            if not isinstance(exc, Exception):
                raise
            logger.exception("Backup snapshot failed.")
            raise HTTPException(
                status.HTTP_500_INTERNAL_SERVER_ERROR,
                "Could not create a consistent backup.",
            ) from exc

    try:
        cookie = await _renewed_session_cookie(request, db, user)
        await record_and_commit(
            db,
            kind="backup",
            event="backup.downloaded",
            detail={"filename": filename, "kilobytes": max(1, snapshot_path.stat().st_size // 1024)},
        )
    except BaseException:
        shutil.rmtree(snapshot_dir, ignore_errors=True)
        raise
    download = FileResponse(
        path=str(snapshot_path),
        media_type="application/octet-stream",
        filename=filename,
        background=BackgroundTask(shutil.rmtree, str(snapshot_dir), ignore_errors=True),
    )
    download.headers.raw.extend(cookie)
    return download


@router.get(
    "/export/data",
    summary="Export all data as a portable JSON bundle",
    description=(
        "Returns a single, documented JSON document with the user's core data — "
        "accounts, categories, rules, investments, manual assets/liabilities and "
        "transactions — so self-hosted integrations can build on it. Unlike "
        "`/backup` (a binary SQLite snapshot) this is an open, parseable format. "
        "Transactions are capped at 100,000 (newest first); `meta.transactions_truncated` "
        "flags when the cap was hit. Served as a downloadable attachment."
    ),
    dependencies=[Depends(require_api_token)],
)
async def export_data(db: AsyncSession = Depends(get_db)) -> Response:
    """Export accounts, categories, rules, investments, assets and transactions as JSON."""
    from app.services.data_export import build_export_bundle

    bundle = await build_export_bundle(db)
    timestamp = time.strftime("%Y%m%d-%H%M%S")
    payload = json.dumps(bundle, ensure_ascii=False, indent=2)
    return Response(
        content=payload,
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="balance-export-{timestamp}.json"'},
    )


@router.post(
    "/backup/online",
    response_class=FileResponse,
    summary="Download online database backup",
    description=(
        "Creates a consistent SQLite snapshot using the online backup API "
        "(`sqlite3.Connection.backup`) and sends it as a file. "
        "Keeps `/backup` (`VACUUM INTO`) available for compatibility." + _STEP_UP_FORM
    ),
    responses={
        403: {"description": "Password or authenticator code incorrect"},
        404: {"description": "Database not found"},
        500: {"description": "Backup failed"},
        507: {"description": "Not enough free disk space beside the database to build the backup"},
    },
    dependencies=[Depends(require_api_token)],
)
async def download_online_backup(
    request: Request,
    current_password: str | None = Form(None, max_length=256),
    totp_code: str | None = Form(None, max_length=8),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Create a consistent snapshot via the SQLite online backup API and send it as a file."""
    user = await _require_database_step_up(request, db, current_password, totp_code, "backup_refused")
    db_path = _db_path()
    if not db_path or not db_path.exists():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Database file not found.")
    timestamp = time.strftime("%Y%m%d-%H%M%S")
    db_filename = f"balance-{timestamp}.db"
    encrypted_filename = f"balance-backup-{timestamp}.bkp"

    async with _DOWNLOAD_BUILD:
        snapshot_dir = _download_work_dir(db_path)
        snapshot_path = snapshot_dir / db_filename
        archive_path = snapshot_dir / f"{db_filename}.tar.gz"
        encrypted_path = snapshot_dir / encrypted_filename
        try:
            await _online_backup_into(db_path, snapshot_path)

            # On disk, a chunk at a time (#1778); `Fernet(key).decrypt` gives the tarball back.
            def _encrypt() -> None:
                with tarfile.open(archive_path, mode="w:gz") as tar:
                    tar.add(str(snapshot_path), arcname=db_filename)
                snapshot_path.unlink()
                # The token is a third larger than the tarball, and both lie here until it is whole.
                _require_room(snapshot_dir, archive_path.stat().st_size * 4 // 3)
                encrypt_fernet_file(
                    derive_fernet_key(get_settings().SECRET_KEY, BACKUP_HKDF_INFO),
                    archive_path,
                    encrypted_path,
                )

            await asyncio.to_thread(_encrypt)
            # Opened before the directory goes: the response reads the open file, so nothing of the
            # backup stays on disk once the response lets go of it, whether it was sent or not.
            encrypted = encrypted_path.open("rb")
            size = os.fstat(encrypted.fileno()).st_size
        except HTTPException:
            raise
        except Exception as exc:
            logger.exception("Online backup snapshot failed.")
            raise HTTPException(
                status.HTTP_500_INTERNAL_SERVER_ERROR,
                "Could not create an online backup.",
            ) from exc
        finally:
            shutil.rmtree(snapshot_dir, ignore_errors=True)
    try:
        cookie = await _renewed_session_cookie(request, db, user)
        await record_and_commit(
            db,
            kind="backup",
            event="backup.downloaded",
            detail={"filename": encrypted_filename, "kilobytes": max(1, size // 1024)},
        )
    except BaseException:
        encrypted.close()
        raise

    def _chunks() -> Iterator[bytes]:
        with encrypted:
            while chunk := encrypted.read(1024 * 1024):
                yield chunk

    download = StreamingResponse(
        _chunks(),
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f'attachment; filename="{encrypted_filename}"',
            "Content-Length": str(size),
        },
    )
    download.headers.raw.extend(cookie)
    return download


@router.get(
    "/backup/recovery-key",
    response_model=RecoveryKeyStatus,
    summary="Recovery key of the backups",
    description=(
        "Whether this installation has a recovery key for its encrypted backups, and since when "
        "(#2081). Never the key itself: it is shown once, when it is made."
    ),
)
async def recovery_key_status(db: AsyncSession = Depends(get_db)) -> RecoveryKeyStatus:
    since = await backup_recovery_key.made_at(db)
    return RecoveryKeyStatus(exists=since is not None, since=since)


@router.post(
    "/backup/recovery-key",
    response_model=RecoveryKeyMade,
    summary="New recovery key",
    description=(
        "Makes a new recovery key and returns it this once; the server keeps only its public half. "
        "Every copy of the database on this server is sealed to it right after this answer, through the "
        "server's own slot (`copies` counts them); a copy already sent off-site keeps the old key until "
        "the off-site retention removes it. "
        "The form fields `current_password` and `totp_code` (the current authenticator code) are "
        "verified first; a refusal answers 403 and is written to the login audit. 409 while the "
        "account has no authenticator: setup makes the first key."
    ),
    responses={
        403: {"description": "Password or authenticator code incorrect"},
        409: {"description": "No account with an authenticator yet"},
    },
    dependencies=[Depends(require_api_token)],
)
async def make_recovery_key(
    request: Request,
    response: Response,
    background: BackgroundTasks,
    current_password: str | None = Form(None, max_length=256),
    totp_code: str | None = Form(None, max_length=8),
    db: AsyncSession = Depends(get_db),
) -> RecoveryKeyMade:
    """A new recovery key, behind the password and the code, and the copies on the server sealed to it."""
    user = await auth_service.get_user(db)
    if user is None or not user.totp_enabled:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Setup makes the first recovery key, after the account and its authenticator."
        )
    await _require_step_up(
        request, db, user, current_password, totp_code,
        refused_event="recovery_key_refused", refusal_status=status.HTTP_403_FORBIDDEN,
    )
    text, public, since = await backup_recovery_key.make(db)
    await auth_service.record_audit(
        db, username=user.username, event="recovery_key_made", success=True,
        ip_address=_client_ip(request), user_agent=_user_agent(request),
    )
    await db.commit()
    # Committed: nothing after this may cost the key's one answer (#2163), the seal and renewal neither.
    db_path = _db_path()
    copies = 0
    if db_path is not None:
        copies = await asyncio.to_thread(backup_recovery_key.copies_on_server, db_path.parent)
        background.add_task(
            backup_recovery_key.seal_copies, db_path.parent, get_settings().SECRET_KEY, public, database=db_path
        )
    try:
        response.headers.raw.extend(await _renewed_session_cookie(request, db, user))
    except Exception:
        logger.warning("The backups' new key is made; renewing this session's sign-in failed, it keeps the old one.", exc_info=True)
    return RecoveryKeyMade(recovery_key=text, since=since, copies=copies)


async def _vacuum_into(db_path: Path, target: Path) -> None:
    """Write a consistent copy of the SQLite DB to `target`."""

    def _run() -> None:
        conn = sqlite3.connect(str(db_path))
        try:
            conn.execute("VACUUM INTO ?", (str(target),))
        finally:
            conn.close()

    await asyncio.to_thread(_run)


async def _online_backup_into(db_path: Path, target: Path) -> None:
    """Write a consistent copy via the SQLite online backup API to `target`."""

    def _run() -> None:
        src = sqlite3.connect(str(db_path), timeout=30)
        dst = sqlite3.connect(str(target), timeout=30)
        try:
            src.backup(dst)
            dst.commit()
        finally:
            dst.close()
            src.close()

    await asyncio.to_thread(_run)



MAX_RESTORE_BYTES = 256 * 1024 * 1024  # 256 MB cap on an uploaded DB.
_RESTORE_CHUNK = 1024 * 1024
_SQLITE_MAGIC = b"SQLite format 3\x00"

# Prevent overlapping restores (destructive): simple in-memory gate.
_restore_in_progress = False


def _current_schema_version(db_path: Path) -> str | None:
    def _run() -> str | None:
        conn = sqlite3.connect(str(db_path))
        try:
            row = conn.execute("SELECT version_num FROM alembic_version").fetchone()
            return str(row[0]) if row else None
        except sqlite3.Error:
            return None
        finally:
            conn.close()

    return _run()


async def _stream_upload_to(file: UploadFile, target: Path, max_bytes: int) -> int:
    written = 0
    with target.open("wb") as fh:
        while True:
            chunk = await file.read(_RESTORE_CHUNK)
            if not chunk:
                break
            written += len(chunk)
            if written > max_bytes:
                raise HTTPException(
                    status.HTTP_413_CONTENT_TOO_LARGE,
                    f"Upload larger than {max_bytes} bytes.",
                )
            fh.write(chunk)
    return written


def _validate_sqlite_backup(candidate: Path, expected_version: str | None, live: Path) -> str | None:
    """Validate that `candidate` is a healthy Balance SQLite DB, with the triggers and views of `live`:
    no more (#2102: they run in `_keep_live_sign_in`'s writes), no fewer (#2155); return the version."""
    with candidate.open("rb") as fh:
        header = fh.read(16)
    if header != _SQLITE_MAGIC:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "File is not a valid SQLite database.",
        )

    conn = sqlite3.connect(str(candidate))
    try:
        integrity = str(conn.execute("PRAGMA integrity_check").fetchone()[0])
        if integrity.lower() != "ok":
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                f"Integrity check failed: {integrity}.",
            )
        if missing := restore_checks.missing_tables(candidate):
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                f"Database is missing expected tables: {', '.join(sorted(missing))}.",
            )
        row = conn.execute("SELECT version_num FROM alembic_version").fetchone()
        version = str(row[0]) if row else None
    finally:
        conn.close()

    if expected_version is not None and version != expected_version:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"Schema version of the backup ({version}) does not match the current "
            f"database ({expected_version}). Restore rejected.",
        )
    if difference := restore_checks.schema_difference(candidate, live):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"The backup {difference}. Restore rejected.",
        )
    return version


_SIGN_IN_TABLES = (
    "auth_users", "auth_sessions", "auth_recovery_codes", "auth_webauthn_credentials",
    "auth_webauthn_challenges", "api_keys", "login_audit", "auth_password_reset_tokens",
)


def _keep_live_sign_in(candidate: Path, db_path: Path) -> None:
    """The live account and every `_SIGN_IN_TABLES` row replace the backup's in `candidate` (#1959).

    An older backup brought back the sessions, passkeys, password, codes and keys that signing out
    everywhere or a new password had ended, and the reset links (a revoked one, a spent `full`
    link's setup grant, #2628) the live install no longer holds. The account keeps the backup's user id, which its data's
    rows name. With no account live (a new machine before setup), the backup's own sign-in stays.
    """
    conn = sqlite3.connect(str(candidate))
    try:
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute("ATTACH DATABASE ? AS live", (str(db_path),))

        def columns(table: str) -> list[str]:
            rows = conn.execute("SELECT name FROM pragma_table_info(?, 'live')", (table,))
            return [str(name) for (name,) in rows]

        live = (
            conn.execute("SELECT id FROM live.auth_users ORDER BY id LIMIT 1").fetchone()
            if columns("auth_users")
            else None
        )
        if live is None:
            return
        kept = conn.execute("SELECT id FROM main.auth_users ORDER BY id LIMIT 1").fetchone()
        owner = (kept or live)[0]
        for table in _SIGN_IN_TABLES:
            key, names = ("id" if table == "auth_users" else "user_id"), columns(table)
            quoted = ", ".join(f'"{name}"' for name in names)
            picked = ", ".join("?" if name == key else f'"{name}"' for name in names)
            only = " WHERE id = ?" if key == "id" else ""
            params = ((owner,) if key in names else ()) + ((live[0],) if only else ())
            conn.execute(f"DELETE FROM main.{table}")  # noqa: S608 — names from _SIGN_IN_TABLES
            conn.execute(
                f"INSERT INTO main.{table} ({quoted}) SELECT {picked} FROM live.{table}{only}",  # noqa: S608 — and the live schema
                params,
            )
        conn.commit()
    finally:
        conn.close()


def _keep_live_recovery_key(candidate: Path, db_path: Path) -> None:
    """The recovery key the owner holds now stays, as the sign-in does (#2081); with none live (a new
    machine before setup) the backup's own comes with it, the key it was opened with (`adopt`)."""
    conn = sqlite3.connect(str(candidate))
    try:
        conn.execute("ATTACH DATABASE ? AS live", (str(db_path),))
        tables = "SELECT 1 FROM {}.sqlite_master WHERE type = 'table' AND name = 'app_settings'"
        if conn.execute(tables.format("live")).fetchone() and conn.execute(tables.format("main")).fetchone():
            row = conn.execute(
                "SELECT value FROM live.app_settings WHERE key = ?", (backup_cipher.RECOVERY_KEY_SETTING,)
            ).fetchone()
            if row is not None:
                conn.execute(
                    "INSERT OR REPLACE INTO main.app_settings (key, value) VALUES (?, ?)",
                    (backup_cipher.RECOVERY_KEY_SETTING, row[0]),
                )
                conn.commit()
    finally:
        conn.close()


_replaced: list[sqlite3.Connection] = []
_fenced: list[int] = []
# SQLite's pending byte: a connection holds it for a moment on its way to a shared lock (unix VFS).
_PENDING_BYTE = 0x40000000
_F_OFD_SETLK = getattr(fcntl, "F_OFD_SETLK", 37)  # Linux's value; Python's fcntl may not name it


def _fence_other_processes(db_path: Path) -> int | None:
    """Hold the pending byte of the file being replaced against every other process (#2998); the
    copy swapped in after it is not fenced.
    The barrier's lock lives in the `-shm`, so another process (an operator script, a sqlite3 shell)
    that opened the path once the WAL/SHM had gone aside saw no writer in a log and an index of its
    own, and committed there; after the swap that log was replayed onto the restored copy. With the
    byte held its shared lock is refused before it opens a log. This process' connections share the
    barrier's lock and index and do not ask for the byte while the barrier holds its shared lock.
    An open-file-description lock: the fd is never closed before the restart, since closing any fd
    of the file drops this process' POSIX locks on it, SQLite's included. Linux only, where it runs."""
    if sys.platform != "linux":
        return None
    fence = _fence_fd(db_path)
    _lock_pending_byte(fence, fcntl.F_WRLCK)
    return fence


def _fence_fd(db_path: Path) -> int:
    """The fence's fd on the file now at `db_path`: one per file, opened once and kept until the
    restart (closing it would drop this process' POSIX locks on the file), so a refused or failed
    restore leaves no second one that a later probe would count as another opener."""
    here = os.stat(db_path)
    for fd in _fenced:
        with contextlib.suppress(OSError):
            held = os.fstat(fd)
            if (held.st_dev, held.st_ino) == (here.st_dev, here.st_ino):
                return fd
    fd = os.open(db_path, os.O_RDWR)
    _fenced.append(fd)
    return fd


def _lock_pending_byte(fd: int, lock_type: int) -> None:
    lock = struct.pack("hhqqii", lock_type, os.SEEK_SET, _PENDING_BYTE, 1, 0, 0)
    deadline = time.monotonic() + 5
    while True:
        try:
            fcntl.fcntl(fd, _F_OFD_SETLK, lock)
            return
        except OSError as exc:
            # another process on its way to a shared lock holds the byte for a moment
            if exc.errno not in (errno.EAGAIN, errno.EACCES) or time.monotonic() > deadline:
                raise
            time.sleep(0.01)


_F_SETLEASE = getattr(fcntl, "F_SETLEASE", 1024)  # Linux's values
_F_SETSIG = getattr(fcntl, "F_SETSIG", 10)
# How long a restore waits for another opener of the database to let go before it is refused (#3009).
_OPEN_ELSEWHERE_WAIT_S = 5.0


def _open_elsewhere(db_path: Path) -> bool:
    """Whether anything but the fence's fd has the database file open (#3009).
    A process that opened the file before a restore and reads it only after the restart reads the
    replaced file's pages through the restored copy's log, which it finds by name, and commits into
    that log: the restored database then holds rows of the old one. A process that had read before
    is no such danger (its log is the old file's, and SQLite neither checkpoints nor deletes a log
    on close once its database has moved), but its writes after the swap are lost. A write lease is
    granted only while no other open file description of the file exists, in any process and under
    any user, whatever locks it holds. It is let go at once; an open in that moment gets SIGURG,
    ignored by default, rather than SIGIO, which would end the process. This process' own
    connections count too, so the caller disposes of its pool first. False where the lease cannot
    be asked (not Linux, a file of another owner, a file system without leases): the restore goes
    on as before."""
    if sys.platform != "linux":
        return False
    fd = _fence_fd(db_path)
    try:
        fcntl.fcntl(fd, _F_SETSIG, signal.SIGURG)
        fcntl.fcntl(fd, _F_SETLEASE, fcntl.F_WRLCK)
    except OSError as exc:
        if exc.errno == errno.EAGAIN:
            return True
        logger.warning("Restore: cannot tell whether another process has the database open (%s).", exc.strerror)
        return False
    fcntl.fcntl(fd, _F_SETLEASE, fcntl.F_UNLCK)
    return False


async def _wait_until_alone(db_path: Path) -> None:
    """Wait a moment for every other opener of the database to let go (#3009), disposing of this
    process' pool before each look and closing the write-stamp watch's own connection, which stays
    open otherwise (and with it SQLite defers closing the pool's fds); 409 when one still has it open.
    A process that opens the file between the look and the swap, during the pre-restore copy, and
    first reads after the restart is not seen."""
    deadline = time.monotonic() + _OPEN_ELSEWHERE_WAIT_S
    while True:
        write_stamp.release(db_path)
        if not await asyncio.to_thread(_open_elsewhere, db_path):
            return
        if time.monotonic() > deadline:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "The database is open in another program (a sqlite3 shell, a script) or a task still "
                "running; close it and try again.",
            )
        await asyncio.sleep(0.1)
        await database.engine.dispose()


def _apply_restore(candidate: Path, db_path: Path) -> Path:
    """Create a pre-restore backup (encrypted, #2081), replace the live DB atomically, clean up WAL/SHM.
    From the copy to the restart (`_replaced`) no write reaches the live file nor the file it was, where
    a sign-out answered and was lost (#2163); the WAL/SHM go aside first, and back if the swap fails.
    `NoRoomForCopy` before anything is touched when the disk does not hold the copy (#2324); under
    `BALANCE_DEPLOYMENT=cloud` the older copies aside go once the swap is done."""
    database_backup.require_room(db_path)
    barrier = sqlite3.connect(str(db_path), timeout=30, isolation_level=None)
    aside: list[tuple[Path, Path]] = []
    fence: int | None = None
    try:
        barrier.execute("BEGIN IMMEDIATE")
        timestamp = time.strftime("%Y%m%d-%H%M%S")
        backups_dir = db_path.parent / "backups"
        backups_dir.mkdir(parents=True, exist_ok=True)
        pre_restore = backups_dir / f"pre-restore-{timestamp}.db"
        backup_cipher.snapshot(db_path, pre_restore, secret_key=get_settings().SECRET_KEY)

        _keep_live_sign_in(candidate, db_path)
        _keep_live_recovery_key(candidate, db_path)
        fence = _fence_other_processes(db_path)
        sides = [db_path.with_name(db_path.name + suffix) for suffix in ("-wal", "-shm")]
        for side in sides:
            if side.exists():
                aside.append((side, side.with_name(f".{side.name}.replaced")))
                os.replace(*aside[-1])
        # A connection opened since made a log of its own beside the live file
        # (#2998): it is the live file's, not the copy's, and goes before the copy is in place.
        for side in sides:
            side.unlink(missing_ok=True)
        # `candidate` is in the same directory as the DB → os.replace is atomic.
        os.replace(candidate, db_path)
    except BaseException:
        try:
            for side, moved in aside:
                os.replace(moved, side)
        finally:
            try:
                if fence is not None:
                    _lock_pending_byte(fence, fcntl.F_UNLCK)
            finally:
                barrier.close()
        raise
    _replaced.append(barrier)
    for _, moved in aside:
        moved.unlink(missing_ok=True)
    os.chmod(db_path, 0o600)
    database_backup.keep_only(pre_restore, db_path)
    return pre_restore


@router.post(
    "/restore",
    response_model=SystemRestoreResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Restore database from backup",
    description=(
        "Upload a `.db` file. Validates the SQLite magic header, integrity check and Alembic version. "
        "Automatically creates a pre-restore backup. Replaces the live DB atomically and restarts the backend."
        + _STEP_UP_FORM
        + " The live account, its sessions, passkeys, recovery codes and API keys and the login "
        "audit stay as they are: the backup's own come back only onto an installation with no "
        "account yet; onto such an installation, one with a setup token (`SETUP_TOKEN`, or any "
        "cloud installation) asks it in `X-Setup-Token` as `/auth/setup` does (403, "
        "`setup.token_required`), since the backup's account would claim it (#2625). A copy of "
        "another server, or the off-site copy, opens with the form field "
        "`recovery_key` (#2081); its encrypted columns are then re-keyed onto this server's "
        "`SECRET_KEY`. A copy that does not open answers 422 with `backup.copy_refused`. A disk that "
        "does not hold the upload, the files opened from it and the pre-restore backup beside the "
        "database answers 507 and changes nothing; the upload itself is counted before it is "
        "written (#2326)."
    ),
    responses={
        400: {"description": "Invalid or incompatible backup file"},
        403: {
            "description": "Password or authenticator code incorrect, or, with no account yet, "
            "not the installation's setup token"
        },
        409: {
            "description": "A restore is already running, or another program still has the database "
            "open after a few seconds' wait"
        },
        422: {"description": "Not a valid backup, or a copy that does not open (`backup.copy_refused`)"},
        507: {"description": "The disk does not hold the upload and its copies beside the database"},
    },
    dependencies=[Depends(require_api_token)],
)
async def restore_backup(
    request: Request,
    response: Response,
    file: UploadFile = File(...),
    current_password: str | None = Form(None, max_length=256),
    totp_code: str | None = Form(None, max_length=8),
    recovery_key: str | None = Form(None, max_length=200),
    db: AsyncSession = Depends(get_db),
) -> SystemRestoreResponse:
    """Restore the database from an uploaded backup file, then restart the backend."""
    global _restore_in_progress
    live_owner = await _require_database_step_up(request, db, current_password, totp_code, "restore_refused")
    if live_owner is None:
        # NOBODY'S YET (#2625): with no account there is no step-up to ask, and the backup's own
        # account comes in with it, so the restore would claim the installation. Where setup asks
        # the setup token, so does this, in `X-Setup-Token`: the machine `API_TOKEN` alone is not it.
        refuse_without_the_setup_token(request)
    db_path = _db_path()
    if db_path is None or not db_path.exists():
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Restore is only supported for an existing SQLite database.",
        )
    if _restore_in_progress:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "A restore is already running; wait for it to finish.",
        )

    _restore_in_progress = True
    timestamp = time.strftime("%Y%m%d-%H%M%S")
    upload_tmp = db_path.with_name(f".restore-upload-{timestamp}.tmp")
    try:
        # THE ROOM BEFORE THE FIRST BYTE (#2326): the upload and the one file opened from it (the
        # decrypted archive, or the plain copy) sit beside the database at once, each as large as
        # the upload says it is, or as an upload may be. The unpacked database of a `.bkp` is counted
        # once its header names its size, and the copy aside of the live database in `_apply_restore`.
        declared = min(file.size if file.size is not None else MAX_RESTORE_BYTES, MAX_RESTORE_BYTES)
        _require_room(db_path.parent, 2 * declared, "restore the backup")
        written = await _stream_upload_to(file, upload_tmp, MAX_RESTORE_BYTES)
        if written == 0:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "File is empty.")

        # Detect encrypted backup (.bkp = Fernet-encrypted tar.gz) and decrypt.
        original_filename = file.filename or ""
        made_under: str | None = None
        if original_filename.endswith(".bkp"):
            def _decrypt_and_extract(src: Path) -> Path:
                # On disk, a chunk at a time (#1778); opened once the token's signature checks out.
                archive = src.with_suffix(".tgz")
                try:
                    try:
                        decrypt_fernet_file(
                            derive_fernet_key(get_settings().SECRET_KEY, BACKUP_HKDF_INFO), src, archive
                        )
                    except InvalidToken as exc:
                        raise HTTPException(
                            status.HTTP_422_UNPROCESSABLE_CONTENT,
                            "Backup could not be decrypted. Check that the correct SECRET_KEY is active.",
                        ) from exc
                    # One file, no larger than an upload may be (#1769): sized from its header
                    # before a byte is unpacked, and the copy to disk stops at the limit as well.
                    with tarfile.open(archive, mode="r:gz") as tar:
                        member = tar.next()
                        if member is None or not member.isfile() or not member.name.endswith(".db"):
                            raise HTTPException(
                                status.HTTP_422_UNPROCESSABLE_CONTENT,
                                "Backup archive contains no .db file.",
                            )
                        too_large = HTTPException(
                            status.HTTP_400_BAD_REQUEST,
                            f"The database in the backup is larger than {MAX_RESTORE_BYTES} bytes.",
                        )
                        if member.size > MAX_RESTORE_BYTES:
                            raise too_large
                        _require_room(src.parent, member.size, "unpack the backup")
                        if tar.next() is not None:
                            raise HTTPException(
                                status.HTTP_400_BAD_REQUEST,
                                "Backup archive holds more than one file; a backup holds one database.",
                            )
                        extracted_path = src.with_suffix(".sqlite")
                        f_obj = tar.extractfile(member)
                        if f_obj is None:
                            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Could not read .db from archive.")
                        try:
                            with extracted_path.open("wb") as out:
                                copied = 0
                                while chunk := f_obj.read(_RESTORE_CHUNK):
                                    copied += len(chunk)
                                    if copied > MAX_RESTORE_BYTES:
                                        raise too_large
                                    out.write(chunk)
                        except BaseException:
                            extracted_path.unlink(missing_ok=True)
                            raise
                finally:
                    archive.unlink(missing_ok=True)
                src.unlink(missing_ok=True)
                return extracted_path

            upload_tmp = await asyncio.to_thread(_decrypt_and_extract, upload_tmp)
        elif await asyncio.to_thread(backup_cipher.is_encrypted, upload_tmp):
            # A copy (#2081), opened into a 0600 file beside the DB with this server's key, or with the
            # recovery key: one of another machine, or the off-site copy.
            def _decrypt_copy(src: Path) -> tuple[Path, str]:
                plain = src.with_suffix(".sqlite")
                try:
                    return plain, backup_cipher.decrypt_file(
                        src, plain, secret_key=get_settings().SECRET_KEY, recovery_key=recovery_key or None
                    )
                except backup_cipher.CopyRefused as exc:
                    raise HTTPException(
                        status.HTTP_422_UNPROCESSABLE_CONTENT, _sync_error("backup.copy_refused", str(exc))
                    ) from exc
                finally:
                    src.unlink(missing_ok=True)

            upload_tmp, made_under = await asyncio.to_thread(_decrypt_copy, upload_tmp)

        expected_version = _current_schema_version(db_path)
        restored_version = await asyncio.to_thread(
            _validate_sqlite_backup, upload_tmp, expected_version, db_path
        )
        cleared: tuple[str, ...] = ()
        if made_under is not None and made_under != get_settings().SECRET_KEY:
            try:  # the columns onto this server's key, before the live sign-in is written into it
                cleared = await backup_recovery_key.rekey(upload_tmp, made_under, get_settings().SECRET_KEY)
            except ValueError as exc:
                raise HTTPException(
                    status.HTTP_422_UNPROCESSABLE_CONTENT,
                    _sync_error("backup.copy_refused", "The copy's secrets do not open under the key it names."),
                ) from exc
        if made_under is not None and recovery_key:
            await asyncio.to_thread(backup_recovery_key.adopt, upload_tmp, recovery_key)
        # A pooled connection reads the file it opened (#2087): the pool's go before the swap, this
        # request's own with them, and any opened during the swap go after it.
        await db.close()
        await database.engine.dispose()
        await _wait_until_alone(db_path)
        pre_restore = await asyncio.to_thread(_apply_restore, upload_tmp, db_path)
        await database.engine.dispose()
    except HTTPException:
        upload_tmp.unlink(missing_ok=True)
        raise
    except database_backup.NoRoomForCopy as exc:
        upload_tmp.unlink(missing_ok=True)
        raise HTTPException(status.HTTP_507_INSUFFICIENT_STORAGE, str(exc)) from exc
    except Exception as exc:
        upload_tmp.unlink(missing_ok=True)
        logger.exception("Restore failed.")
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "Restore could not be completed; the current database is unchanged.",
        ) from exc
    finally:
        _restore_in_progress = False

    logger.info(
        "Database restored from upload (version=%s); pre-restore backup at %s; restarting.",
        restored_version,
        pre_restore,
    )

    # Into the database just put in place: the activity row, so the ledger says when and from what
    # it was restored, and this session's new token beside the ones carried over (#2102).
    async with AsyncSessionLocal() as log_db:
        try:
            if getattr(request.state, "session_id", None) is not None:
                owner = await auth_service.get_user(log_db)
                response.headers.raw.extend(await _renewed_session_cookie(request, log_db, owner))
        except SQLAlchemyError:
            logger.warning("Restore done; renewing this session's sign-in failed, it keeps the old one.", exc_info=True)
            await log_db.rollback()
        except HTTPException:
            logger.warning("Restore done; this session was signed out meanwhile, so it is not renewed.")
            await log_db.rollback()
        await record_and_commit(
            log_db,
            kind="backup",
            event="backup.restored",
            detail={
                "filename": (file.filename or "")[:120] or None,
                "restored_version": restored_version,
            },
        )

    # Restart automatically so the engine opens a fresh connection on the new DB.
    if get_settings().BALANCE_DEPLOYMENT == "cloud":
        asyncio.create_task(_delayed_exit())  # noqa: RUF006 — the process ends with this task
        detail = "Database restored. Backend restarting in a few seconds."
    elif shutil.which("systemctl") is not None:
        asyncio.create_task(_delayed_restart())  # noqa: RUF006
        detail = "Database restored. Backend restarting in a few seconds."
    else:
        detail = "Database restored. Restart the backend manually to load the change."
    # What a copy's secrets lost (#2163); its authenticator is replaced anyway while an account is live.
    lost = [what for what in cleared if live_owner is None or what != key_rotation.AUTHENTICATOR_LABEL]
    if lost:
        logger.warning("Restore done; cleared what did not open under the copy's key: %s.", "; ".join(lost))
        detail += f" Cleared, as they did not open under the key the copy names; set them up again: {'; '.join(lost)}."

    return SystemRestoreResponse(
        accepted=True,
        detail=detail,
        pre_restore_backup=str(pre_restore),
        restored_version=restored_version,
    )



from app.api.v1.endpoints import system_merchants as _system_merchants_module

router.include_router(_system_merchants_module.router)



_GITHUB_RELEASES_URL = "https://api.github.com/repos/{slug}/releases/latest"
_UPDATE_SCRIPT = BASE_DIR.parents[0] / "scripts" / "apply_update.sh"
_UPDATE_STATUS_FILE = data_dir() / "update_status.json"
# A RUN THAT NEVER REPORTS BACK (#1569, #2170). A run that ends without reaching its own recovery
# (killed, out of memory, a reboot) leaves `in-progress` for good. One whose file says it beats
# (`heartbeat`) moves the file's time every half minute, so three minutes without a move is a dead
# run, however long it builds (#2224); one without the beat is called failed an hour after its start.
_UPDATE_STALE_AFTER = timedelta(hours=1)
_UPDATE_SILENT_AFTER = timedelta(minutes=3)


def update_moved_at(path: Path) -> datetime:
    """When the update status file last moved, naive UTC like `now_utc()`; raises OSError as `stat` does."""
    return datetime.fromtimestamp(path.stat().st_mtime, UTC).replace(tzinfo=None)


def evaluate_update_status(raw: dict, moved: datetime) -> tuple[str, str | None]:
    """Judge the status and detail of an update run from its status object and when its file last moved
    (naive UTC, `update_moved_at`), for the status, the apply route and the backend's own wait alike (#2263)."""
    status_value = raw.get("status", "idle")
    detail = raw.get("detail")
    stamp = raw.get("started_at")
    beats = raw.get("heartbeat") is True

    if status_value == "in-progress":
        if beats:
            if now_utc() - moved > _UPDATE_SILENT_AFTER:
                status_value = "failed"
                detail = (
                    "the update stopped without an outcome: its heartbeat ended minutes ago; "
                    "the update's journal says where it stopped"
                )
        else:
            # No beat: aged from the later of its start and the file's last move, so a run that wrote a
            # stage lately is still running, and a start that cannot be read, or lies in the future,
            # leaves the move alone.
            age = now_utc() - moved
            if isinstance(stamp, str):
                with contextlib.suppress(ValueError):
                    stamp_age = now_utc() - datetime.strptime(stamp, "%Y%m%dT%H%M%SZ")
                    if stamp_age >= timedelta(0):
                        age = min(age, stamp_age)
            if age > _UPDATE_STALE_AFTER:
                status_value = "failed"
                detail = (
                    "no outcome recorded within an hour of the start; "
                    "the update's journal says where it stopped"
                )
    return str(status_value), (str(detail) if detail is not None else None)


def _parse_semver(v: str) -> tuple[int, ...] | None:
    """Parse ``v0.2.3`` / ``0.2.3`` / ``0.2.0+7.gade5093`` → ``(0, 2, 3)``; ``None`` if it is not
    a version at all.

    ``None`` rather than zeros, and that is the point. This used to coerce every unparseable part
    to 0, so a string that is not a version — a build id like ``build-1785136920077``, a branch
    name, an empty tag — came back as ``(0, 0, 0)``: the LOWEST possible version. Fed in as the
    running version that reads as "you are on 0.0.0", and the app would announce an update on
    every check. Refusing to guess is the safe direction; a comparison that cannot be made is not
    a comparison that says yes.

    Build metadata after ``+`` is dropped before comparing, per semver — which is what lets a dev
    build at ``0.2.0+7.gade5093`` still lose to the ``v0.2.1`` release.
    """
    clean = v.strip().lstrip("v").split("+")[0].split("-")[0]
    parts: list[int] = []
    for piece in clean.split(".")[:3]:
        if not piece.isdigit():
            return None
        parts.append(int(piece))
    if not parts:
        return None
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts)


@router.get(
    "/update/check",
    response_model=UpdateCheckResponse,
    summary="Check for Balance updates",
    description="Fetches the latest release from GitHub and compares it with the running version.",
    dependencies=[Depends(_operator_actions_only)],
)
async def check_for_update() -> UpdateCheckResponse:
    """Fetch the latest GitHub release and compare it with the running version."""
    import urllib.error
    import urllib.request

    current = current_version()
    checked_at = datetime.now(UTC).isoformat()

    def _latest_release() -> dict | None:
        slug = origin_slug()  # the repository whose tags the updater takes (#2224); git, so off the loop
        if slug is None:  # no GitHub repository to ask: unknown, which is not up to date (#2237)
            return None
        req = urllib.request.Request(  # noqa: S310 — https GitHub API URL; origin gives only a checked owner/name
            _GITHUB_RELEASES_URL.format(slug=slug),
            headers={"User-Agent": f"balance/{current}", "Accept": "application/vnd.github+json"},
        )
        with urllib.request.urlopen(req, timeout=5) as resp:  # noqa: S310
            return json.loads(resp.read().decode())

    try:
        data = await asyncio.to_thread(_latest_release)
    except Exception as exc:
        # A 404 from /releases/latest means no GitHub release is published yet, or a private
        # repository asked without its credential (401 too): we cannot tell, so it is "cannot
        # check", not up to date (#2263). Not a problem either way (don't flood the log).
        if isinstance(exc, urllib.error.HTTPError) and exc.code in (401, 404):
            logger.debug("Update check: no published GitHub release yet, or private repository (%d).", exc.code)
            can_check = False
        else:
            logger.warning("Update check failed: %s", exc)
            can_check = True
        return UpdateCheckResponse(
            current_version=current,
            latest_version=None,
            update_available=False,
            release_url=None,
            release_notes=None,
            checked_at=checked_at,
            can_check=can_check,
        )

    can_check = data is not None
    data = data or {}
    tag: str = data.get("tag_name", "")
    latest = tag.lstrip("v") if tag else None
    # Both sides must parse. If either does not, we do not know which is newer — and claiming an
    # update we cannot justify would push an operator through a restart for nothing.
    released = _parse_semver(tag) if tag else None
    running = _parse_semver(current)
    update_available = bool(released and running and released > running)
    body: str = data.get("body", "") or ""
    notes = body[:1000] if body else None

    return UpdateCheckResponse(
        current_version=current,
        latest_version=latest,
        update_available=update_available,
        release_url=data.get("html_url"),
        release_notes=notes,
        checked_at=checked_at,
        can_check=can_check,
    )


_UPDATE_MIN_INTERVAL_S = 300.0
# Never pressed: minus infinity, not 0.0. time.monotonic() counts from boot, so 0.0 held the first
# press of a box (or a CI runner) up less than five minutes as "requested recently".
_last_update_request = float("-inf")


def _update_journal_command() -> str:
    # `journalctl -u` finds only system units even as root; a --user unit needs
    # the raw _SYSTEMD_USER_UNIT= field match instead (see ADR-0014).
    unit = get_settings().SELF_UPDATE_UNIT_NAME
    if os.geteuid() == 0:
        return f"journalctl -u {unit}"
    return f"journalctl _SYSTEMD_USER_UNIT={unit}.service"


async def _run_update() -> None:
    """Run the update script detached from this service's cgroup.

    ``apply_update.sh`` triggers ``systemctl restart balance.service`` partway
    through; with the default ``KillMode=control-group`` that SIGTERMs every process
    in the service cgroup — including this script — so its smoke-check + auto-rollback
    would never run if launched as a plain child. We therefore launch it as a transient
    systemd unit outside that cgroup, which survives the restart.
    ``--collect`` reaps the unit when it exits.

    ADR-0014: on a hardened install (``User=balance``), this launches into the
    service user's OWN systemd **user-session** manager (``systemd-run --user``),
    not PID 1's system-wide one — a user always has full, unprivileged control over
    their own session, so this needs no sudoers grant at all. Requires
    ``loginctl enable-linger balance`` (``scripts/migrate_to_hardened_service.sh``)
    so that session manager exists and stays up without an interactive login;
    without it this falls back to the inline path with a clear log line, same as
    ``systemd-run`` being entirely absent.

    Deliberately NOT ``systemd-run`` (no ``--user``) with a sudoers grant: that would
    let a compromised ``balance`` account — which already owns and can edit every
    script under ``/opt/balance``, including this one — trivially escalate to root by
    rewriting ``apply_update.sh`` and having the sudo-permitted launcher run it as
    root. See ADR-0014 (``docs/decisions.md``) for the full reasoning; do not "fix"
    a future report of this by adding that grant.

    A legacy root install (pre-hardening) still uses the system-wide launch — running
    a transient *system* unit as root, from a process already running as root, has no
    equivalent privilege question.
    """
    script = _UPDATE_SCRIPT
    if not script.exists():
        logger.error("Update script not found at %s", script)
        return
    is_root = os.geteuid() == 0
    unit = get_settings().SELF_UPDATE_UNIT_NAME
    try:
        if shutil.which("systemd-run") is not None:
            run_args = (
                ["systemd-run", "--collect", "--quiet", "--unit", unit]
                if is_root
                else [
                    "systemd-run", "--user", "--collect", "--quiet",
                    "--unit", unit,
                ]
            )
            proc = await asyncio.create_subprocess_exec(
                *run_args,
                "--description", "Balance in-app self-update",
                "bash", str(script),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
            stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=30)
            if proc.returncode == 0:
                scope = "--user " if not is_root else ""
                logger.info(
                    "Update launched as transient %sunit %s.service (logs: %s).",
                    scope, unit, _update_journal_command(),
                )
            else:
                logger.error(
                    "Failed to launch detached update unit (exit=%s): %s. "
                    "If this is a hardened install, check 'loginctl show-user balance "
                    "-p Linger' reports Linger=yes (scripts/migrate_to_hardened_service.sh).",
                    proc.returncode, stdout.decode()[-1000:],
                )
        else:
            # No systemd (non-systemd host / container): run inline. The update still
            # completes, but its rollback may not survive a restart on this host.
            logger.warning("systemd-run unavailable; running update inline (rollback may not survive a restart).")
            proc = await asyncio.create_subprocess_exec(
                "bash", str(script),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
            stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=300)
            logger.info("Update script finished (exit=%s): %s", proc.returncode, stdout.decode()[-2000:])
    except Exception:
        logger.exception("Update script failed.")


@router.post(
    "/update/apply",
    response_model=UpdateApplyResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Apply available update",
    description=(
        "Runs `scripts/apply_update.sh` in the background: moves to the newest release, the one "
        "`/update/check` reads (or, on the update channel `main`, pulls main), uv sync, "
        "alembic upgrade, deploys that release's ready-made bundles (on `main`: npm build), "
        "systemctl restart. Refused while `/update/status` reads `in-progress`; "
        "rate-limited to 1 call per 5 minutes."
    ),
    responses={
        409: {"description": "An update is running (`update.in_progress`)"},
        429: {"description": "Update requested within the last five minutes"},
        503: {"description": "Update script not found"},
    },
    dependencies=[Depends(_operator_actions_only)],
)
async def apply_update(background: BackgroundTasks) -> UpdateApplyResponse:
    """Run the update script in the background (rate-limited)."""
    global _last_update_request

    if not _UPDATE_SCRIPT.exists():
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Update script not found. Installation incomplete.",
        )
    # One run at a time, by the status's verdict (#2237): a run from a terminal is not in the limit below.
    if (await get_update_status()).status == "in-progress":
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail={"code": "update.in_progress", "message": "An update is running; wait for it to finish."},
        )

    now = time.monotonic()
    if now - _last_update_request < _UPDATE_MIN_INTERVAL_S:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Update already requested recently; please wait.",
        )
    _last_update_request = now
    background.add_task(_run_update)
    # The activity log (19 September 2026): the press, with the version it starts from. The
    # outcome belongs to the update status file; a restart ends this process before it could write.
    async with AsyncSessionLocal() as log_db:
        await record_and_commit(
            log_db,
            kind="update",
            event="update.started",
            detail={"from_version": current_version()},
        )
    return UpdateApplyResponse(
        accepted=True,
        detail="Update started. The app restarts automatically once everything is done.",
    )


@router.get(
    "/update/status",
    response_model=UpdateStatusResponse,
    summary="Read the status of the most recent update run",
    description=(
        "Read-only. Reports the stage/status `apply_update.sh` last wrote to "
        "backend/data/update_status.json — in particular, a failure "
        "*before* the post-restart smoke check, which the 202 from `/update/apply` "
        "alone can't tell you about. A run still `in-progress` whose heartbeat stopped "
        "three minutes ago, or one without a heartbeat an hour after the later of its start "
        "and the status file's last change, reads as `failed`: it stopped without recording "
        "an outcome."
    ),
    dependencies=[Depends(_operator_actions_only)],
)
async def get_update_status() -> UpdateStatusResponse:
    """Read `update_status.json`; never raises — a missing/corrupt file just reads as idle."""
    try:
        moved = update_moved_at(_UPDATE_STATUS_FILE)
        raw = json.loads(_UPDATE_STATUS_FILE.read_text())
        if not isinstance(raw, dict):
            raise ValueError("not a status object")  # JSON, but no object: corrupt, as below (#2170)
        status_value, detail = evaluate_update_status(raw, moved)
        stamp = raw.get("started_at")
        stage_elapsed = None
        stage_stamp = raw.get("stage_started_at")
        if status_value == "in-progress" and isinstance(stage_stamp, str):
            try:
                stage_age = now_utc() - datetime.strptime(stage_stamp, "%Y%m%dT%H%M%SZ")
                stage_elapsed = max(0, int(stage_age.total_seconds()))
            except ValueError:
                stage_elapsed = None
        return UpdateStatusResponse(
            stage=raw.get("stage", "none"),
            status=status_value,
            previous_commit=raw.get("previous_commit"),
            started_at=stamp,
            stage_elapsed_seconds=stage_elapsed,
            detail=detail,
            journal_command=_update_journal_command(),
        )
    except (OSError, ValueError):  # a missing file, bad JSON, or a field the response refuses
        return UpdateStatusResponse(stage="none", status="idle", journal_command=_update_journal_command())
