"""A choice belongs to the reader, not to the browser.

The measurement that produced this endpoint (30 August 2026): thirty server-side rows said "I
dismissed that" and zero bytes said "this is my board", so every dismissal already travelled
between devices and no choice did. These tests pin the three properties the frontend leans on —
the allowlist, the absent-vs-empty distinction, and that a write answers with the WHOLE set — plus
the cap, which is the only thing standing between a bug and an unbounded table.
"""

from __future__ import annotations

import pytest
from httpx import AsyncClient

from app.models.reader_preference import READER_PREFERENCE_KEYS, READER_PREFERENCE_MAX_BYTES

BASE = "/api/v1/preferences"


@pytest.fixture(autouse=True)
async def _clean(client: AsyncClient):
    """Start every test from "this reader has chosen nothing".

    The shared `client` fixture keeps one database for the module, so without this the third test
    asserted on the first two tests' rows — and "a write answers with the WHOLE set" is exactly the
    property that cannot be checked against a table somebody else filled. Cleared through the
    public DELETE rather than the ORM, so the fixture uses the same surface the frontend does.
    """
    for key in READER_PREFERENCE_KEYS:
        await client.delete(f"{BASE}/{key}")
    yield


@pytest.mark.asyncio
async def test_unwritten_preferences_are_absent_not_empty(client: AsyncClient) -> None:
    """Absent and empty mean different things to the browser, so they must not be conflated.

    Absent is "this reader has never chosen — keep what you have and offer it up", which is the
    migration path for an existing install. Empty would be "chosen, and it is nothing", which
    would hand a first-time reader a blank board.
    """
    resp = await client.get(BASE)
    assert resp.status_code == 200
    assert resp.json()["items"] == {}


@pytest.mark.asyncio
async def test_a_written_preference_comes_back(client: AsyncClient) -> None:
    written = await client.put(f"{BASE}/dashboard.rest", json={"value": "1"})
    assert written.status_code == 200
    assert (await client.get(BASE)).json()["items"]["dashboard.rest"] == "1"


@pytest.mark.asyncio
async def test_a_write_answers_with_the_whole_set(client: AsyncClient) -> None:
    """So a browser that has been away cannot keep believing its stale copy of the other seven."""
    await client.put(f"{BASE}/theme", json={"value": "dark"})
    resp = await client.put(f"{BASE}/locale", json={"value": "nl"})
    assert resp.json()["items"] == {"theme": "dark", "locale": "nl"}


@pytest.mark.asyncio
async def test_writing_twice_replaces_rather_than_duplicates(client: AsyncClient) -> None:
    await client.put(f"{BASE}/theme", json={"value": "dark"})
    resp = await client.put(f"{BASE}/theme", json={"value": "light"})
    assert resp.json()["items"] == {"theme": "light"}


@pytest.mark.asyncio
async def test_an_unknown_key_is_refused(client: AsyncClient) -> None:
    """The allowlist is what stops a bug filling the table, and it is where the line is written."""
    resp = await client.put(f"{BASE}/something.invented", json={"value": "x"})
    assert resp.status_code == 404
    assert (await client.get(BASE)).json()["items"] == {}


@pytest.mark.asyncio
async def test_the_device_bound_keys_are_not_on_the_list() -> None:
    """The two deliberate exclusions, named so a later hand cannot add them without noticing.

    A WebAuthn credential registered here is not a credential there; and
    `offline.last-live-read-at` says when THIS browser last reached the API, so sharing it would
    tell a phone that has been dark for a day that its data is two minutes old.
    """
    for key in ("app-lock", "app-lock.enabled", "offline.last-live-read-at"):
        assert key not in READER_PREFERENCE_KEYS


@pytest.mark.asyncio
async def test_the_work_the_reader_made_travels(client: AsyncClient) -> None:
    """Saved transaction filters are not a preference — they are work, and heavier to lose."""
    assert "txn.presets" in READER_PREFERENCE_KEYS
    resp = await client.put(f"{BASE}/txn.presets", json={"value": '[{"name":"Groceries"}]'})
    assert resp.status_code == 200


@pytest.mark.asyncio
async def test_an_oversized_value_is_refused(client: AsyncClient) -> None:
    too_big = "x" * (READER_PREFERENCE_MAX_BYTES + 1)
    resp = await client.put(f"{BASE}/txn.presets", json={"value": too_big})
    assert resp.status_code == 413
    assert (await client.get(BASE)).json()["items"] == {}


@pytest.mark.asyncio
async def test_a_value_at_the_cap_is_accepted(client: AsyncClient) -> None:
    """The other side of the cap: a limit that refuses everything is not a limit."""
    at_cap = "x" * READER_PREFERENCE_MAX_BYTES
    resp = await client.put(f"{BASE}/txn.presets", json={"value": at_cap})
    assert resp.status_code == 200


@pytest.mark.asyncio
async def test_clearing_returns_the_reader_to_the_default(client: AsyncClient) -> None:
    """Not to an older choice — forgetting has to be reachable or a bad board is permanent."""
    await client.put(f"{BASE}/dashboard.config", json={"value": '{"hidden":["goals"]}'})
    resp = await client.delete(f"{BASE}/dashboard.config")
    assert resp.status_code == 200
    assert resp.json()["items"] == {}


@pytest.mark.asyncio
async def test_clearing_a_key_that_was_never_set_is_not_an_error(client: AsyncClient) -> None:
    assert (await client.delete(f"{BASE}/theme")).status_code == 200


@pytest.mark.asyncio
async def test_the_welcome_cards_answer_travels(client: AsyncClient) -> None:
    """The route the reader picked, or the close, reaches their other devices (#1276).

    A reader who chose "import" on one device, or closed the card, must not be asked the first
    question again on the next: the same reason the passkey invitation's answer travels.
    """
    for value in ("import", "closed"):
        resp = await client.put(f"{BASE}/welcome-card", json={"value": value})
        assert resp.status_code == 200
        assert resp.json()["items"]["welcome-card"] == value
