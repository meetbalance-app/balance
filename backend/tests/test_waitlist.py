from __future__ import annotations

from collections.abc import Iterator

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import waitlist as waitlist_endpoints
from app.core.config import get_settings
from app.models.waitlist_signup import WaitlistSignup
from tests.waitlist_harness import (  # noqa: F401 — fixtures, asked for by name
    RecordingSMTP,
    landing_on_fixture,
    mail_server_fixture,
)


@pytest.fixture(autouse=True)
def _reset_rate_limits() -> None:
    """Clear the in-memory rate-limit windows between tests."""
    waitlist_endpoints._signup_history.clear()
    waitlist_endpoints._unsub_history.clear()
    waitlist_endpoints._unsub_misses.clear()
    waitlist_endpoints._confirm_history.clear()
    waitlist_endpoints._signup_hour.clear()


@pytest.fixture(autouse=True)
def _landing_on(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """The waitlist is the landing's (#2019): these tests run on the install that serves it. From
    the environment, because the test database's fixture rebuilds the settings."""
    monkeypatch.setenv("LANDING_PAGE", "true")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_without_the_landing_there_is_no_waitlist(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#2019: every install took anonymous rows into its own database, landing or not, while the
    founding routes stay shut until their flow is configured. Off, both routes answer as a path
    that does not exist, and nothing is stored."""
    monkeypatch.setenv("LANDING_PAGE", "false")
    get_settings.cache_clear()
    signup = await client.post("/api/v1/waitlist/signups", json={"email": "stranger@example.com"})
    answers = {signup.status_code}
    for path in ("/api/v1/waitlist/unsubscribe", "/api/v1/waitlist/confirm"):
        for method in ("GET", "POST"):
            answers.add((await client.request(method, path, params={"token": "1.deadbeef"})).status_code)

    assert answers == {404}
    count = (
        await db_session.execute(select(func.count()).select_from(WaitlistSignup))
    ).scalar_one()
    assert count == 0


@pytest.mark.asyncio
async def test_waitlist_signup_creates_a_pending_record(
    client: AsyncClient, db_session: AsyncSession, mail_server: type[RecordingSMTP]
) -> None:
    response = await client.post("/api/v1/waitlist/signups", json={"email": "New-User@Example.com "})

    # Membership-blind ack: fixed 202 + {"status": "ok"}, nothing about the row echoed.
    assert response.status_code == 202
    assert response.json() == {"status": "ok"}

    row = (
        await db_session.execute(
            select(WaitlistSignup).where(WaitlistSignup.email == "new-user@example.com")
        )
    ).scalar_one_or_none()
    assert row is not None
    assert (row.locale, row.confirmed_at, row.source) == ("en", None, None)


@pytest.mark.asyncio
async def test_waitlist_signup_response_is_membership_blind(
    client: AsyncClient, db_session: AsyncSession, mail_server: type[RecordingSMTP]
) -> None:
    """A new and an already-present email must yield identical responses (no oracle) and
    never create a duplicate row."""
    first = await client.post("/api/v1/waitlist/signups", json={"email": "dup@example.com"})
    second = await client.post("/api/v1/waitlist/signups", json={"email": "dup@example.com"})
    assert first.status_code == second.status_code == 202
    assert first.json() == second.json() == {"status": "ok"}

    count = (
        await db_session.execute(
            select(func.count())
            .select_from(WaitlistSignup)
            .where(WaitlistSignup.email == "dup@example.com")
        )
    ).scalar_one()
    assert count == 1


@pytest.mark.asyncio
async def test_waitlist_signup_is_rate_limited_per_ip(
    client: AsyncClient, mail_server: type[RecordingSMTP]
) -> None:
    limit = waitlist_endpoints._SIGNUP_RATE_LIMIT
    for i in range(limit):
        ok = await client.post("/api/v1/waitlist/signups", json={"email": f"rl-{i}@example.com"})
        assert ok.status_code == 202

    blocked = await client.post("/api/v1/waitlist/signups", json={"email": "rl-overflow@example.com"})
    assert blocked.status_code == 429


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "token",
    ["1.é", "².deadbeef", "1" * 4301 + ".deadbeef"],
    ids=["signature-not-ascii", "superscript-id", "id-past-the-int-limit"],
)
async def test_an_unsubscribe_token_that_broke_the_parse_is_the_same_page(
    client: AsyncClient, token: str
) -> None:
    """#1379: `compare_digest` raised on a signature that is not ASCII, and `int()` on a superscript
    digit `isdigit()` had let through and on an id past its 4300-digit limit — a 500 on a public
    route, where every other bad token gets the one page. The page and the request it sends alike."""
    for method in ("GET", "POST"):
        resp = await client.request(method, "/api/v1/waitlist/unsubscribe", params={"token": token})
        assert resp.status_code == 200
        assert "unsubscribe" in resp.text.lower()


@pytest.mark.asyncio
async def test_unsubscribe_is_rate_limited(client: AsyncClient) -> None:
    limit = waitlist_endpoints._UNSUB_RATE_LIMIT
    for _ in range(limit):
        ok = await client.post("/api/v1/waitlist/unsubscribe", params={"token": "1.deadbeef"})
        assert ok.status_code == 200
    blocked = await client.post("/api/v1/waitlist/unsubscribe", params={"token": "1.deadbeef"})
    assert blocked.status_code == 429


def test_landing_origin_in_default_cors_allowlist() -> None:
    """The dev landing historically POSTed the waitlist cross-origin; it now uses relative
    paths (a vite dev proxy → :8000), so the :3100 entry is kept only as a harmless dev
    convenience. Production no longer needs the marketing origin in CORS_ORIGINS."""
    from app.core.config import Settings

    default = Settings.model_fields["CORS_ORIGINS"].default
    assert "http://localhost:3100" in default
