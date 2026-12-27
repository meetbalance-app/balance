"""A language-model provider's Retry-After is honoured up to a bound (#1735).

`llm_providers._send_with_retry` serves the copilot, the model list and the weekly digest. It waits
between retries of a 429/5xx for what the provider's Retry-After asks. The wait per retry is capped
at the bound the bank client uses (`enable_banking._MAX_RETRY_AFTER_SECONDS`), and a value that is
not a finite, non-negative number of seconds (an HTTP date included) takes the exponential backoff
as if the header were absent.
"""
from __future__ import annotations

import asyncio
from typing import Any

import httpx
import pytest

from app.services import enable_banking, llm_providers
from app.services.llm_providers import _MAX_RETRIES, _send_with_retry

# The bank client's bound, which the provider retry shares.
BOUND = enable_banking._MAX_RETRY_AFTER_SECONDS


@pytest.fixture
def slept(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """Every wait the retry asks for, returned at once instead of waited."""
    waits: list[float] = []
    real_sleep = asyncio.sleep

    async def record(delay: float, *args: Any, **kwargs: Any) -> Any:
        waits.append(delay)
        return await real_sleep(0)

    monkeypatch.setattr(llm_providers.asyncio, "sleep", record)
    return waits


async def _retry_against(retry_after: str) -> httpx.Response:
    """Run the retry against a provider that answers every request 429 with this header."""
    calls = 0

    def answer(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(429, headers={"Retry-After": retry_after}, json={"error": "rate"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as client:
        response = await _send_with_retry(client, "GET", "http://provider.test/v1/models")
    assert calls == _MAX_RETRIES + 1
    return response


def test_the_bound_is_the_bank_clients_bound() -> None:
    assert llm_providers._MAX_RETRY_AFTER_SECONDS == BOUND


@pytest.mark.parametrize("header", ["inf", "86400", "1e308", "nan", "-5", "-inf"])
async def test_a_wait_is_never_longer_than_the_bound_and_never_negative(
    header: str, slept: list[float]
) -> None:
    response = await _retry_against(header)

    assert response.status_code == 429
    assert len(slept) == _MAX_RETRIES
    for wait in slept:
        assert 0 <= wait <= BOUND, (header, slept)


@pytest.mark.parametrize("header", ["86400", "1e308", "31"])
async def test_a_longer_wait_than_the_bound_waits_the_bound(header: str, slept: list[float]) -> None:
    await _retry_against(header)
    assert slept == [BOUND] * _MAX_RETRIES


@pytest.mark.parametrize("header", ["0", "2", "29.5"])
async def test_a_wait_within_the_bound_is_honoured(header: str, slept: list[float]) -> None:
    await _retry_against(header)
    assert slept == [float(header)] * _MAX_RETRIES


@pytest.mark.parametrize(
    "header", ["inf", "-inf", "nan", "-5", "Wed, 21 Oct 2026 07:28:00 GMT", "soon", ""]
)
async def test_an_unreadable_wait_takes_the_backoff(header: str, slept: list[float]) -> None:
    await _retry_against(header)
    assert slept == [min(8.0, 1.5 * (2**attempt)) for attempt in range(_MAX_RETRIES)]
