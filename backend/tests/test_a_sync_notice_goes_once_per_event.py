"""A sync notice goes once per event, and what went out is stored, so a restart does not repeat it (#1973).

"Sync failed" went out after every round in which an account failed, and "Bank connection expiring
soon" after every round in the three days before a consent ended: every six hours for one event.
"Bank connection disconnected" went once per lapse, but its mark lived in process memory and a
restart sent it again; so did the day a consent the bank ended was first seen (#1972), which the
lapse is dated by. Now each notice stores the events it went out for (`sync_history`): "Sync failed"
again only when an account fails that had not, or after a round without failures; the early warning
once per end date; the disconnect once per lapse, across restarts.

The real Enable Banking round is driven; `_restart` puts every piece of process memory back to what
a fresh start has.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from app.models.app_setting import AppSetting
from app.services import (
    notification_channels,
    push_notifications,
    simplefin_sync,
    sync_history,
    sync_service,
)
from app.services.enable_banking import EnableBankingError
from tests.simplefin_bridge import install
from tests.sync_harness import CHECKING, mock_client, wire_balance
from tests.test_simplefin_sync import CARD, _bridge, _connect

pytestmark = pytest.mark.asyncio

FAILED = ("sync_error", "Sync failed")
EXPIRING = ("token_expiry", "Bank connection expiring soon")
DISCONNECTED = ("bank_disconnect", "Bank connection disconnected")


class _Sent:
    def __init__(self) -> None:
        self.channels: list[tuple[str, str]] = []
        self.pushes: list[tuple[str, str]] = []


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> _Sent:
    seen = _Sent()

    async def send_push(_db: AsyncSession, trigger: str, *, title: str, **_: Any) -> tuple[int, int]:
        seen.pushes.append((trigger, title))
        return 1, 1

    async def dispatch(_db: AsyncSession, *, trigger: str, title: str, **_: Any) -> int:
        seen.channels.append((trigger, title))
        return 1

    monkeypatch.setattr(push_notifications, "send_push", send_push)
    monkeypatch.setattr(notification_channels, "dispatch_apprise_notification", dispatch)
    return seen


def _restart() -> None:
    """What a fresh process holds: nothing announced, nothing first seen, no expiry known."""
    sync_service._is_syncing = False
    sync_service._last_sync_at = None
    sync_service._expiry_date = None
    sync_service._account_errors.clear()
    for name, fresh in (("_disconnect_announced_for", None), ("_ended_on", {})):
        if hasattr(sync_service, name):  # gone since the notices are stored (#1973)
            setattr(sync_service, name, fresh)


def _session(session_id: str, valid_until: date) -> dict:
    return {
        "session_id": session_id,
        "access": {"valid_until": f"{valid_until.isoformat()}T00:00:00Z"},
        "aspsp": {"name": "Testbank"},
        "accounts": [CHECKING],
    }


async def _round(
    db: AsyncSession,
    sessions: list[dict],
    *,
    failing: bool = False,
    ended: frozenset[str] = frozenset(),
    day: date | None = None,
) -> None:
    """One round on `day` (today), the sessions in `ended` revoked by the bank."""
    client = mock_client([CHECKING], {CHECKING["uid"]: wire_balance("100.00")})
    inner = client.__aenter__.return_value
    live = next((s for s in sessions if s["access"]["valid_until"] >= today_local().isoformat()), sessions[0])
    inner.get_session = AsyncMock(return_value={"accounts": [CHECKING], "access": live["access"]})
    if ended:

        async def get_session(session_id: str) -> dict:
            status = "REVOKED" if session_id in ended else "AUTHORIZED"
            return {"accounts": [CHECKING], "access": live["access"], "status": status}

        inner.get_session = get_session
    if failing:

        async def refused(account_id: str, date_from: object, date_to: object, on_truncation: object = None) -> Any:
            raise EnableBankingError("EB API 500", status_code=500)
            yield  # an async generator, as the client's own

        inner.iter_transaction_pages = refused
    with (
        patch("app.services.sync_service.load_sessions_db", AsyncMock(return_value=sessions)),
        patch("app.services.sync_service.upsert_session_db", AsyncMock(return_value=None)),
        patch("app.services.sync_service.EnableBankingClient", return_value=client),
        patch("app.services.sync_service.today_local", return_value=day or today_local()),
        patch("app.services.sync_extractors.today_local", return_value=day or today_local()),
    ):
        await sync_service.sync_all_accounts(db)


@pytest.fixture(autouse=True)
def _fresh() -> None:
    _restart()


async def test_sync_failed_goes_once_while_the_same_account_fails_and_again_after_it_recovered(
    db_session: AsyncSession, sent: _Sent
) -> None:
    live = [_session("s-live", today_local() + timedelta(days=60))]

    await _round(db_session, live, failing=True)
    _restart()
    await _round(db_session, live, failing=True)
    assert sent.channels.count(FAILED) == 1, sent.channels
    assert sent.pushes.count(FAILED) == 1, sent.pushes

    await _round(db_session, live)
    await _round(db_session, live, failing=True)
    assert sent.channels.count(FAILED) == 2, "a new failure after a clean round is a new event"


async def test_the_early_warning_goes_once_per_end_date(db_session: AsyncSession, sent: _Sent) -> None:
    ending = [_session("s-ending", today_local() + timedelta(days=2))]

    await _round(db_session, ending)
    _restart()
    await _round(db_session, ending)

    assert sent.channels.count(("token_expiry", "Bank connection expiring soon")) == 1, sent.channels
    assert [p for p in sent.pushes if p[0] == "token_expiry"] == [EXPIRING], sent.pushes


async def test_the_disconnect_goes_once_per_lapse_across_a_restart(db_session: AsyncSession, sent: _Sent) -> None:
    sessions = [
        _session("s-live", today_local() + timedelta(days=60)),
        {**_session("s-lapsed", today_local() - timedelta(days=5)), "accounts": [{**CHECKING, "uid": "acc-gone"}]},
    ]

    await _round(db_session, sessions)
    _restart()
    await _round(db_session, sessions)

    assert sent.channels.count(DISCONNECTED) == 1, sent.channels


async def test_a_raised_round_says_sync_failed_once_until_a_round_runs_clean(
    db_session: AsyncSession, sent: _Sent
) -> None:
    for _ in range(3):
        await sync_history.announce_failed_round(db_session, "Enable Banking")
    assert sent.channels == [FAILED] and sent.pushes == [FAILED]

    await _round(db_session, [_session("s-live", today_local() + timedelta(days=60))])
    await sync_history.announce_failed_round(db_session, "Enable Banking")
    assert sent.channels == [FAILED, FAILED]


async def test_the_day_an_ended_consent_was_first_seen_survives_a_restart(db_session: AsyncSession) -> None:
    """The lapse of a consent the bank ended is dated by the day it was first seen ended (#1972):
    a restart that forgot it dated it anew, and the disconnect went out again."""
    first, today, stored = today_local() - timedelta(days=3), today_local(), {"s-revoked"}

    assert await sync_history.first_seen_ended(db_session, ["s-revoked"], first, known=stored) == {"s-revoked": first}
    await db_session.commit()
    assert await sync_history.first_seen_ended(db_session, ["s-revoked"], today, known=stored) == {"s-revoked": first}
    assert await sync_history.first_seen_ended(db_session, [], today, known=stored) == {}
    assert await sync_history.first_seen_ended(db_session, ["s-revoked"], today, known=stored) == {
        "s-revoked": first
    }, "a round that could not read the status keeps the day"
    assert await sync_history.first_seen_ended(db_session, [], today, known=set()) == {}
    assert await sync_history.first_seen_ended(db_session, ["s-revoked"], today, known=stored) == {
        "s-revoked": today
    }, "a session linked again and ended again is a new event"


async def test_the_ended_day_outlives_a_live_account_that_fails_and_the_disconnect_goes_once(
    db_session: AsyncSession, sent: _Sent
) -> None:
    """The day was only flushed, and the rollback after the live account that failed took it back:
    the next day's round, after a restart, dated the lapse anew and sent the disconnect again."""
    until = today_local() + timedelta(days=60)
    sessions = [
        _session("s-live", until),
        {**_session("s-ended", until), "accounts": [{**CHECKING, "uid": "acc-ended"}]},
    ]
    first = today_local()

    for day in (first, first + timedelta(days=1)):
        _restart()
        await _round(db_session, sessions, failing=True, ended=frozenset({"s-ended"}), day=day)
        stored = (
            await db_session.execute(select(AppSetting.value).where(AppSetting.key == sync_history.ENDED_KEY))
        ).scalar_one_or_none()
        assert stored == json.dumps({"s-ended": first.isoformat()}), (day, stored)

    assert sent.channels.count(FAILED) == 1, sent.channels
    assert sent.channels.count(DISCONNECTED) == 1, sent.channels


async def test_a_lapsed_note_and_an_ended_day_outlive_the_first_live_account_failing(
    db_session: AsyncSession, sent: _Sent
) -> None:
    """#2101: both are written before the live accounts are asked, and the first of them failing
    rolls back its own work only. The note is process memory; the day is committed (#1973)."""
    today = today_local()
    lapsed = {**CHECKING, "uid": "acc-lapsed", "id": "acc-lapsed", "account_id": {"iban": "NL01BANK0000000003"}}
    db_session.add(Account(id="acc-lapsed", name="Spaarrekening", iban="NL01BANK0000000003", balance=0.0))
    await db_session.commit()
    sessions = [
        _session("s-live", today + timedelta(days=60)),
        {**_session("s-lapsed", today - timedelta(days=2)), "accounts": [lapsed]},
        {**_session("s-ended", today + timedelta(days=60)), "accounts": [{**CHECKING, "uid": "acc-ended"}]},
    ]

    await _round(db_session, sessions, failing=True, ended=frozenset({"s-ended"}))

    errors = sync_service.get_sync_status().account_errors
    assert errors.get(CHECKING["uid"], "").startswith("provider_error:"), errors
    assert errors.get("acc-lapsed", "").startswith("session_expired: consent for Testbank lapsed on"), errors
    db_session.expire_all()
    stored = (
        await db_session.execute(select(AppSetting.value).where(AppSetting.key == sync_history.ENDED_KEY))
    ).scalar_one_or_none()
    assert stored == json.dumps({"s-ended": today.isoformat()}), stored


async def test_a_lost_store_is_no_crash(db_session: AsyncSession, sent: _Sent) -> None:
    db_session.add(AppSetting(key="sync.notices_sent", value="not json"))
    await db_session.commit()
    await sync_history.announce_failed_round(db_session, "Enable Banking")
    assert sent.channels == [FAILED]
    await db_session.execute(delete(AppSetting))
    await db_session.commit()


async def test_the_simplefin_round_says_sync_failed_once_while_the_same_account_fails(
    db_session: AsyncSession, client: Any, own_session: None, sent: _Sent, monkeypatch: pytest.MonkeyPatch
) -> None:
    install(monkeypatch, _bridge())
    await _connect(client)
    card = simplefin_sync.local_account_id(CARD)
    reconcile = simplefin_sync.reconcile_sync_arrivals

    async def fails_for_the_card(session: AsyncSession, account_id: str, *args: Any, **kwargs: Any) -> Any:
        if account_id == card:
            raise RuntimeError("the card's write broke")
        return await reconcile(session, account_id, *args, **kwargs)

    monkeypatch.setattr(simplefin_sync, "reconcile_sync_arrivals", fails_for_the_card)
    for _ in range(2):
        assert (await client.post("/api/v1/simplefin/sync")).status_code == 202

    assert sent.channels.count(FAILED) == 1, sent.channels
    assert sent.pushes.count(FAILED) == 1, sent.pushes
