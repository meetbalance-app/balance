"""A bank return without a code reaches the dialog instead of a bare 422 (#1102).

The callback declared `code` as required, so `?error=access_denied&state=…` — the reader cancelled
on the bank's page, or the bank refused — fell on FastAPI's 422 before the handler ran: the state
was not consumed, nothing was logged, and the dialog that started the link spun for five minutes.
An expired state fell on a 400 JSON body in the bank's tab, equally unheard. Both now land the
browser on the callback page with `?failed=<code>`, which the page relays to the dialog over the
connect channel; with `redirect=false` the same code comes back as a 400.
"""

from __future__ import annotations

import pytest
from httpx import AsyncClient

from app.api.v1.endpoints import sync as sync_endpoints


@pytest.mark.asyncio
async def test_a_return_with_an_error_lands_on_the_failed_callback_page(client: AsyncClient) -> None:
    state = sync_endpoints._issue_oauth_state(batch=False)

    response = await client.get(
        "/api/v1/sync/callback", params={"error": "access_denied", "state": state}, follow_redirects=False
    )

    assert response.status_code == 303
    assert response.headers["location"] == "/connected?failed=sync.bank_declined"


@pytest.mark.asyncio
async def test_the_state_is_consumed_by_a_failed_return(client: AsyncClient) -> None:
    """The link is closed: the same state a second time is an expired one, not a second chance."""
    state = sync_endpoints._issue_oauth_state(batch=False)
    await client.get("/api/v1/sync/callback", params={"error": "access_denied", "state": state}, follow_redirects=False)

    again = await client.get("/api/v1/sync/callback", params={"error": "access_denied", "state": state}, follow_redirects=False)

    assert again.status_code == 303
    assert again.headers["location"] == "/connected?failed=sync.invalid_oauth_state"


@pytest.mark.asyncio
async def test_without_redirect_the_same_code_comes_back_as_a_400(client: AsyncClient) -> None:
    state = sync_endpoints._issue_oauth_state(batch=False)

    response = await client.get(
        "/api/v1/sync/callback", params={"error": "access_denied", "state": state, "redirect": "false"}
    )

    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "sync.bank_declined"


@pytest.mark.asyncio
async def test_no_code_and_no_error_is_a_failed_return_too(client: AsyncClient) -> None:
    """A bank that sends neither: still not a 422, still a closed link the dialog hears about."""
    state = sync_endpoints._issue_oauth_state(batch=False)

    response = await client.get("/api/v1/sync/callback", params={"state": state}, follow_redirects=False)

    assert response.status_code == 303
    assert response.headers["location"] == "/connected?failed=sync.bank_declined"


@pytest.mark.asyncio
async def test_an_expired_state_reaches_the_dialog(client: AsyncClient) -> None:
    response = await client.get(
        "/api/v1/sync/callback", params={"code": "dummy", "state": "never-issued"}, follow_redirects=False
    )

    assert response.status_code == 303
    assert response.headers["location"] == "/connected?failed=sync.invalid_oauth_state"
