"""A bank's Retry-After is honoured up to a bound, and an unreadable one takes the backoff (#1700).

`EnableBankingClient._compute_backoff` took the header as it came: `86400` waited a day, three times,
with the sync slot held; `inf` never returned; `nan` and a negative number retried at once. The wait
per retry is now capped at `_MAX_RETRY_AFTER_SECONDS`, and a value that is not a finite, non-negative
number of seconds (an HTTP date included) takes the exponential backoff as if the header were absent.
"""
from __future__ import annotations

import asyncio
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.services import enable_banking, sync_service
from app.services.enable_banking import (
    _BASE_BACKOFF_SECONDS,
    _MAX_RETRIES,
    _MAX_RETRY_AFTER_SECONDS,
    EnableBankingClient,
    EnableBankingError,
)
from tests.sync_harness import CHECKING, wire_balance

A_DAY = "86400"


@pytest.fixture
def slept(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """Every wait anything asks for during the test, returned at once instead of waited."""
    waits: list[float] = []
    real_sleep = asyncio.sleep

    async def record(delay: float, *args: Any, **kwargs: Any) -> Any:
        waits.append(delay)
        return await real_sleep(0)

    monkeypatch.setattr(enable_banking.asyncio, "sleep", record)
    return waits


def _bare_client(answer: Any) -> EnableBankingClient:
    """The real client, with its HTTP transport answering per request path."""
    client = object.__new__(EnableBankingClient)
    client._base_url = "https://api.enablebanking.com"
    client._app_id = "app-123"
    client._private_key = b""

    class _Transport:
        async def request(self, method: str, path: str, **_: Any) -> httpx.Response:
            status, body, headers = answer(path)
            return httpx.Response(
                status, json=body, headers=headers,
                request=httpx.Request(method, f"https://api.enablebanking.com{path}"),
            )

    client._client = _Transport()  # type: ignore[assignment]  # a stand-in for httpx.AsyncClient
    client._headers = lambda: {}  # type: ignore[method-assign]  # no JWT without a key
    return client


@pytest.mark.parametrize("header", [A_DAY, "31", "1e9"])
def test_a_longer_wait_than_the_bound_waits_the_bound(header: str) -> None:
    assert EnableBankingClient._compute_backoff(0, header) == _MAX_RETRY_AFTER_SECONDS


@pytest.mark.parametrize("header", ["0", "12", "29.5"])
def test_a_wait_within_the_bound_is_honoured(header: str) -> None:
    assert EnableBankingClient._compute_backoff(0, header) == float(header)


@pytest.mark.parametrize(
    "header", ["inf", "-inf", "nan", "-5", "Wed, 21 Oct 2026 07:28:00 GMT", "soon"]
)
def test_an_unreadable_wait_takes_the_backoff(header: str) -> None:
    # Attempt 0 of the backoff is its base with ±20% jitter.
    delay = EnableBankingClient._compute_backoff(0, header)
    assert _BASE_BACKOFF_SECONDS * 0.8 <= delay <= _BASE_BACKOFF_SECONDS * 1.2


@pytest.mark.asyncio
async def test_a_bank_that_keeps_asking_for_a_day_is_given_up_on_within_the_bound(
    slept: list[float],
) -> None:
    client = _bare_client(lambda path: (429, {"error": "ASPSP_RATE_LIMIT_EXCEEDED"}, {"Retry-After": A_DAY}))

    with pytest.raises(EnableBankingError) as exc:
        await client._request_with_retry("GET", "/accounts/acc-checking/transactions")

    assert exc.value.status_code == 429
    assert slept == [_MAX_RETRY_AFTER_SECONDS] * _MAX_RETRIES


@pytest.mark.asyncio
async def test_a_sync_against_a_bank_that_asks_for_a_day_ends_and_names_the_account(
    db_session: AsyncSession, client: AsyncClient, slept: list[float]
) -> None:
    """The issue's case, through the whole sync: the bank refuses the transactions with a day's
    Retry-After. The sync waits no longer than the bound per retry, lets go of its slot, and the
    status names the account with the bank's answer."""
    def answer(path: str) -> tuple[int, Any, dict[str, str]]:
        if path.endswith("/transactions"):
            return 429, {"error": "ASPSP_RATE_LIMIT_EXCEEDED"}, {"Retry-After": A_DAY}
        if path.endswith("/balances"):
            return 200, {"balances": wire_balance("100.00")}, {}
        return 200, {}, {}

    bank = MagicMock()
    bank.__aenter__ = AsyncMock(return_value=_bare_client(answer))
    bank.__aexit__ = AsyncMock(return_value=False)
    session = {"session_id": "session-1700", "access": {"valid_until": "2099-11-15T00:00:00Z"},
               "accounts": [CHECKING]}

    sync_service._is_syncing = False
    with (
        patch("app.services.sync_service.load_sessions_db", AsyncMock(return_value=[session])),
        patch("app.services.sync_service.upsert_session_db", AsyncMock(return_value=None)),
        patch("app.services.sync_service.EnableBankingClient", return_value=bank),
    ):
        await sync_service.sync_all_accounts(db_session)

    assert slept, "the bank's 429 was never retried, so the bound was not reached"
    assert max(slept) <= _MAX_RETRY_AFTER_SECONDS
    status = (await client.get("/api/v1/sync/status")).json()
    assert status["is_syncing"] is False
    assert len(status["account_errors"]) == 1, status["account_errors"]
    (account_id, reason), = status["account_errors"].items()
    assert reason.startswith("provider_error:") and "429" in reason, reason
    iban = CHECKING["account_id"]["iban"]
    assert account_id == await db_session.scalar(select(Account.id).where(Account.iban == iban))
