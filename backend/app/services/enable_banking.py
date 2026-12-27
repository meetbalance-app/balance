"""Enable Banking AIS API client.

Authentication uses signed RS256 JWT bearer tokens. The ``kid`` header carries
the app identifier; no separate ``App-Id`` HTTP header is sent.
"""
from __future__ import annotations

import asyncio
import contextlib
import functools
import json
import logging
import math
import random
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx
import jwt  # PyJWT
from cryptography.exceptions import UnsupportedAlgorithm

from app.core.config import eb_app_id_configured, get_settings
from app.core.redaction import redact_sensitive_text

logger = logging.getLogger(__name__)

# Retry transient failures (5xx, 429, network errors). Do not retry other 4xx.
_RETRY_STATUS_CODES = {429, 500, 502, 503, 504}
_MAX_RETRIES = 3
_BASE_BACKOFF_SECONDS = 0.5
# The longest one retry waits, whatever the bank's Retry-After asks (#1700).
_MAX_RETRY_AFTER_SECONDS = 30.0
_MAX_ERROR_TEXT_CHARS = 500
# The consent duration asked of a bank that does not say what it grants (#1038). Every call used
# to ask 90 days whatever the bank: Rabobank NL grants 180, and the reader re-authorised twice as
# often as needed. `start_auth` asks the bank's own `maximum_consent_validity` first.
DEFAULT_CONSENT_DAYS = 90
# The shortest RSA key the client signs with (#1791): 2048 bits, the floor current guidance sets
# for RSA signatures (NIST SP 800-131A). The upload (`POST /system/cert`) refuses a shorter key; one
# already in place, uploaded before or copied by hand, is refused where the client loads it.
MIN_RSA_KEY_BITS = 2048

# ASPSP error codes that mean the session itself is gone: expired, revoked or closed (by the reader
# or a re-link, #1034, #1177). Every call is refused until the bank is linked again (#1972).
SESSION_GONE_ERROR_CODES = frozenset({"EXPIRED_SESSION", "REVOKED_SESSION", "CLOSED_SESSION"})
# ...and those that cut a request off midway: the un-fetched (oldest) pages are missing.
SESSION_INTERRUPTED_ERROR_CODES = SESSION_GONE_ERROR_CODES | {"WRONG_CONTINUATION_KEY"}


class EnableBankingError(Exception):
    def __init__(
        self,
        message: str,
        status_code: int | None = None,
        error_code: str | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        # ASPSP ``ErrorCode`` parsed from the response body when present
        # (e.g. ``EXPIRED_SESSION``).  ``None`` when the body carried no code.
        self.error_code = error_code

    @property
    def is_session_gone(self) -> bool:
        """True when the session itself is gone, and only linking the bank again brings it back."""
        # A 410 is the session itself being gone (#1043). NOT a 401: measured 2,540 times on the
        # maintainer's dev box, a bare 401 is "Wrong signature" — the key, never the session — and
        # would send the reader to re-link a bank whose consent is fine.
        return self.error_code in SESSION_GONE_ERROR_CODES or self.status_code == 410

    @property
    def is_session_interrupted(self) -> bool:
        """True when the error cut a request off midway: during pagination the un-fetched (oldest)
        pages are missing, so the account is incompletely synced."""
        return self.error_code in SESSION_INTERRUPTED_ERROR_CODES or self.is_session_gone


def _parse_error_code(raw_body: str) -> str | None:
    """Extract the ASPSP ``ErrorCode`` from a JSON error response body.

    Enable Banking returns errors as ``{"code": "...", "message": "..."}``.
    Returns ``None`` when the body is not JSON or carries no recognizable code.
    """
    if not raw_body:
        return None
    try:
        payload = json.loads(raw_body)
    except (ValueError, TypeError):
        return None
    if not isinstance(payload, dict):
        return None
    for key in ("code", "error_code", "errorCode", "error"):
        value = payload.get(key)
        if isinstance(value, str) and value:
            return value
    return None


def _redact_error_text(raw: str) -> str:
    """Redact sensitive values from upstream error payload text."""
    return redact_sensitive_text(raw, max_length=_MAX_ERROR_TEXT_CHARS)


@functools.lru_cache(maxsize=1)
def _signing_key(private_key: bytes) -> Any:
    """The PEM parsed once per key (#1776), by the same step `jwt.encode` runs on bytes. It ran
    that step on every request, 68 ms of CPU each (measured by #1698); a parsed key it takes as it
    is. Keyed on the bytes, so a key uploaded under Settings → Enable Banking is parsed by the next
    client; one entry, so the key it replaced is not held on to.

    A key shorter than MIN_RSA_KEY_BITS is refused here, before any signature (#1791). A refusal is
    not cached, so the key that replaces it is read afresh."""
    key = jwt.get_algorithm_by_name("RS256").prepare_key(private_key)
    if key.key_size < MIN_RSA_KEY_BITS:
        logger.warning(
            "Enable Banking private key not used: RSA %d bits, below the %d-bit minimum.",
            key.key_size,
            MIN_RSA_KEY_BITS,
        )
        raise EnableBankingCertError(
            f"The Enable Banking private key is an RSA key of {key.key_size} bits, and Balance signs "
            f"only with keys of {MIN_RSA_KEY_BITS} bits or more: create a longer key, register its "
            "certificate in the Enable Banking Control Panel, and upload the key under "
            "Settings → Enable Banking."
        )
    return key


def _make_jwt(app_id: str, private_key: bytes) -> str:
    now = datetime.now(tz=UTC)
    iat = int(now.timestamp())
    payload = {
        "iss": "enablebanking.com",
        "aud": "api.enablebanking.com",
        "iat": iat,
        "exp": iat + 3600,
    }
    headers = {"kid": app_id}
    return jwt.encode(payload, _signing_key(private_key), algorithm="RS256", headers=headers)


class EnableBankingCertError(EnableBankingError):
    """The private key file cannot be read (#1099), or holds a key too short to sign with (#1791):
    a setup gap on this machine, not a provider failure — but an `EnableBankingError` all the same,
    so every caller that already catches those (the background sync, the expiry check) logs the
    sentence instead of a stack trace."""


class EnableBankingNotConfiguredError(EnableBankingError):
    """No Enable Banking app id is set, or only the `.env.example` placeholder (#2251): the backend
    starts without one, and the client is never built on it. An `EnableBankingError`, like the
    certificate's, so every caller that catches those already has a sentence instead of a trace."""


class EnableBankingClient:
    def __init__(self) -> None:
        settings = get_settings()
        if not eb_app_id_configured(settings.ENABLE_BANKING_APP_ID):
            raise EnableBankingNotConfiguredError(
                "Enable Banking is not configured: "
                "enter the app ID under Settings → Enable Banking."
            )
        self._base_url = settings.ENABLE_BANKING_BASE_URL
        self._app_id = settings.ENABLE_BANKING_APP_ID
        try:
            self._private_key = settings.ENABLE_BANKING_CERT_PATH.read_bytes()
        except OSError as exc:
            # Read here, at construction, and named here: the routes open the client outside their
            # `try`, and a bare FileNotFoundError from this line was a 500 on exactly the install
            # that has nothing else to say what is missing — a fresh one without a certificate.
            raise EnableBankingCertError(
                f"The Enable Banking private key cannot be read at {settings.ENABLE_BANKING_CERT_PATH} "
                f"({exc.strerror or type(exc).__name__}): upload the certificate under "
                "Settings → Enable Banking."
            ) from exc
        # Parsed where it is loaded (#1791), so a key too short to sign with is refused here, as a
        # missing one is, before any request. A PEM that does not parse at all is left to fail
        # where it always has, at the first signature.
        with contextlib.suppress(jwt.InvalidKeyError, TypeError, UnsupportedAlgorithm):
            _signing_key(self._private_key)
        self._client: httpx.AsyncClient | None = None

    def _headers(self) -> dict[str, str]:
        token = _make_jwt(self._app_id, self._private_key)
        # The API spec only requires `Authorization: Bearer <JWT>`.
        # The JWT `kid` header already identifies the app.
        return {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
        }

    async def __aenter__(self) -> EnableBankingClient:
        self._client = httpx.AsyncClient(base_url=self._base_url, timeout=30.0)
        return self

    async def __aexit__(self, *_: Any) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    def _assert_open(self) -> httpx.AsyncClient:
        if self._client is None:
            raise RuntimeError("Use as async context manager.")
        return self._client

    async def _request_with_retry(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json: Any = None,
    ) -> Any:
        """Execute one request with bounded retries and jittered backoff.

        Retries on:
          * ``httpx.RequestError`` (network/timeout)
          * HTTP ``429`` and ``5xx``
        Returns immediately on other ``4xx`` statuses.
        """
        client = self._assert_open()
        last_exc: Exception | None = None

        for attempt in range(_MAX_RETRIES + 1):
            try:
                response = await client.request(
                    method,
                    path,
                    params=params or None,
                    json=json,
                    headers=self._headers(),
                )
                if response.status_code in _RETRY_STATUS_CODES and attempt < _MAX_RETRIES:
                    retry_after_raw = response.headers.get("Retry-After")
                    delay = self._compute_backoff(attempt, retry_after_raw)
                    logger.warning(
                        "Enable Banking %s %s → %d, retry %d/%d in %.2fs",
                        method,
                        path,
                        response.status_code,
                        attempt + 1,
                        _MAX_RETRIES,
                        delay,
                    )
                    await asyncio.sleep(delay)
                    continue
                response.raise_for_status()
                try:
                    return response.json()
                except ValueError as exc:
                    # AN ANSWER THAT CANNOT BE READ IS NOT ONE (#1776). A 200 with an empty or an
                    # HTML body (a maintenance page) left here as JSONDecodeError, which no caller
                    # takes for a provider error: the whole sync stopped, naming no account. Not
                    # asked again, like any other answer; the body is not quoted, only its size.
                    logger.warning(
                        "Enable Banking %s %s → %d with a body that is not JSON (%d bytes)",
                        method,
                        path,
                        response.status_code,
                        len(response.content),
                    )
                    raise EnableBankingError(
                        f"Enable Banking answered {response.status_code} for {path} "
                        "with a body that is not JSON",
                        status_code=response.status_code,
                    ) from exc
            except httpx.HTTPStatusError as exc:
                raw_response_text = exc.response.text or ""
                error_code = _parse_error_code(raw_response_text)
                safe_response_text = _redact_error_text(raw_response_text)
                request_target = exc.request.url.path
                # Log the REASON for every bank 4xx (it is otherwise raised and possibly
                # swallowed up the stack — a tester once saw "POST /auth → 400" with no
                # explanation). The response text is already redacted; truncate for size.
                logger.warning(
                    "Enable Banking %s %s → %d (error_code=%s): %s",
                    method,
                    path,
                    exc.response.status_code,
                    error_code or "?",
                    safe_response_text[:300] or "(empty response body)",
                )
                raise EnableBankingError(
                    f"Enable Banking API error {exc.response.status_code} "
                    f"for {request_target}: {safe_response_text}",
                    status_code=exc.response.status_code,
                    error_code=error_code,
                ) from exc
            except httpx.RequestError as exc:
                last_exc = exc
                if attempt >= _MAX_RETRIES:
                    break
                delay = self._compute_backoff(attempt, None)
                logger.warning(
                    "Enable Banking %s %s network error (%s), retry %d/%d in %.2fs",
                    method,
                    path,
                    exc,
                    attempt + 1,
                    _MAX_RETRIES,
                    delay,
                )
                await asyncio.sleep(delay)

        raise EnableBankingError(
            f"Network error after {_MAX_RETRIES} retries: {last_exc}"
        ) from last_exc

    @staticmethod
    def _compute_backoff(attempt: int, retry_after_header: str | None) -> float:
        if retry_after_header:
            try:
                seconds = float(retry_after_header)
            except (TypeError, ValueError):
                seconds = math.nan
            # Honoured up to the bound (#1700): a day's Retry-After held the sync slot for up to
            # three days, and `inf` never returned. `inf`, `nan`, a negative number and an HTTP date
            # are unreadable and take the backoff below, as if the bank had sent no header.
            if math.isfinite(seconds) and seconds >= 0:
                return min(seconds, _MAX_RETRY_AFTER_SECONDS)
            logger.debug(
                "Malformed Retry-After header %r; using exponential backoff.",
                retry_after_header,
            )
        # Exponential: 0.5, 1.0, 2.0 … met ±20% jitter.
        base = _BASE_BACKOFF_SECONDS * (2 ** attempt)
        jitter = base * 0.2 * (random.random() * 2 - 1)  # noqa: S311 — non-crypto: seeded demo data / retry-backoff jitter
        return max(0.05, base + jitter)

    async def _get(self, path: str, **params: Any) -> Any:
        return await self._request_with_retry("GET", path, params=params)

    async def _post(self, path: str, json: Any) -> Any:
        return await self._request_with_retry("POST", path, json=json)


    async def consent_days(self, aspsp_name: str, aspsp_country: str, psu_type: str = "personal") -> int:
        """How long a consent this bank grants at most, in days (#1038): `maximum_consent_validity`
        from `/aspsps` (seconds), or `DEFAULT_CONSENT_DAYS` when the bank does not say or is not
        in the list. No cap of our own: the platform maximum is nowhere in this tree, and a value
        the bank states is the bank's to state."""
        data = await self._get("/aspsps", country=aspsp_country, psu_type=psu_type, service="AIS")
        banks = data.get("aspsps", data) if isinstance(data, dict) else data
        for bank in banks or []:
            if isinstance(bank, dict) and bank.get("name") == aspsp_name:
                seconds = bank.get("maximum_consent_validity")
                if isinstance(seconds, int | float) and seconds > 0:
                    return max(1, int(seconds // 86400))
        return DEFAULT_CONSENT_DAYS

    async def start_auth(
        self,
        aspsp_name: str,
        aspsp_country: str,
        redirect_url: str,
        valid_days: int | None = None,
        state: str | None = None,
        psu_type: str = "personal",
    ) -> str:
        """
        Start OAuth authorization via ``POST /auth``.

        Returns the redirect URL where the PSU must be sent.

        ``valid_days`` left at ``None`` asks the bank's own maximum (``consent_days``); a caller
        that passes a number gets that number (#1038).

        ``psu_type`` should match the PSU's account type at the bank.  Per the
        Enable Banking spec a mismatch "can result in authorization failures or
        the inability to see expected accounts."  Defaults to ``"personal"``
        (the most common case); pass ``"business"`` for corporate accounts.
        """
        if valid_days is None:
            valid_days = await self.consent_days(aspsp_name, aspsp_country, psu_type)
        valid_until = (datetime.now(tz=UTC) + timedelta(days=valid_days)).isoformat()
        body = {
            "access": {"valid_until": valid_until},
            "aspsp": {"name": aspsp_name, "country": aspsp_country},
            "state": state or self._app_id,
            "redirect_url": redirect_url,
            "psu_type": psu_type,
        }
        data = await self._post("/auth", json=body)
        return data["url"]

    async def create_session(self, code: str) -> dict[str, Any]:
        """
        Exchange authorization code for an AIS session via ``POST /sessions``.

        Returns ``{session_id, accounts, valid_until}``.
        """
        data = await self._post("/sessions", json={"code": code})
        return data

    async def get_session(self, session_id: str) -> dict[str, Any]:
        """Fetch one existing AIS session via ``GET /sessions/{session_id}``."""
        return await self._get(f"/sessions/{session_id}")

    async def delete_session(self, session_id: str) -> dict[str, Any]:
        """Close AIS session and revoke bank consent via ``DELETE /sessions/{id}``.

        Per Enable Banking reference this attempts to revoke the underlying
        ASPSP consent as part of session deletion.
        """
        return await self._request_with_retry("DELETE", f"/sessions/{session_id}")


    async def get_balances(self, account_uid: str) -> list[dict[str, Any]]:
        """GET /accounts/{uid}/balances"""
        data = await self._get(f"/accounts/{account_uid}/balances")
        return data.get("balances", data) if isinstance(data, dict) else data

    async def iter_transaction_pages(
        self,
        account_uid: str,
        date_from: date,
        date_to: date,
        on_truncation: Callable[[str, date | None], None] | None = None,
    ):  # AsyncGenerator[list[dict], None]
        """Yield one page of transactions at a time to avoid accumulating all
        pages in RAM before writing.  Callers should upsert after each page.

        ``date_to`` is accepted for call-site compatibility but not forwarded
        to the API (some providers shrink the window when it is present).

        ``on_truncation(reason, listed_from)`` is invoked when the listing does
        not cover the requested window, so the caller can surface a note and the
        sync is not silently partial: once when the page cap is hit while the
        provider still reports more pages (the oldest transactions in the window
        were dropped; ``listed_from`` is None), and once when the bank refused the
        window and it was shortened (#1711; ``listed_from`` is the first day now
        asked about, and the days before it are a gap in the listing).
        """
        _ = date_to
        continuation_key: str | None = None
        _MAX_PAGES = 50
        clamped = False

        for page in range(_MAX_PAGES):
            params: dict[str, Any] = {"date_from": date_from.isoformat()}
            if continuation_key:
                params["continuation_key"] = continuation_key

            try:
                data = await self._get(
                    f"/accounts/{account_uid}/transactions",
                    **params,
                )
            except EnableBankingError as exc:
                # Many PSD2 banks only expose ~90 days of history without a fresh SCA, and
                # reject a wider window with 422 WRONG_TRANSACTIONS_PERIOD. Rather than fail
                # the whole account, clamp date_from to the last 90 days and retry once — so
                # we sync what IS accessible. Banks that allow more never hit this path.
                if (
                    exc.error_code == "WRONG_TRANSACTIONS_PERIOD"
                    and not clamped
                    and continuation_key is None
                ):
                    clamped = True
                    new_from = date_to - timedelta(days=89)
                    if new_from > date_from:
                        logger.warning(
                            "Enable Banking rejected the transaction window for account %s "
                            "(date_from=%s, >90 days back); retrying clamped to %s.",
                            account_uid, date_from.isoformat(), new_from.isoformat(),
                        )
                        date_from = new_from
                        if on_truncation is not None:
                            on_truncation("the bank's 90-day window", new_from)
                        continue
                raise

            if isinstance(data, dict) and isinstance(data.get("transactions"), list):
                page_txns: list[dict[str, Any]] = data["transactions"]
                continuation_key = (
                    data.get("continuation_key")
                    or data.get("continuationKey")
                )
                yield page_txns
                if not continuation_key:
                    break
                if page == _MAX_PAGES - 1:
                    logger.warning(
                        "Enable Banking transactions truncated after %d pages for "
                        "account %s; oldest transactions in the requested window "
                        "were dropped. Use a narrower date_from window.",
                        _MAX_PAGES,
                        account_uid,
                    )
                    if on_truncation is not None:
                        on_truncation("the provider page cap", None)
            elif isinstance(data, list):
                yield data
                break
            else:
                # AN ANSWER WITHOUT ITS LIST IS NOT AN EMPTY LIST (#1776). Read as one, it said the
                # bank no longer listed the account's pending rows, and the sync hid them without a
                # word. The account fails as on any refusal: nothing of it is written this run.
                raise EnableBankingError(
                    f"Enable Banking answered /accounts/{account_uid}/transactions "
                    "without a transactions list"
                )

    async def get_transactions(
        self,
        account_uid: str,
        date_from: date,
        date_to: date,
        on_truncation: Callable[[str, date | None], None] | None = None,
    ) -> list[dict[str, Any]]:
        """Compatibility wrapper — accumulates all pages.  Prefer
        ``iter_transaction_pages`` for large date ranges to avoid holding
        all transactions in RAM simultaneously. ``on_truncation`` is handed
        on as it is (#1776): the reload reads the bank through here.
        """
        all_txns: list[dict[str, Any]] = []
        async for page in self.iter_transaction_pages(
            account_uid, date_from, date_to, on_truncation=on_truncation
        ):
            all_txns.extend(page)
        return all_txns
