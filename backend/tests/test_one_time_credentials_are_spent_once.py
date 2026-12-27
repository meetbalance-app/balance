"""A one-time credential signs in once, also when two requests carry it at the same moment (#1766, #1721).

A recovery code, a passkey challenge and the login challenge between the password and the second
factor are each good for one sign-in. The database decides which of two concurrent requests spends
a recovery code or a passkey challenge (one conditional statement, and only a request whose
statement matched the row goes on), and the login challenge is claimed in the same step as its
check.

These run against a database FILE in WAL mode, with the production engine's pragmas and a
connection per session, because that is where two requests are two connections and a write waits
for the other's commit. Each request gets a session of its own, and a session that has the
credential in hand waits there until the other request has it too; only then does either spend it.
"""
from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pyotp
import pytest
import pytest_asyncio
import time_machine
import webauthn
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool
from webauthn.helpers.structs import CredentialDeviceType

from app.api.deps import get_db, get_overlay_db
from app.api.v1.endpoints import auth as auth_endpoints
from app.core import database
from app.main import app
from app.models.auth import AuthUser, AuthWebAuthnChallenge, AuthWebAuthnCredential, RecoveryCode
from tests.schema_template import create_schema

pytestmark = pytest.mark.asyncio

USERNAME = "beheerder"
PASSWORD = "supersecret-pass-123"
#: base64url-decodable, as a stored credential id must be before it is offered to the browser.
CREDENTIAL_ID = "cred1721"
NOW = datetime(2026, 9, 28, 10, 0, 5, tzinfo=UTC)


class _Rendezvous:
    """Holds each arriving request until `parties` have arrived, or until `timeout` has passed.

    The timeout is for a request that is refused before it reaches the hold: the one that did
    arrive then goes on alone rather than wait for a request that is no longer coming.
    """

    def __init__(self, parties: int = 2, timeout: float = 10.0) -> None:
        self._parties = parties
        self._timeout = timeout
        self._arrived = 0
        self._all_here = asyncio.Event()

    async def arrive(self) -> None:
        self._arrived += 1
        if self._arrived >= self._parties:
            self._all_here.set()
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self._all_here.wait(), timeout=self._timeout)


class _FileDatabase:
    def __init__(self, path: Path) -> None:
        self.engine = create_async_engine(
            f"sqlite+aiosqlite:///{path}",
            connect_args={"check_same_thread": False, "timeout": 30},
            poolclass=NullPool,
        )
        # The production engine's own pragmas: WAL, busy_timeout, foreign keys.
        event.listen(self.engine.sync_engine, "connect", database._configure_sqlite_pragmas)
        self.plain = async_sessionmaker(bind=self.engine, expire_on_commit=False, autoflush=False)

    def hold_when(
        self, rendezvous: _Rendezvous, *, got: type | None = None, selected: type | None = None
    ) -> None:
        """From here on every request gets a session of its own, held once it has taken a row of
        `got` by its key (`db.get`) or has selected rows of `selected`."""

        class HeldOnceLoaded(AsyncSession):
            async def get(self, entity: Any, ident: Any, **kwargs: Any) -> Any:
                row = await super().get(entity, ident, **kwargs)
                if got is not None and entity is got:
                    await rendezvous.arrive()
                return row

            async def execute(self, statement: Any, *args: Any, **kwargs: Any) -> Any:
                result = await super().execute(statement, *args, **kwargs)
                described = getattr(statement, "column_descriptions", None) or [{}]
                if (
                    selected is not None
                    and getattr(statement, "is_select", False)
                    and described[0].get("entity") is selected
                ):
                    await rendezvous.arrive()
                return result

        sessions = async_sessionmaker(
            bind=self.engine, class_=HeldOnceLoaded, expire_on_commit=False, autoflush=False
        )

        async def session_per_request() -> AsyncGenerator[AsyncSession, None]:
            async with sessions() as session:
                yield session

        app.dependency_overrides[get_db] = session_per_request


@pytest_asyncio.fixture
async def file_db(tmp_path: Path) -> AsyncGenerator[_FileDatabase, None]:
    db = _FileDatabase(tmp_path / "balance.db")
    async with db.engine.begin() as conn:
        await conn.run_sync(create_schema)
    yield db
    await db.engine.dispose()


@pytest_asyncio.fixture
async def file_client(file_db: _FileDatabase) -> AsyncGenerator[AsyncClient, None]:
    auth_endpoints._login_history.clear()
    auth_endpoints._spent_challenges.clear()
    auth_endpoints._challenge_fail_counts.clear()

    async def session_per_request() -> AsyncGenerator[AsyncSession, None]:
        async with file_db.plain() as session:
            yield session

    app.dependency_overrides[get_db] = session_per_request
    app.dependency_overrides[get_overlay_db] = session_per_request
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            yield ac
    finally:
        app.dependency_overrides.clear()


async def _complete_setup(client: AsyncClient) -> list[str]:
    resp = await client.post("/api/v1/auth/setup", json={"username": USERNAME, "password": PASSWORD})
    assert resp.status_code == 200, resp.text
    resp = await client.post(
        "/api/v1/auth/setup/confirm",
        json={"username": USERNAME, "password": PASSWORD, "code": pyotp.TOTP(resp.json()["secret"]).now()},
    )
    assert resp.status_code == 200, resp.text
    client.cookies.clear()
    return list(resp.json()["recovery_codes"])


async def _challenge(client: AsyncClient) -> str:
    resp = await client.post("/api/v1/auth/login", json={"username": USERNAME, "password": PASSWORD})
    assert resp.status_code == 200, resp.text
    return str(resp.json()["challenge"])


async def test_one_recovery_code_sent_twice_at_once_signs_in_once(
    file_client: AsyncClient, file_db: _FileDatabase
) -> None:
    codes = await _complete_setup(file_client)
    # Two sign-ins, each with a challenge of its own: a challenge names its second, so the second
    # password step is taken two seconds later.
    with time_machine.travel(NOW, tick=False):
        first = await _challenge(file_client)
    with time_machine.travel(NOW + timedelta(seconds=2), tick=False):
        second = await _challenge(file_client)
        assert first != second
        file_db.hold_when(_Rendezvous(), selected=RecoveryCode)
        answers = await asyncio.gather(
            *(
                file_client.post("/api/v1/auth/login/totp", json={"challenge": challenge, "recovery_code": codes[0]})
                for challenge in (first, second)
            )
        )

    assert sorted(answer.status_code for answer in answers) == [200, 401]
    async with file_db.plain() as db:
        used = (await db.execute(select(RecoveryCode).where(RecoveryCode.used_at.is_not(None)))).scalars().all()
    assert len(used) == 1


async def test_one_login_challenge_sent_twice_at_once_signs_in_once(
    file_client: AsyncClient, file_db: _FileDatabase
) -> None:
    """Two different good recovery codes on one challenge: the challenge decides, and it is one."""
    codes = await _complete_setup(file_client)
    challenge = await _challenge(file_client)
    # A request refused at the challenge never reaches the hold; the other then goes on alone.
    file_db.hold_when(_Rendezvous(timeout=1.0), got=AuthUser)

    answers = await asyncio.gather(
        *(
            file_client.post("/api/v1/auth/login/totp", json={"challenge": challenge, "recovery_code": code})
            for code in codes[:2]
        )
    )

    assert sorted(answer.status_code for answer in answers) == [200, 401]


async def test_a_refused_second_factor_leaves_the_login_challenge_for_the_next_try(
    file_client: AsyncClient,
) -> None:
    codes = await _complete_setup(file_client)
    challenge = await _challenge(file_client)
    wrong = await file_client.post("/api/v1/auth/login/totp", json={"challenge": challenge, "code": "000000"})
    assert wrong.status_code == 401
    right = await file_client.post("/api/v1/auth/login/totp", json={"challenge": challenge, "recovery_code": codes[0]})
    assert right.status_code == 200, right.text
    again = await file_client.post("/api/v1/auth/login/totp", json={"challenge": challenge, "recovery_code": codes[1]})
    assert again.status_code == 401


async def test_one_passkey_challenge_sent_twice_at_once_signs_in_once(
    file_client: AsyncClient, file_db: _FileDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _complete_setup(file_client)
    async with file_db.plain() as db:
        user = (await db.execute(select(AuthUser))).scalar_one()
        db.add(
            AuthWebAuthnCredential(
                user_id=user.id, credential_id=CREDENTIAL_ID, credential_public_key=b"\x01", sign_count=1
            )
        )
        await db.commit()
    # The signature is not what is measured here: the verifier accepts, as a real one would for a
    # good assertion, and the challenge alone decides.
    monkeypatch.setattr(
        webauthn,
        "verify_authentication_response",
        lambda **_: SimpleNamespace(
            new_sign_count=2,
            credential_device_type=CredentialDeviceType.MULTI_DEVICE,
            credential_backed_up=True,
        ),
    )
    options = await file_client.post("/api/v1/auth/webauthn/login/options")
    assert options.status_code == 200, options.text
    body = {"challenge_id": options.json()["challenge_id"], "credential": {"id": CREDENTIAL_ID}}
    file_db.hold_when(_Rendezvous(), got=AuthWebAuthnChallenge)

    answers = await asyncio.gather(
        *(file_client.post("/api/v1/auth/webauthn/login/verify", json=body) for _ in range(2))
    )

    assert sorted(answer.status_code for answer in answers) == [200, 401]
