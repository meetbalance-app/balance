"""The access log's failed or slow line names the client's address and the signed-in subject (#2113).

Without them a refused request in the journal could not be tied to an address or to the account
or API key that made it without reading other lines. The subject is the API key's id or the
signed-in user's id, `machine` for the machine API_TOKEN (#2166), or `-` when the request carried
none of them; no header, token or body is written.
`key:<id>`, not `api_key:<id>`: the redaction filter reads `api_key:` as a credential and masks it.

ASVS V16.2.1 (#2096), for the refusals it names: a refused sign-in, a refused re-confirmation, and a
request refused for its token (a key, a key's scope, an ended session, a missing or wrong CSRF
token). A write refused for its CSRF token beside a live session wrote `subject=-`.
"""
from __future__ import annotations

import logging

import pyotp
import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import SESSION_COOKIE_NAME
from app.api.v1.endpoints import accounts as accounts_endpoint
from app.core.config import get_settings
from app.core.redaction import redact_sensitive_text
from app.models.auth import AuthUser
from app.schemas.api_key import ApiKeyCreate
from app.services.api_key_service import create_api_key
from tests.test_auth_flow import PASSWORD, USERNAME, _complete_setup
from tests.test_devices_and_sessions import _use_cookie

pytestmark = pytest.mark.asyncio

CLIENT = "127.0.0.1"  # the address ASGITransport gives every test request
# A visitor behind the bundled proxy: loopback is a trusted proxy, so the line names the visitor.
VISITOR = "2001:db8::7"
FROM_VISITOR = {"X-Forwarded-For": VISITOR}
MISSING_ACCOUNT = "/api/v1/accounts/987654"
WRONG_PASSWORD = "wrong-password-7xQ"
WRONG_CSRF = "not-this-sessions-csrf-token-5d1e"


# Each test clears the capture before its request: on a busy runner the setup's own requests pass
# the slow threshold and log a line of their own, which is not the line under test.
def _access_lines(caplog: pytest.LogCaptureFixture) -> list[str]:
    lines = [r.getMessage() for r in caplog.records if r.name == "app.access"]
    for line in lines:
        assert redact_sensitive_text(line) == line, f"the redaction filter changes {line!r}"
    return lines


async def test_a_refused_api_key_names_the_client_and_no_subject(
    client: AsyncClient, caplog: pytest.LogCaptureFixture
) -> None:
    await _complete_setup(client)
    client.cookies.clear()
    wrong_key = "bk_live_not-a-real-key-4f9a1c"
    with caplog.at_level(logging.WARNING, logger="app.access"):
        caplog.clear()
        resp = await client.get("/api/v1/accounts", headers={"X-API-Key": wrong_key})
    assert resp.status_code == 401, resp.text
    lines = _access_lines(caplog)
    assert len(lines) == 1, lines
    assert f"client='{CLIENT}'" in lines[0], lines
    assert "subject=-" in lines[0], lines
    assert wrong_key not in lines[0] and "not-a-real-key" not in lines[0], lines


async def test_a_signed_in_failure_names_the_user(
    client: AsyncClient, db_session: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    await _complete_setup(client)
    user = (await db_session.execute(AuthUser.__table__.select())).first()
    assert user is not None
    with caplog.at_level(logging.WARNING, logger="app.access"):
        caplog.clear()
        resp = await client.get(MISSING_ACCOUNT)
    assert resp.status_code == 404, resp.text
    lines = _access_lines(caplog)
    assert len(lines) == 1, lines
    assert f"client='{CLIENT}'" in lines[0], lines
    assert f"subject=user:{user.id}" in lines[0], lines


async def test_an_api_key_failure_names_the_key(
    client: AsyncClient, db_session: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    await _complete_setup(client)
    client.cookies.clear()
    key, raw = await create_api_key(db_session, ApiKeyCreate(name="reader", scopes=["read"]))
    await db_session.commit()
    with caplog.at_level(logging.WARNING, logger="app.access"):
        caplog.clear()
        resp = await client.get(MISSING_ACCOUNT, headers={"X-API-Key": raw})
    assert resp.status_code == 404, resp.text
    lines = _access_lines(caplog)
    assert len(lines) == 1, lines
    assert f"subject=key:{key.id}" in lines[0], lines
    assert raw not in lines[0], lines


async def test_a_machine_token_failure_names_the_machine(
    client: AsyncClient, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#2166, item 7: the machine API_TOKEN set no subject, so its failure read as anonymous."""
    machine_token = "m" * 40
    monkeypatch.setattr(get_settings(), "API_TOKEN", machine_token)
    await _complete_setup(client)
    client.cookies.clear()
    with caplog.at_level(logging.WARNING, logger="app.access"):
        caplog.clear()
        resp = await client.get(
            MISSING_ACCOUNT, headers={"Authorization": f"Bearer {machine_token}"}
        )
    assert resp.status_code == 404, resp.text
    lines = _access_lines(caplog)
    assert len(lines) == 1, lines
    assert "subject=machine" in lines[0], lines
    assert machine_token not in lines[0], lines


async def test_a_crash_names_the_client_and_the_user(
    client: AsyncClient,
    db_session: AsyncSession,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The line the middleware writes for an exception, before the handler's 500 goes out."""
    await _complete_setup(client)
    user = (await db_session.execute(AuthUser.__table__.select())).first()
    assert user is not None

    async def _crash(_db: AsyncSession) -> None:
        raise RuntimeError("probe fault")

    monkeypatch.setattr(accounts_endpoint.fx, "get_base_currency", _crash)
    with caplog.at_level(logging.WARNING, logger="app.access"), pytest.raises(RuntimeError):
        caplog.clear()
        await client.get("/api/v1/accounts")
    lines = _access_lines(caplog)
    assert len(lines) == 1 and "-> 500" in lines[0], lines
    assert f"client='{CLIENT}'" in lines[0], lines
    assert f"subject=user:{user.id}" in lines[0], lines


# ── The refusals of ASVS V16.2.1 (#2096) ──────────────────────────────────────


async def _user_id(db_session: AsyncSession) -> int:
    user = (await db_session.execute(AuthUser.__table__.select())).first()
    assert user is not None
    return int(user.id)


async def _csrf(client: AsyncClient) -> str:
    return str((await client.get("/api/v1/auth/me")).json()["csrf_token"])


def _one_line(caplog: pytest.LogCaptureFixture, *secrets: str) -> str:
    """The request's one access line; nothing the request logged holds any of the secrets."""
    lines = _access_lines(caplog)
    assert len(lines) == 1, lines
    for secret in secrets:
        assert secret, "an empty secret is in every line and proves nothing"
        assert secret not in caplog.text, f"the log holds {secret!r}"
    return lines[0]


async def test_a_refused_sign_in_names_the_visitor_and_no_one(
    client: AsyncClient, caplog: pytest.LogCaptureFixture
) -> None:
    """No one is signed in: `subject=-`, and the name typed stays out with the password."""
    await _complete_setup(client)
    client.cookies.clear()
    with caplog.at_level(logging.INFO):
        caplog.clear()
        resp = await client.post(
            "/api/v1/auth/login",
            json={"username": USERNAME, "password": WRONG_PASSWORD},
            headers=FROM_VISITOR,
        )
    assert resp.status_code == 401, resp.text
    line = _one_line(caplog, WRONG_PASSWORD)
    assert f"client='{VISITOR}'" in line and "subject=-" in line, line
    assert USERNAME not in line, line


async def test_a_refused_re_confirmation_names_the_user(
    client: AsyncClient, db_session: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    secret, recovery = await _complete_setup(client)
    user_id = await _user_id(db_session)
    token, csrf = client.cookies[SESSION_COOKIE_NAME], await _csrf(client)
    code = pyotp.TOTP(secret).now()
    with caplog.at_level(logging.INFO):
        caplog.clear()
        resp = await client.post(
            "/api/v1/auth/logout-all",
            json={"current_password": WRONG_PASSWORD, "totp_code": code},
            headers={"X-CSRF-Token": csrf, **FROM_VISITOR},
        )
    assert resp.status_code == 401, resp.text
    line = _one_line(caplog, WRONG_PASSWORD, PASSWORD, token, csrf, *recovery)
    assert f"client='{VISITOR}'" in line and f"subject=user:{user_id}" in line, line
    assert code not in line, line


@pytest.mark.parametrize("csrf", [None, WRONG_CSRF], ids=["missing", "wrong"])
@pytest.mark.parametrize(
    ("method", "body"),
    # With a body the body gate (`BodyAuthGate`, #1758) refuses it, before the route's own gate.
    [("DELETE", None), ("PATCH", {"name": "Refused"})],
    ids=["no-body", "body-gate"],
)
async def test_a_write_refused_for_its_csrf_token_names_the_user(
    client: AsyncClient,
    db_session: AsyncSession,
    caplog: pytest.LogCaptureFixture,
    csrf: str | None,
    method: str,
    body: dict[str, str] | None,
) -> None:
    """The session is live and names its account; only the CSRF token beside it fails."""
    await _complete_setup(client)
    user_id = await _user_id(db_session)
    token = client.cookies[SESSION_COOKIE_NAME]
    headers = {**FROM_VISITOR, **({"X-CSRF-Token": csrf} if csrf else {})}
    with caplog.at_level(logging.INFO):
        caplog.clear()
        resp = await client.request(method, MISSING_ACCOUNT, json=body, headers=headers)
    assert resp.status_code == 403 and "CSRF" in resp.text, resp.text
    line = _one_line(caplog, token, WRONG_CSRF)
    assert f"client='{VISITOR}'" in line and f"subject=user:{user_id}" in line, line


async def test_a_sign_out_refused_for_its_csrf_token_names_the_user(
    client: AsyncClient, db_session: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    """`/logout` is on the open list and checks a live session's CSRF token itself (#1778)."""
    await _complete_setup(client)
    user_id = await _user_id(db_session)
    token = client.cookies[SESSION_COOKIE_NAME]
    with caplog.at_level(logging.INFO):
        caplog.clear()
        resp = await client.post(
            "/api/v1/auth/logout", headers={"X-CSRF-Token": WRONG_CSRF, **FROM_VISITOR}
        )
    assert resp.status_code == 403 and "CSRF" in resp.text, resp.text
    line = _one_line(caplog, token, WRONG_CSRF)
    assert f"client='{VISITOR}'" in line and f"subject=user:{user_id}" in line, line


async def test_a_key_refused_for_its_scope_names_the_key(
    client: AsyncClient, db_session: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    await _complete_setup(client)
    client.cookies.clear()
    key, raw = await create_api_key(db_session, ApiKeyCreate(name="reader", scopes=["read"]))
    await db_session.commit()
    with caplog.at_level(logging.INFO):
        caplog.clear()
        resp = await client.delete(MISSING_ACCOUNT, headers={"X-API-Key": raw, **FROM_VISITOR})
    assert resp.status_code == 403 and "scope" in resp.text, resp.text
    line = _one_line(caplog, raw)
    assert f"client='{VISITOR}'" in line and f"subject=key:{key.id}" in line, line


async def test_an_ended_session_names_the_visitor_and_no_one(
    client: AsyncClient, caplog: pytest.LogCaptureFixture
) -> None:
    """A signed-out session's cookie sent again authenticates no one: `subject=-`."""
    await _complete_setup(client)
    token, csrf = client.cookies[SESSION_COOKIE_NAME], await _csrf(client)
    resp = await client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf})
    assert resp.status_code == 204, resp.text
    _use_cookie(client, token)
    with caplog.at_level(logging.INFO):
        caplog.clear()
        resp = await client.get(MISSING_ACCOUNT, headers=FROM_VISITOR)
    assert resp.status_code == 401, resp.text
    line = _one_line(caplog, token, csrf)
    assert f"client='{VISITOR}'" in line and "subject=-" in line, line
