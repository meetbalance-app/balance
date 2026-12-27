"""Regression: server-side session expiry + idle-window enforcement.

`get_valid_session` runs on every authenticated request and is a security boundary:
an absolute-expired, idle-expired or revoked session must be rejected, and a valid
request must slide the idle window forward. This guards the idle-timeout default
(now 7 days) and any future refactor of the validation logic.
"""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.services import auth_service
from app.services.auth_service import _utcnow

PASSWORD = "correct horse battery staple"


async def _user_with_session(db_session: AsyncSession):
    user = await auth_service.create_user(db_session, "owner", PASSWORD)
    raw_token, session = await auth_service.create_session(db_session, user, "1.2.3.4", "pytest")
    return raw_token, session


async def test_idle_expired_session_is_rejected(db_session: AsyncSession) -> None:
    raw_token, session = await _user_with_session(db_session)
    session.idle_expires_at = _utcnow() - timedelta(minutes=1)  # idle window lapsed
    await db_session.flush()
    assert await auth_service.get_valid_session(db_session, raw_token) is None


async def test_absolute_expired_session_is_rejected(db_session: AsyncSession) -> None:
    raw_token, session = await _user_with_session(db_session)
    session.expires_at = _utcnow() - timedelta(minutes=1)  # hard cap reached
    await db_session.flush()
    assert await auth_service.get_valid_session(db_session, raw_token) is None


async def test_revoked_session_is_rejected(db_session: AsyncSession) -> None:
    raw_token, session = await _user_with_session(db_session)
    session.revoked_at = _utcnow()
    await db_session.flush()
    assert await auth_service.get_valid_session(db_session, raw_token) is None


async def test_valid_request_slides_the_idle_window(db_session: AsyncSession) -> None:
    raw_token, session = await _user_with_session(db_session)
    near = _utcnow() + timedelta(minutes=1)  # idle window about to lapse
    session.idle_expires_at = near
    await db_session.flush()

    valid = await auth_service.get_valid_session(db_session, raw_token)

    assert valid is not None
    # The idle window slid forward to now + SESSION_IDLE_TIMEOUT_MINUTES (default 7d),
    # well beyond the near-lapse point it had before.
    assert valid.idle_expires_at > near + timedelta(hours=1)
