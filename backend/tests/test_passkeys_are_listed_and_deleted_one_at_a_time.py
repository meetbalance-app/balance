"""Passkeys are listed, and deleted one at a time (#1084).

WHAT THIS PINS. Until this issue the only thing the app could do with its passkeys was wipe every
one of them (`DELETE /webauthn/credentials`): no list, no dates, no way to remove the laptop's
passkey and keep the phone's. The owner's decision of 20 September 2026 (B): a list of what the
model already holds -- device type, backup state, transports, added, last used -- and a delete per
row. No name column, so nothing migrates.

THE ROUTES LIVE IN `endpoints/auth.py`, a STOP path, and landed by applyscript on the same
commit as this file; until then these tests carried a strict xfail under one name.
"""
from __future__ import annotations

from datetime import datetime, timedelta

import pyotp
import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.models.auth import AuthUser, AuthWebAuthnCredential
from tests.conftest import TestAsyncSessionLocal
from tests.test_auth_flow import PASSWORD, _complete_setup

pytestmark = pytest.mark.asyncio

# APPLY-1084 LANDED THE TWO ROUTES on this commit. Until then this name was a strict xfail and the
# four tests below were the contract; now it passes them through and they are the permanent test.
until_applyscript_1084 = pytest.mark.asyncio


async def _seed_two_passkeys() -> tuple[int, int]:
    """The phone's passkey (older, synced) and the laptop's (newer, bound to one device)."""
    async with TestAsyncSessionLocal() as session:
        user = (await session.execute(select(AuthUser))).scalars().one()
        older = AuthWebAuthnCredential(
            user_id=user.id,
            credential_id="cred_phone",
            credential_public_key=b"\x01",
            sign_count=4,
            transports="hybrid,internal",
            device_type="multi_device",
            backed_up=True,
            last_used_at=datetime(2026, 9, 20, 7, 40),
        )
        newer = AuthWebAuthnCredential(
            user_id=user.id,
            credential_id="cred_laptop",
            credential_public_key=b"\x02",
            sign_count=0,
            transports="internal",
            device_type="single_device",
            backed_up=False,
        )
        session.add_all([older, newer])
        await session.flush()
        # Oldest first is the order the list promises, so the two must not share a second.
        older.created_at = datetime(2026, 9, 1, 9, 12)
        newer.created_at = older.created_at + timedelta(days=10)
        await session.commit()
        return older.id, newer.id


async def _csrf(client: AsyncClient) -> str:
    me = await client.get("/api/v1/auth/me")
    assert me.status_code == 200, me.text
    return me.json()["csrf_token"]


@until_applyscript_1084
async def test_the_list_carries_what_the_model_holds_oldest_first(client: AsyncClient) -> None:
    await _complete_setup(client)
    older_id, newer_id = await _seed_two_passkeys()

    resp = await client.get("/api/v1/auth/webauthn/credentials")
    assert resp.status_code == 200, resp.text
    rows = resp.json()
    assert [row["id"] for row in rows] == [older_id, newer_id]

    phone = rows[0]
    assert phone["credential_id"] == "cred_phone"
    assert phone["device_type"] == "multi_device"
    assert phone["backed_up"] is True
    assert phone["transports"] == ["hybrid", "internal"]
    assert phone["created_at"].startswith("2026-09-01T09:12")
    assert phone["last_used_at"].startswith("2026-09-20T07:40")

    laptop = rows[1]
    assert laptop["transports"] == ["internal"]
    assert laptop["backed_up"] is False
    assert laptop["last_used_at"] is None, "never used until it unlocks the app once"
    assert "credential_public_key" not in laptop and "sign_count" not in laptop, (
        "the key material and the counter are the verifier's, never the screen's"
    )


@until_applyscript_1084
async def test_one_passkey_goes_and_the_other_stays(client: AsyncClient) -> None:
    secret, _ = await _complete_setup(client)
    older_id, newer_id = await _seed_two_passkeys()
    csrf = await _csrf(client)
    # Behind the step-up since #1759: the password and the current code.
    step_up = {"current_password": PASSWORD, "totp_code": pyotp.TOTP(secret).now()}

    resp = await client.request(
        "DELETE", f"/api/v1/auth/webauthn/credentials/{older_id}", json=step_up, headers={"X-CSRF-Token": csrf}
    )
    assert resp.status_code == 204, resp.text

    resp = await client.get("/api/v1/auth/webauthn/credentials")
    assert [row["id"] for row in resp.json()] == [newer_id]

    # Gone is gone: a second delete of the same row is a 404, not a silent 204.
    resp = await client.request(
        "DELETE", f"/api/v1/auth/webauthn/credentials/{older_id}", json=step_up, headers={"X-CSRF-Token": csrf}
    )
    assert resp.status_code == 404


@until_applyscript_1084
async def test_a_passkey_that_is_not_yours_is_not_found(client: AsyncClient) -> None:
    """Only one user exists, so 'somebody else's' is a row that does not exist -- and the answer
    must be the same 404 rather than a 403 that would confirm a row is there."""
    secret, _ = await _complete_setup(client)
    csrf = await _csrf(client)

    step_up = {"current_password": PASSWORD, "totp_code": pyotp.TOTP(secret).now()}
    resp = await client.request(
        "DELETE", "/api/v1/auth/webauthn/credentials/424242", json=step_up, headers={"X-CSRF-Token": csrf}
    )
    assert resp.status_code == 404
    # The route's own 404, not the router's: a path nobody serves is also a 404 today, and this
    # sentence is what tells the two apart.
    assert resp.json()["detail"] == "Passkey not found."


@until_applyscript_1084
async def test_the_list_is_behind_the_session(client: AsyncClient) -> None:
    """Without a session the list answers 401 (today the path knows only DELETE: 405)."""
    resp = await client.get("/api/v1/auth/webauthn/credentials")
    assert resp.status_code == 401
