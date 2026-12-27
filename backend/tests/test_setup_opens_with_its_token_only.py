"""With a setup token configured, only its holder sets a new installation up (#2467).

A hosted tenant answers at a hostname anyone can guess from its first start, and the first visitor
to finish the setup wizard owned it: its customer was locked out. The hosting side now mints a
`SETUP_TOKEN` per tenant and hands it over once, in the welcome link. Until setup is finished the
two setup routes refuse a request without it, or with another, with 403 before the body is read;
once an account exists the account's own password guards setup besides, as after a 2FA reset
(#1614, #2628), and once setup is finished the token opens nothing. Without a token, setup is what
it always was on a self-hosted installation.
"""
from __future__ import annotations

import logging

import pyotp
import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import auth as auth_endpoints
from app.core.config import Settings, get_settings
from app.models.auth import AuthUser
from scripts import reset_2fa
from tests.conftest import TestAsyncSessionLocal

pytestmark = pytest.mark.asyncio

TOKEN = "f" * 24 + "0123456789abcdef0123456789abcdef0123456789"  # a fixture, not a real token
OTHER = "e" * 24 + "0123456789abcdef0123456789abcdef0123456789"
USERNAME = "owner"
PASSWORD = "supersecret-pass-123"
SETUP = "/api/v1/auth/setup"
CONFIRM = "/api/v1/auth/setup/confirm"
HEADER = auth_endpoints.SETUP_TOKEN_HEADER


@pytest.fixture
def with_token(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """After the client: its fixtures start every test from fresh settings."""
    monkeypatch.setattr(get_settings(), "SETUP_TOKEN", TOKEN)


async def _accounts(db: AsyncSession) -> int:
    return int((await db.execute(select(func.count()).select_from(AuthUser))).scalar_one())


def _credentials() -> dict[str, str]:
    return {"username": USERNAME, "password": PASSWORD}


async def _set_up(client: AsyncClient, headers: dict[str, str]) -> str:
    resp = await client.post(SETUP, json=_credentials(), headers=headers)
    assert resp.status_code == 200, resp.text
    secret: str = resp.json()["secret"]
    resp = await client.post(
        CONFIRM,
        json={**_credentials(), "code": pyotp.TOTP(secret).now()},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    return secret


def _refused(resp_status: int, body: dict[str, object]) -> bool:
    detail = body.get("detail")
    return resp_status == 403 and isinstance(detail, dict) and detail.get("code") == "setup.token_required"


@pytest.mark.usefixtures("with_token")
async def test_setup_without_the_token_is_refused_and_creates_nothing(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    begin = await client.post(SETUP, json=_credentials())
    assert _refused(begin.status_code, begin.json()), begin.text
    confirm = await client.post(CONFIRM, json={**_credentials(), "code": "123456"})
    assert _refused(confirm.status_code, confirm.json()), confirm.text
    assert await _accounts(db_session) == 0
    status = (await client.get("/api/v1/auth/status")).json()
    assert status["setup_complete"] is False


@pytest.mark.usefixtures("with_token")
async def test_an_empty_body_is_refused_not_read(client: AsyncClient) -> None:
    """The hosting side's verify probes with an empty body: refused, never a 422 that says more."""
    for path in (SETUP, CONFIRM):
        resp = await client.post(path, json={})
        assert _refused(resp.status_code, resp.json()), (path, resp.text)


@pytest.mark.usefixtures("with_token")
@pytest.mark.parametrize(
    "presented", [OTHER, TOKEN[:-1], TOKEN + "0", "", ("tökén-" + TOKEN[6:]).encode()]
)
async def test_a_wrong_token_is_refused(
    client: AsyncClient, db_session: AsyncSession, presented: str | bytes
) -> None:
    """Shorter, longer, empty, another, and one that is not ASCII: a 403 each, never a 500."""
    resp = await client.post(SETUP, json=_credentials(), headers={HEADER: presented})
    assert _refused(resp.status_code, resp.json()), resp.text
    assert await _accounts(db_session) == 0


@pytest.mark.usefixtures("with_token")
async def test_with_the_token_the_customer_completes_setup(client: AsyncClient) -> None:
    await _set_up(client, {HEADER: TOKEN})
    status = (await client.get("/api/v1/auth/status")).json()
    assert status["setup_complete"] is True
    assert status["authenticated"] is True


@pytest.mark.usefixtures("with_token")
async def test_a_first_run_cut_short_asks_the_token_and_the_password(client: AsyncClient) -> None:
    """The account exists once `/setup` answered: until setup is finished the confirm still needs
    the token, and its password besides (#2628)."""
    begin = await client.post(SETUP, json=_credentials(), headers={HEADER: TOKEN})
    assert begin.status_code == 200, begin.text
    body = {**_credentials(), "code": pyotp.TOTP(begin.json()["secret"]).now()}
    without = await client.post(CONFIRM, json=body)
    assert without.status_code == 403, without.text
    assert without.json()["detail"]["code"] == "setup.token_required"
    confirm = await client.post(CONFIRM, json=body, headers={HEADER: TOKEN})
    assert confirm.status_code == 200, confirm.text


@pytest.mark.usefixtures("with_token")
async def test_the_token_is_void_once_setup_is_complete(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _set_up(client, {HEADER: TOKEN})
    again = await client.post(
        SETUP, json={"username": "stranger", "password": "somebody-elses-pass-1"},
        headers={HEADER: TOKEN},
    )
    assert again.status_code == 409, again.text

    # After a host-side 2FA reset the wizard is open again; it asks the token again (#2628), and the
    # token alone opens nothing there: the account's own password is what it always was, the key.
    monkeypatch.setattr(reset_2fa, "AsyncSessionLocal", TestAsyncSessionLocal)
    assert await reset_2fa._reset() == 0
    db_session.expire_all()
    client.cookies.clear()
    auth_endpoints._login_history.clear()
    stranger = await client.post(
        SETUP, json={"username": "stranger", "password": "somebody-elses-pass-1"},
        headers={HEADER: TOKEN},
    )
    assert stranger.status_code == 401, stranger.text
    without = await client.post(SETUP, json=_credentials())
    assert without.status_code == 403, without.text
    owner = await client.post(SETUP, json=_credentials(), headers={HEADER: TOKEN})
    assert owner.status_code == 200, owner.text


async def test_without_a_configured_token_setup_is_as_before(client: AsyncClient) -> None:
    assert get_settings().SETUP_TOKEN == ""
    await _set_up(client, {})


@pytest.mark.usefixtures("with_token")
async def test_the_refusal_is_a_security_event_without_the_token(
    client: AsyncClient, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO):
        resp = await client.post(SETUP, json=_credentials(), headers={HEADER: OTHER})
    assert resp.status_code == 403, resp.text
    events = [r.getMessage() for r in caplog.records if r.name == "app.security"]
    assert len(events) == 1 and "kind=setup_token_refused" in events[0], events
    everything = "\n".join(r.getMessage() for r in caplog.records)
    assert TOKEN not in everything and OTHER not in everything


@pytest.mark.parametrize(
    "token",
    [
        "too-short-to-be-safe",
        "a" * 31,
        "a" * 257,
        "abc+def/ghi=" * 4,  # standard base64: the welcome link's fragment would not carry it
        " " + "a" * 40,
        "a" * 40 + " ",
        "a" * 20 + " " + "a" * 20,
        " " * 40,
    ],
)
async def test_a_token_the_welcome_link_cannot_carry_refuses_the_start(token: str) -> None:
    """Too short to be safe, or a token the setup screen would not take from the link."""
    with pytest.raises(ValueError, match="SETUP_TOKEN"):
        Settings(SETUP_TOKEN=token)


async def test_a_token_the_welcome_link_carries_starts() -> None:
    for token in (TOKEN, "0123456789abcdef" * 4, "A-z_9" * 7, "a" * 32, "a" * 256):
        held = Settings(SETUP_TOKEN=token).SETUP_TOKEN
        assert held == token
    assert Settings(SETUP_TOKEN="").SETUP_TOKEN == ""


@pytest.mark.usefixtures("with_token")
async def test_a_flood_of_refusals_is_braked(client: AsyncClient) -> None:
    """Refusals count toward the sign-in's per-address brake, so a flood ends at 429."""
    limit = auth_endpoints._LOGIN_RATE_LIMIT
    for _ in range(limit):
        resp = await client.post(SETUP, json={}, headers={HEADER: OTHER})
        assert _refused(resp.status_code, resp.json()), resp.text
    resp = await client.post(SETUP, json={}, headers={HEADER: OTHER})
    assert resp.status_code == 429, resp.text
    # The right token still passes the gate to the body's check.
    resp = await client.post(SETUP, json={}, headers={HEADER: TOKEN})
    assert resp.status_code == 422, resp.text


# ── A cloud tenant without a token fails closed (#2230) ───────────────────────────────────────────
# The token was opt-in: a tenant whose stack forgot it was open to its first visitor again.


@pytest.fixture
def on_cloud(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """After the client: its fixtures start every test from fresh settings."""
    monkeypatch.setattr(get_settings(), "BALANCE_DEPLOYMENT", "cloud")


def _not_configured(resp_status: int, body: dict[str, object]) -> bool:
    detail = body.get("detail")
    return (
        resp_status == 403
        and isinstance(detail, dict)
        and detail.get("code") == "setup.token_not_configured"
    )


@pytest.mark.usefixtures("on_cloud")
async def test_a_cloud_tenant_without_a_token_refuses_setup_and_creates_nothing(
    client: AsyncClient, db_session: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    assert get_settings().SETUP_TOKEN == ""
    with caplog.at_level(logging.INFO):
        for headers in ({}, {HEADER: TOKEN}):
            begin = await client.post(SETUP, json=_credentials(), headers=headers)
            assert _not_configured(begin.status_code, begin.json()), begin.text
            confirm = await client.post(
                CONFIRM, json={**_credentials(), "code": "123456"}, headers=headers
            )
            assert _not_configured(confirm.status_code, confirm.json()), confirm.text
    assert await _accounts(db_session) == 0
    assert (await client.get("/api/v1/auth/status")).json()["setup_complete"] is False
    events = [r.getMessage() for r in caplog.records if r.name == "app.security"]
    assert len(events) == 4, events
    assert all("kind=setup_token_not_configured" in e for e in events), events


@pytest.mark.usefixtures("on_cloud")
async def test_a_cloud_tenant_without_a_token_brakes_a_flood(client: AsyncClient) -> None:
    limit = auth_endpoints._LOGIN_RATE_LIMIT
    for _ in range(limit):
        resp = await client.post(SETUP, json={})
        assert _not_configured(resp.status_code, resp.json()), resp.text
    resp = await client.post(SETUP, json={})
    assert resp.status_code == 429, resp.text


@pytest.mark.usefixtures("on_cloud", "with_token")
async def test_a_cloud_tenant_with_its_token_sets_up_as_before(client: AsyncClient) -> None:
    resp = await client.post(SETUP, json=_credentials())
    assert _refused(resp.status_code, resp.json()), resp.text
    await _set_up(client, {HEADER: TOKEN})
    assert (await client.get("/api/v1/auth/status")).json()["setup_complete"] is True


async def test_a_self_hosted_box_without_a_token_stays_open(client: AsyncClient) -> None:
    assert get_settings().BALANCE_DEPLOYMENT == "selfhost"
    assert get_settings().SETUP_TOKEN == ""
    await _set_up(client, {})


async def test_after_a_2fa_reset_a_cloud_tenant_without_a_token_stays_closed(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """After a host-side 2FA reset the wizard is open again, and a cloud tenant without a setup
    token keeps it closed to everyone, the owner's password included, until the hosting side hands
    over a setup link (#2230, #2628): it fails closed, not open to whoever knows a password."""
    await _set_up(client, {})
    monkeypatch.setattr(get_settings(), "BALANCE_DEPLOYMENT", "cloud")
    monkeypatch.setattr(reset_2fa, "AsyncSessionLocal", TestAsyncSessionLocal)
    assert await reset_2fa._reset() == 0
    db_session.expire_all()
    client.cookies.clear()
    auth_endpoints._login_history.clear()
    stranger = await client.post(
        SETUP, json={"username": "stranger", "password": "somebody-elses-pass-1"}
    )
    assert stranger.status_code == 403, stranger.text
    owner = await client.post(SETUP, json=_credentials())
    assert owner.status_code == 403, owner.text
    assert owner.json()["detail"]["code"] == "setup.token_not_configured"
