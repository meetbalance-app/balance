"""Three findings of a security review of the waitlist (#2080), each measured where it would show.

1. Scope: a named API key reaches none of the owner's waitlist routes on an installation with an
   `API_TOKEN` (production requires one), whatever its scopes; the session and the machine token do.
2. Consent: a link of a row that is gone confirms no new row given its id, and neither a HEAD nor a
   GET on the confirmation link confirms anything.
3. Address: an address `smtplib` would send to another mailbox than the one written — a display
   name, a comment, angle brackets, a group's colon — is refused at the door and never mailed, so
   one mailbox cannot be given a new one-mail-a-day budget per spelling.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterator

import pytest
from fastapi.routing import iter_route_contexts
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import later_routers
from app.api.v1.endpoints import waitlist as waitlist_ep
from app.core.config import get_settings
from app.main import app
from app.models.waitlist_signup import WaitlistSignup
from app.schemas.api_key import ApiKeyCreate
from app.services import waitlist
from app.services.api_key_service import create_api_key
from tests.test_auth_flow import _complete_setup
from tests.waitlist_harness import (  # noqa: F401 — fixtures, asked for by name
    RecordingSMTP,
    WireSMTP,
    landing_on_fixture,
    link_in,
    mail_server_fixture,
    wire_server_fixture,
)

pytestmark = pytest.mark.asyncio
ADMIN = "/api/v1/system/waitlist"
SIGNUPS = "/api/v1/waitlist/signups"
MACHINE_TOKEN = "machine-token-for-the-waitlist-scope-test-0123"
#: Each passes the old check, and `smtplib.quoteaddr` sends it to victim@example.org.
SAME_MAILBOX = (
    "x<victim@example.org>",
    "victim(1)@example.org",
    "victim@example.org(2)",
    "<victim@example.org>",
    "x:victim@example.org",
)


@pytest.fixture(autouse=True)
def _fresh_limits() -> Iterator[None]:
    for history in (waitlist_ep._signup_history, waitlist_ep._unsub_history, waitlist_ep._unsub_misses, waitlist_ep._confirm_history):
        history.clear()
    waitlist_ep._signup_hour.clear()
    yield


async def _emails(db: AsyncSession) -> set[str]:
    db.expire_all()
    return set((await db.execute(select(WaitlistSignup.email))).scalars())


# ── 1. A named key's scope ───────────────────────────────────────────────────


def _admin_routes() -> list[tuple[str, str]]:
    later_routers.include_the_rest()  # the screen's router waits until a request needs it
    found = sorted(
        (method, context.path.replace("{signup_id}", "1"))
        for context in iter_route_contexts(app.routes)
        if getattr(context, "path", "").startswith(ADMIN)
        for method in getattr(context, "methods", set())
    )
    assert len(found) >= 6, found
    return found


@pytest.mark.parametrize("scopes", [["read"], ["write"], ["sync"], ["admin"], ["read", "write", "sync", "admin"]])
async def test_no_named_key_reaches_the_waitlist_screen_where_an_api_token_is_set(
    client: AsyncClient,
    db_session: AsyncSession,
    landing_on: None,
    monkeypatch: pytest.MonkeyPatch,
    scopes: list[str],
) -> None:
    await _complete_setup(client)
    monkeypatch.setattr(get_settings(), "API_TOKEN", MACHINE_TOKEN)
    assert (await client.get(ADMIN)).status_code == 200, "the owner's session must reach the list"
    client.cookies.clear()
    db_session.add(WaitlistSignup(email="listed@example.com", locale="en", confirmed_at=None))
    await db_session.commit()
    _row, plaintext = await create_api_key(db_session, ApiKeyCreate(name="script", scopes=scopes))

    for method, path in _admin_routes():
        response = await client.request(method, path, headers={"X-API-Key": plaintext})
        assert response.status_code in (401, 403), (scopes, method, path, response.status_code)
        assert "listed@example.com" not in response.text

    machine = await client.get(ADMIN, headers={"Authorization": f"Bearer {MACHINE_TOKEN}"})
    assert machine.status_code == 200, "the machine token is the owner's own, as on every /system route"


# ── 2. Consent: only the row's own link, only its POST ───────────────────────


async def test_a_link_of_a_row_that_is_gone_confirms_no_new_row_with_its_id(
    client: AsyncClient, db_session: AsyncSession, mail_server: type[RecordingSMTP]
) -> None:
    """SQLite gives a deleted row's id out again; the address inside the link's MAC keeps an old
    link from confirming whoever holds that id now."""
    assert (await client.post(SIGNUPS, json={"email": "first@example.com"})).status_code == 202
    first = (await db_session.execute(select(WaitlistSignup))).scalar_one()
    old_id = first.id
    path, _token = link_in(mail_server.to("first@example.com")[0], "confirm")
    assert await waitlist.erase(db_session, old_id)
    await db_session.commit()
    db_session.add(WaitlistSignup(id=old_id, email="second@example.com", locale="en"))
    await db_session.commit()

    response = await client.post(path)
    assert response.status_code == 200
    db_session.expire_all()
    second = await db_session.get(WaitlistSignup, old_id)
    assert second is not None and second.email == "second@example.com"
    assert second.confirmed_at is None, "an old link confirmed another address"


@pytest.mark.parametrize("method", ["GET", "HEAD"])
async def test_neither_a_get_nor_a_head_on_the_link_confirms(
    client: AsyncClient, db_session: AsyncSession, mail_server: type[RecordingSMTP], method: str
) -> None:
    assert (await client.post(SIGNUPS, json={"email": "prefetched@example.com"})).status_code == 202
    path, _token = link_in(mail_server.to("prefetched@example.com")[0], "confirm")
    for _ in range(3):
        assert (await client.request(method, path)).status_code in (200, 405), "HEAD is no route here: 405"
    db_session.expire_all()
    row = (await db_session.execute(select(WaitlistSignup))).scalar_one()
    assert row.confirmed_at is None, f"a {method} confirmed"


# ── 3. The address written is the address mailed ────────────────────────────


async def test_one_mailbox_spelled_another_way_is_refused_and_mailed_once(
    client: AsyncClient, db_session: AsyncSession, wire_server: type[WireSMTP]
) -> None:
    statuses = []
    for spelled in ("victim@example.org", *SAME_MAILBOX):
        waitlist_ep._signup_history.clear()
        statuses.append((await client.post(SIGNUPS, json={"email": spelled})).status_code)

    assert Counter(wire_server.delivered) == {"victim@example.org": 1}, "one mailbox, a mail per spelling"
    assert statuses == [202] + [422] * len(SAME_MAILBOX)
    assert await _emails(db_session) == {"victim@example.org"}


async def test_a_row_from_before_spelled_another_way_is_never_mailed(
    db_session: AsyncSession, wire_server: type[WireSMTP]
) -> None:
    """The old check let these shapes in, and answer 2a mails every row from before once."""
    db_session.add_all(
        [WaitlistSignup(email=e, locale="en") for e in ("victim@example.org", *SAME_MAILBOX)]
    )
    await db_session.commit()

    for _ in range(2):
        await waitlist.mail_the_unconfirmed(db_session)
    assert Counter(wire_server.delivered) == {"victim@example.org": 1}
    assert await _emails(db_session) == {"victim@example.org"}, "a spelling no mail may go to stayed"


# ── 4. Every value the page prints is escaped ────────────────────────────────


def test_the_page_escapes_its_locale_too(monkeypatch: pytest.MonkeyPatch) -> None:
    """#2140: the locale reaches the page only through `page_locale`, which returns en, nl or de, but
    the page escapes it like every other value it prints, so a later change there cannot open it."""
    monkeypatch.setattr(waitlist, "page_locale", lambda _locale: 'en"><b>x')
    page = bytes(waitlist_ep._page("x", "expired_title", "expired_body").body).decode()
    assert '<html lang="en&quot;&gt;&lt;b&gt;x">' in page
    assert "<b>" not in page
