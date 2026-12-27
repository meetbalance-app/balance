"""A demo visitor has the account to themselves (#1572).

Every visitor of the public demo signs in as the one demo user, and every sign-in is a session of
its own that carries the visitor's address and browser. On that one account "the user's sessions"
are strangers': the devices list showed every visitor's browser and address, "sign out everywhere"
signed every visitor out, a session's id was all it took to end another visitor's, and the
published password could be changed -- through the password form by any visitor, and through
`/auth/setup` by anyone at all. The demo user has no authenticator, so setup never counts as
complete there, and that route took a new password with no session.

In the demo subprocess the devices list is the caller's own row, and those acts answer 403. The
demo is detected the way the auth routes detect it, `deps._is_demo_subprocess()`: the
`DEMO_INSTANCE` setting AND the `BALANCE_DEMO_SUBPROCESS` marker `main.py` hands the process it
spawns. These tests set both in the environment, the way that spawn does, so they measure the
predicate itself rather than a stub of it. The operator's own backend carries the flag too, and
it keeps every act (the last test).
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import auth as auth_endpoints
from app.core import security
from app.core.config import get_settings
from app.models.auth import AuthSession, AuthUser
from app.services import auth_service

pytestmark = pytest.mark.asyncio

# The password `scripts/seed_demo_db.py` gives the demo user, and the one the login screen prints.
DEMO_PASSWORD = "balance"
NEW_PASSWORD = "somebody-elses-demo-1"
VISITOR_A = "visitor-a/1.0"
VISITOR_B = "visitor-b/1.0"
REFUSED = "Not available in the demo."


@pytest.fixture(autouse=True)
def _reset_login_state() -> None:
    """The rate limiter and the challenge state are module-level, and `change-password` spends
    from the first: a run straight after `test_auth_flow` could be answered 429 instead."""
    auth_endpoints._login_history.clear()
    auth_endpoints._spent_challenges.clear()
    auth_endpoints._challenge_fail_counts.clear()


@contextmanager
def _process(*, demo_instance: bool, marker: bool) -> Iterator[None]:
    """The environment a backend process starts with. Settings are cached, so the cache is
    dropped once the environment is set and again once it is back."""
    try:
        with pytest.MonkeyPatch.context() as mp:
            mp.setenv("DEMO_INSTANCE", "true" if demo_instance else "false")
            if marker:
                mp.setenv("BALANCE_DEMO_SUBPROCESS", "true")
            else:
                mp.delenv("BALANCE_DEMO_SUBPROCESS", raising=False)
            get_settings.cache_clear()
            yield
    finally:
        get_settings.cache_clear()


@pytest.fixture
def demo_subprocess() -> Iterator[None]:
    """The process `main.py` spawns on :8100: the flag it inherits, and the marker it is given."""
    with _process(demo_instance=True, marker=True):
        yield


async def _the_user(db: AsyncSession) -> AuthUser:
    """The one user, as `scripts/seed_demo_db.py` creates it: that password, no authenticator."""
    user = AuthUser(username="demo", password_hash=security.hash_password(DEMO_PASSWORD))
    db.add(user)
    await db.commit()
    return user


async def _visit(client: AsyncClient, user_agent: str) -> tuple[str, str]:
    """A visitor presses the demo's sign-in: a session of their own. Returns its cookie and its
    CSRF token, and leaves the client holding that cookie and no other."""
    client.cookies.clear()
    resp = await client.post(
        "/api/v1/auth/demo-login",
        json={"username": "demo", "password": DEMO_PASSWORD},
        headers={"User-Agent": user_agent},
    )
    assert resp.status_code == 200, resp.text
    cookie = client.cookies.get("balance_session")
    assert cookie
    return cookie, resp.json()["csrf_token"]


def _be(client: AsyncClient, cookie: str) -> None:
    """Be one visitor: the jar holds that session's cookie and no other."""
    client.cookies.clear()
    client.cookies.set("balance_session", cookie)


async def test_a_visitor_sees_only_their_own_session(
    client: AsyncClient, db_session: AsyncSession, demo_subprocess: None
) -> None:
    await _the_user(db_session)
    await _visit(client, VISITOR_A)
    cookie_b, _ = await _visit(client, VISITOR_B)
    _be(client, cookie_b)

    resp = await client.get("/api/v1/auth/sessions")
    assert resp.status_code == 200, resp.text
    assert [(row["user_agent"], row["current"]) for row in resp.json()] == [(VISITOR_B, True)], (
        "another visitor's browser and address are not this visitor's to read"
    )


async def test_signing_out_everywhere_is_refused_and_the_other_visitor_stays_in(
    client: AsyncClient, db_session: AsyncSession, demo_subprocess: None
) -> None:
    await _the_user(db_session)
    cookie_a, _ = await _visit(client, VISITOR_A)
    cookie_b, csrf_b = await _visit(client, VISITOR_B)
    _be(client, cookie_b)

    resp = await client.post("/api/v1/auth/logout-all", headers={"X-CSRF-Token": csrf_b})
    assert resp.status_code == 403, resp.text
    assert resp.json()["detail"] == REFUSED
    for cookie in (cookie_a, cookie_b):
        _be(client, cookie)
        assert (await client.get("/api/v1/auth/me")).status_code == 200


async def test_signing_out_the_other_devices_is_refused_and_the_other_visitor_stays_in(
    client: AsyncClient, db_session: AsyncSession, demo_subprocess: None
) -> None:
    """The offer after a new second factor (#2123): there, the other devices are other visitors."""
    await _the_user(db_session)
    cookie_a, _ = await _visit(client, VISITOR_A)
    cookie_b, csrf_b = await _visit(client, VISITOR_B)
    _be(client, cookie_b)

    resp = await client.post("/api/v1/auth/logout-others", headers={"X-CSRF-Token": csrf_b})
    assert resp.status_code == 403, resp.text
    assert resp.json()["detail"] == REFUSED
    for cookie in (cookie_a, cookie_b):
        _be(client, cookie)
        assert (await client.get("/api/v1/auth/me")).status_code == 200


async def test_no_session_is_ended_by_its_id(
    client: AsyncClient, db_session: AsyncSession, demo_subprocess: None
) -> None:
    """Not another visitor's -- every row is the one user's, so its id was all it took -- and not
    the caller's own either: signing yourself out is `POST /auth/logout`, and that stays."""
    await _the_user(db_session)
    cookie_a, _ = await _visit(client, VISITOR_A)
    cookie_b, csrf_b = await _visit(client, VISITOR_B)
    ids = dict(
        (await db_session.execute(select(AuthSession.user_agent, AuthSession.id))).tuples().all()
    )
    _be(client, cookie_b)

    for session_id in (ids[VISITOR_A], ids[VISITOR_B]):
        resp = await client.delete(
            f"/api/v1/auth/sessions/{session_id}", headers={"X-CSRF-Token": csrf_b}
        )
        assert resp.status_code == 403, resp.text
        assert resp.json()["detail"] == REFUSED
    for cookie in (cookie_a, cookie_b):
        _be(client, cookie)
        assert (await client.get("/api/v1/auth/me")).status_code == 200

    _be(client, cookie_b)
    resp = await client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf_b})
    assert resp.status_code == 204, resp.text
    assert (await client.get("/api/v1/auth/me")).status_code == 401


async def test_the_published_password_cannot_be_changed(
    client: AsyncClient, db_session: AsyncSession, demo_subprocess: None
) -> None:
    await _the_user(db_session)
    _, csrf = await _visit(client, VISITOR_B)

    resp = await client.post(
        "/api/v1/auth/change-password",
        json={"current_password": DEMO_PASSWORD, "new_password": NEW_PASSWORD},
        headers={"X-CSRF-Token": csrf},
    )
    assert resp.status_code == 403, resp.text
    assert resp.json()["detail"] == REFUSED
    # The next visitor still signs in with the password the login screen prints.
    await _visit(client, VISITOR_A)


async def test_setup_cannot_replace_it_either_with_no_session_at_all(
    client: AsyncClient, db_session: AsyncSession, demo_subprocess: None
) -> None:
    """Setup is never complete in the demo, and this route wrote any password that did not match
    the stored one -- for anyone, signed in or not."""
    await _the_user(db_session)
    client.cookies.clear()

    resp = await client.post(
        "/api/v1/auth/setup", json={"username": "demo", "password": NEW_PASSWORD}
    )
    assert resp.status_code == 403, resp.text
    assert resp.json()["detail"] == REFUSED
    await _visit(client, VISITOR_A)


async def test_setup_confirm_is_refused_as_well(
    client: AsyncClient, db_session: AsyncSession, demo_subprocess: None
) -> None:
    """The second half of the same door: it switches an authenticator on for whoever began it."""
    await _the_user(db_session)
    client.cookies.clear()

    resp = await client.post(
        "/api/v1/auth/setup/confirm",
        json={"username": "demo", "password": NEW_PASSWORD, "code": "123456"},
    )
    assert resp.status_code == 403, resp.text
    assert resp.json()["detail"] == REFUSED


@pytest.mark.parametrize(
    ("demo_instance", "marker"),
    [(True, False), (False, True)],
    ids=["the operator's backend, which spawns the demo", "the marker without the flag"],
)
async def test_outside_the_demo_subprocess_the_account_keeps_every_act(
    client: AsyncClient, db_session: AsyncSession, demo_instance: bool, marker: bool
) -> None:
    """The rule keys on the subprocess, never on one half of it: the operator's own backend
    carries `DEMO_INSTANCE` because it is what spawns the demo, and every device on it is the
    owner's."""
    with _process(demo_instance=demo_instance, marker=marker):
        user = await _the_user(db_session)
        cookie, first = await auth_service.create_session(db_session, user, "192.0.2.1", VISITOR_A)
        _, second = await auth_service.create_session(db_session, user, "192.0.2.2", VISITOR_B)
        csrf, second_id = first.csrf_token, second.id
        await db_session.commit()
        _be(client, cookie)

        resp = await client.get("/api/v1/auth/sessions")
        assert resp.status_code == 200, resp.text
        assert sorted(row["user_agent"] for row in resp.json()) == [VISITOR_A, VISITOR_B]
        resp = await client.delete(
            f"/api/v1/auth/sessions/{second_id}", headers={"X-CSRF-Token": csrf}
        )
        assert resp.status_code == 204, resp.text
