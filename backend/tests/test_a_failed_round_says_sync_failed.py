"""A sync round that fails as a whole sends "Sync failed", by push and to the channels (#2026).

The notice went out from inside a round that reached its end, when some accounts had failed. A
round that stopped altogether — the provider, the database, anything after the account loop, a
SimpleFIN Bridge that answers 402 or 500 — was written to the activity log and told nobody, though
the grid's row promises an alert "when a bank synchronization fails". Each of the three ways a
round runs is driven here: the scheduled Enable Banking job, the button, and the SimpleFIN round.
A SimpleFIN access the bridge refused is the bank-disconnect event, announced on its own, and
sends no second notice, as a lapsed Enable Banking consent sends none (#1043).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import delete, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.activity_event import ActivityEvent
from app.models.app_setting import AppSetting
from app.schemas.dashboard import SyncStatus
from app.services import (
    notification_channels,
    push_notifications,
    simplefin_sync,
    sync_history,
    sync_service,
)
from app.services.enable_banking import EnableBankingError
from app.services.simplefin import ACCESS_REVOKED, PAYMENT_REQUIRED, SimpleFinError

pytestmark = pytest.mark.asyncio


class _Sent:
    """What reached the two senders: the pushes' and the channels' (trigger, title)."""

    def __init__(self) -> None:
        self.pushes: list[tuple[str, str]] = []
        self.channels: list[tuple[str, str]] = []


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> _Sent:
    seen = _Sent()

    async def send_push(_db: AsyncSession, trigger: str, *, title: str, **_: Any) -> tuple[int, int]:
        seen.pushes.append((trigger, title))
        return 0, 0

    async def dispatch(_db: AsyncSession, *, trigger: str, title: str, **_: Any) -> None:
        seen.channels.append((trigger, title))

    monkeypatch.setattr(push_notifications, "send_push", send_push)
    monkeypatch.setattr(notification_channels, "dispatch_apprise_notification", dispatch)
    return seen


def _raising(exc: Exception) -> Callable[..., Awaitable[SyncStatus]]:
    async def _sync(session: AsyncSession, **_: object) -> SyncStatus:
        raise exc

    return _sync


def _returning() -> Callable[..., Awaitable[SyncStatus]]:
    async def _sync(session: AsyncSession, **_: object) -> SyncStatus:
        return SyncStatus(status="ok", accounts_synced=1, transactions_synced=0)

    return _sync


FAILED = ("sync_error", "Sync failed")


async def test_the_scheduled_round_that_fails_says_so(
    db_session: AsyncSession, own_session: None, sent: _Sent, monkeypatch: pytest.MonkeyPatch
) -> None:
    import app.main as main_module

    monkeypatch.setattr(sync_service, "sync_all_accounts", _raising(RuntimeError("after the account loop")))
    await main_module._scheduled_sync()

    assert sent.pushes == [FAILED]
    assert sent.channels == [FAILED]


async def test_the_button_round_that_fails_says_so_on_every_branch(
    db_session: AsyncSession, own_session: None, sent: _Sent, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.api.v1.endpoints import sync as sync_endpoint

    errors: list[Exception] = [
        EnableBankingError("EB API 500", status_code=500),
        OperationalError("COMMIT", {}, Exception("database is locked")),
        RuntimeError("anything else"),
    ]
    for exc in errors:
        monkeypatch.setattr(sync_service, "sync_all_accounts", _raising(exc))
        await sync_endpoint._run_sync()
        # Each branch as a first failure: a second one in a row is the same event (#1973).
        await db_session.execute(delete(AppSetting).where(AppSetting.key == sync_history.NOTICES_KEY))
        await db_session.commit()

    assert sent.pushes == [FAILED] * len(errors)
    assert sent.channels == [FAILED] * len(errors)


async def test_a_round_that_ran_to_its_end_sends_nothing_from_outside(
    db_session: AsyncSession, own_session: None, sent: _Sent, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The per-account notice is the round's own; the wrapper adds no second one."""
    import app.main as main_module

    monkeypatch.setattr(sync_service, "sync_all_accounts", _returning())
    await main_module._scheduled_sync()

    assert sent.pushes == [] and sent.channels == []


@pytest.mark.parametrize(
    "exc",
    [SimpleFinError(PAYMENT_REQUIRED, "SimpleFIN Bridge asks for payment."), RuntimeError("bridge outage")],
    ids=["payment-required", "unexpected"],
)
async def test_the_simplefin_round_that_fails_says_so(
    db_session: AsyncSession, own_session: None, sent: _Sent, monkeypatch: pytest.MonkeyPatch, exc: Exception
) -> None:
    monkeypatch.setattr(simplefin_sync, "sync_simplefin", _raising(exc))
    await simplefin_sync.run_and_record(reserved=False, scheduled=True)

    assert sent.pushes == [FAILED]
    assert sent.channels == [FAILED]


async def test_a_refused_simplefin_access_sends_no_second_notice(
    db_session: AsyncSession, own_session: None, sent: _Sent, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        simplefin_sync, "sync_simplefin", _raising(SimpleFinError(ACCESS_REVOKED, "SimpleFIN refused access."))
    )
    await simplefin_sync.run_and_record(reserved=False, scheduled=True)

    assert sent.pushes == [] and sent.channels == []


async def test_a_notice_that_cannot_be_sent_leaves_the_round_as_it_was(
    db_session: AsyncSession, own_session: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    import app.main as main_module

    push = AsyncMock(side_effect=RuntimeError("push service down"))
    monkeypatch.setattr(push_notifications, "send_push", push)
    monkeypatch.setattr(sync_service, "sync_all_accounts", _raising(RuntimeError("after the account loop")))
    await main_module._scheduled_sync()

    assert push.await_count == 1, "the notice was attempted"
    rows = (await db_session.execute(select(ActivityEvent.event, ActivityEvent.failed))).all()
    assert [tuple(row) for row in rows] == [("sync.failed", True)]
