"""SimpleFIN Bridge through the whole app, against a bridge on a fake wire (#1795).

The issue's acceptance, as the reader's clicks make it: paste a setup token (`POST /simplefin/
connect`), let the first sync run, press "Sync now" (`POST /simplefin/sync`). Then, in the ledger:

- the accounts land with their balances, the balance's own day as its anchor, the currency per
  account and a kind; the transactions land, a pending one as pending, and the history is read
  back in 90-day windows until the bank has nothing older;
- a booking a statement already brought is marked as that row's duplicate, not counted twice;
- a payment between two SimpleFIN accounts, which carry no IBAN, is a transfer;
- a 403 at the claim says the token may have leaked; a 403 at `/accounts` stops the syncing, says
  why, and no request follows;
- the access URL, its password and the setup token appear in no log line and no response;
- the sync holds the one sync slot, stays within SimpleFIN's request budget, and has no route in
  the demo.

Nothing reaches a network: `tests/simplefin_bridge.py`.
"""
from __future__ import annotations

import json
import logging
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import local_date_of, today_local
from app.models.account import Account
from app.models.activity_event import ActivityEvent
from app.models.app_setting import AppSetting
from app.models.transaction import Transaction
from app.services import simplefin, simplefin_sync, sync_service
from app.services.same_booking import mark_probable_duplicates
from app.services.simplefin import SimpleFinError
from app.services.simplefin_sync import ACCESS_KEY, STATE_KEY, WINDOW_DAYS, local_account_id
from tests.simplefin_bridge import (
    ACCESS_URL,
    CLAIM_TOKEN,
    HOST,
    PASSWORD,
    SECRETS,
    SETUP_TOKEN,
    FakeBridge,
    epoch,
    install,
)

NOW = datetime.now(tz=UTC)
CHK, CARD, SAV = "ACT-chk-7781", "ACT-card-4410", "ACT-sav-0903"
BALANCE_DATE = NOW - timedelta(days=1)


def _ago(days: float) -> int:
    return epoch(NOW - timedelta(days=days))


def _row(txn_id: str, amount: str, days: float, description: str, **extra: Any) -> dict[str, Any]:
    return {"id": txn_id, "posted": _ago(days), "amount": amount, "description": description, **extra}


def _bridge() -> FakeBridge:
    return FakeBridge(
        connections=[
            {"conn_id": "CON-chase", "name": "Chase Bank", "org_id": "chase", "org_url": "https://www.chase.com",
             "sfin_url": "https://bridge.test/simplefin"},
            {"conn_id": "CON-ally", "name": "Ally Bank", "org_id": "ally", "sfin_url": "https://bridge.test/simplefin"},
        ],
        accounts=[
            {
                "id": CHK, "name": "TOTAL CHECKING", "conn_id": "CON-chase", "currency": "USD",
                "balance": "2500.10", "available-balance": "2480.00", "balance-date": epoch(BALANCE_DATE),
                "transactions": [
                    _row("T-salary", "3141.59", 10, "PAYROLL ACME CORP"),
                    _row("T-groceries", "-54.20", 3, "WHOLE FOODS MKT #10234", payee="Whole Foods"),
                    _row("T-cardpay", "-512.34", 6, "CHASE CREDIT CRD AUTOPAY"),
                    {"id": "T-coffee-pending", "posted": 0, "transacted_at": _ago(1), "amount": "-18.75",
                     "description": "STARBUCKS STORE 1234", "pending": True},
                    _row("T-rent-old", "-1200.00", 150, "RENT PAYMENT OAK PROPERTIES"),
                ],
            },
            {
                "id": CARD, "name": "Freedom Unlimited credit card", "conn_id": "CON-chase",
                "currency": "USD", "balance": "-812.40", "balance-date": epoch(BALANCE_DATE),
                "transactions": [
                    _row("T-card-got", "512.34", 5, "AUTOMATIC PAYMENT - THANK YOU"),
                    _row("T-amazon", "-63.10", 8, "AMAZON.COM*2K4"),
                ],
            },
            {
                "id": SAV, "name": "Online Savings", "conn_id": "CON-ally", "currency": "USD",
                "balance": "10000.00", "balance-date": epoch(BALANCE_DATE),
                "transactions": [_row("T-interest", "4.11", 20, "INTEREST PAID")],
            },
        ],
    )


@pytest.fixture
def bridge(monkeypatch: pytest.MonkeyPatch) -> FakeBridge:
    fake = _bridge()
    install(monkeypatch, fake)
    sync_service._last_sync_at = None
    sync_service._last_error = None
    return fake


async def _connect(client: AsyncClient) -> dict[str, Any]:
    response = await client.post("/api/v1/simplefin/connect", json={"setup_token": SETUP_TOKEN})
    assert response.status_code == 201, response.text
    return response.json()


async def _txn(db: AsyncSession, sfin_id: str) -> Transaction:
    row = await db.get(Transaction, f"sfin_{sfin_id}")
    assert row is not None, sfin_id
    await db.refresh(row)
    return row


async def test_a_mocked_bridge_lands_accounts_transactions_and_balances(
    db_session: AsyncSession, client: AsyncClient, own_session: None, bridge: FakeBridge
) -> None:
    before = datetime.now(tz=UTC)
    await _connect(client)
    after = datetime.now(tz=UTC)

    accounts = {
        account.id: account
        for account in (await db_session.execute(select(Account))).scalars()
    }
    assert set(accounts) == {local_account_id(CHK), local_account_id(CARD), local_account_id(SAV)}
    checking = accounts[local_account_id(CHK)]
    card = accounts[local_account_id(CARD)]
    savings = accounts[local_account_id(SAV)]
    # The UUID stands where an IBAN goes: the shape every screen prints as "no account number".
    assert checking.iban == checking.id
    assert checking.name == "TOTAL CHECKING" and checking.currency == "USD"
    assert checking.balance == pytest.approx(2500.10)
    assert checking.balance_source == "provider"
    assert checking.balance_as_of == local_date_of(BALANCE_DATE)
    assert card.balance == pytest.approx(-812.40)
    assert (checking.manual_account_kind, checking.account_kind_source) == ("checking", "name")
    assert card.manual_account_kind == "card"
    assert savings.manual_account_kind == "savings"
    assert checking.last_synced is not None and not checking.is_manual

    salary = await _txn(db_session, "T-salary")
    assert salary.account_id == checking.id
    assert salary.amount == pytest.approx(3141.59) and salary.currency == "USD"
    assert salary.booking_date == local_date_of(NOW - timedelta(days=10))
    groceries = await _txn(db_session, "T-groceries")
    assert groceries.amount == pytest.approx(-54.20)
    assert groceries.counterparty_name == "Whole Foods"
    pending = await _txn(db_session, "T-coffee-pending")
    assert pending.raw_payload["status"] == "PDNG"
    assert pending.booking_date == local_date_of(NOW - timedelta(days=1))
    # Read from the second window back: the history reaches past the first ninety days.
    rent = await _txn(db_session, "T-rent-old")
    assert rent.booking_date == local_date_of(NOW - timedelta(days=150))

    # The first window ends a day ahead and starts 89 days back; each older one is ninety days
    # and ends where the newer one started; the third and the four after it are empty, five in a
    # row, so the history is complete (#2754).
    first, second, third, *rest = bridge.account_requests
    assert len(rest) == simplefin_sync.EMPTY_WINDOWS_TO_STOP - 1
    first_start, first_end = int(first["start-date"][0]), int(first["end-date"][0])
    assert first_end - first_start == 90 * 86400
    # Against the clock of the round itself, not of the module's import: a long suite runs this
    # minutes after `NOW` was taken.
    assert epoch(before + timedelta(days=1)) - 120 <= first_end <= epoch(after + timedelta(days=1)) + 120
    assert int(second["end-date"][0]) == first_start
    assert int(second["end-date"][0]) - int(second["start-date"][0]) == 90 * 86400
    assert int(third["end-date"][0]) == int(second["start-date"][0])
    assert all(params["version"] == ["2"] and params["pending"] == ["1"] for params in bridge.account_requests)

    status = (await client.get("/api/v1/simplefin/status")).json()
    assert status["connected"] is True and status["revoked"] is False
    assert status["history_complete"] is True
    assert status["requests_last_day"] == 8  # the claim, the recent window, the rent's and five empty ones
    assert [institution["name"] for institution in status["institutions"]] == ["Ally Bank", "Chase Bank"]
    chase = status["institutions"][1]
    assert sorted(account["name"] for account in chase["accounts"]) == [
        "Freedom Unlimited credit card",
        "TOTAL CHECKING",
    ]
    sync_status = (await client.get("/api/v1/sync/status")).json()
    assert sync_status["is_syncing"] is False
    assert sync_status["accounts_synced"] == 3
    assert sync_status["last_success_at"] is not None


async def test_a_transfer_between_two_simplefin_accounts_is_a_transfer(
    db_session: AsyncSession, client: AsyncClient, own_session: None, bridge: FakeBridge
) -> None:
    await _connect(client)

    paid = await _txn(db_session, "T-cardpay")
    received = await _txn(db_session, "T-card-got")
    assert paid.is_internal_transfer and received.is_internal_transfer
    assert paid.matched_transfer_id == received.id
    assert received.matched_transfer_id == paid.id
    # Spending stays spending.
    assert not (await _txn(db_session, "T-amazon")).is_internal_transfer


async def test_a_booking_a_statement_brought_is_its_duplicate_both_ways(
    db_session: AsyncSession, client: AsyncClient, own_session: None, bridge: FakeBridge
) -> None:
    await _connect(client)
    checking = local_account_id(CHK)
    deli_day = today_local() - timedelta(days=1)
    # The statement arrived first: its line is on the account before the bank lists the booking.
    db_session.add(
        Transaction(
            id="imp_stmt_deli", account_id=checking, booking_date=deli_day, value_date=deli_day,
            amount=-42.0, currency="USD", counterparty_name="CORNER DELI NYC",
            description="CORNER DELI NYC", is_manual_override=False, is_internal_transfer=False,
        )
    )
    await db_session.commit()
    bridge.accounts[0]["transactions"].append(_row("T-deli", "-42.00", 1, "CORNER DELI NYC"))
    # The pending coffee is booked under a new id, with the tip on it.
    bridge.accounts[0]["transactions"][3] = _row("T-coffee", "-21.00", 0.1, "STARBUCKS STORE 1234")

    response = await client.post("/api/v1/simplefin/sync")
    assert response.status_code == 202, response.text

    deli = await _txn(db_session, "T-deli")
    assert deli.duplicate_of_id == "imp_stmt_deli"
    assert (await client.get("/api/v1/sync/status")).json()["marked_duplicate"] == 1
    # The pending row stands behind the booking that replaced it.
    assert (await _txn(db_session, "T-coffee-pending")).duplicate_of_id == f"sfin_{'T-coffee'}"
    # The second run asks from its last end minus about five days, and reads no more history.
    latest = bridge.account_requests[-1]
    assert len(bridge.account_requests) == 8
    state = json.loads((await db_session.get(AppSetting, STATE_KEY)).value)  # type: ignore[union-attr]  # stored by the sync above
    until = datetime.fromisoformat(state["synced_until"])
    assert int(latest["start-date"][0]) <= epoch(until - timedelta(days=4))

    # And the other door: a statement line imported after the sync brought the booking.
    groceries_day = local_date_of(NOW - timedelta(days=3))
    imported = Transaction(
        id="imp_stmt_groceries", account_id=checking, booking_date=groceries_day, value_date=groceries_day,
        amount=-54.20, currency="USD", counterparty_name="WHOLE FOODS MKT #10234",
        description="WHOLE FOODS MKT #10234", is_manual_override=False, is_internal_transfer=False,
    )
    db_session.add(imported)
    await db_session.flush()
    marks = await mark_probable_duplicates(db_session, checking, [imported])
    assert marks == {"imp_stmt_groceries": "sfin_T-groceries"}


async def test_a_claim_refused_with_403_says_the_token_may_have_leaked(
    db_session: AsyncSession, client: AsyncClient, own_session: None, bridge: FakeBridge
) -> None:
    bridge.claimed.add(CLAIM_TOKEN)
    response = await client.post("/api/v1/simplefin/connect", json={"setup_token": SETUP_TOKEN})
    assert response.status_code == 400
    detail = response.json()["detail"]
    assert detail["code"] == "simplefin.token_claimed"
    assert "may have leaked" in detail["message"]
    assert await db_session.get(AppSetting, ACCESS_KEY) is None


async def test_a_403_at_accounts_stops_the_syncing_and_says_why(
    db_session: AsyncSession, client: AsyncClient, own_session: None, bridge: FakeBridge
) -> None:
    await _connect(client)
    asked = len(bridge.requests)
    bridge.revoked = True

    assert (await client.post("/api/v1/simplefin/sync")).status_code == 202
    assert len(bridge.requests) == asked + 1

    status = (await client.get("/api/v1/simplefin/status")).json()
    assert status["revoked"] is True
    assert "revoked or disabled" in status["revoked_message"]
    assert status["next_sync_at"] is None
    failure = (
        await db_session.execute(
            select(ActivityEvent).where(ActivityEvent.event == "sync.failed").order_by(ActivityEvent.id.desc())
        )
    ).scalars().first()
    assert failure is not None and "revoked" in failure.detail_json["error"]
    assert not await simplefin_sync.is_active(db_session)

    # Stopped: the next press is refused with the same sentence, and nothing is asked.
    again = await client.post("/api/v1/simplefin/sync")
    assert again.status_code == 409
    assert again.json()["detail"]["code"] == "simplefin.access_revoked"
    assert len(bridge.requests) == asked + 1


async def test_the_access_url_reaches_no_log_line_and_no_response(
    db_session: AsyncSession,
    client: AsyncClient,
    own_session: None,
    bridge: FakeBridge,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    bridge.errlist.append({"code": "con.auth", "msg": "Login failed at https://joe:hunter2@bank.test/login",
                           "conn_id": "CON-chase"})
    answers = [json.dumps(await _connect(client))]
    answers.append((await client.post("/api/v1/simplefin/sync")).text)
    answers.append((await client.get("/api/v1/simplefin/status")).text)
    answers.append((await client.get("/api/v1/sync/status")).text)
    answers.append((await client.get("/api/v1/accounts")).text)
    bridge.revoked = True
    answers.append((await client.post("/api/v1/simplefin/sync")).text)
    answers.append((await client.get("/api/v1/simplefin/status")).text)
    answers.append((await client.delete("/api/v1/simplefin")).text)

    stored = await db_session.get(AppSetting, ACCESS_KEY)
    assert stored is None  # forgotten on disconnect
    logged = "\n".join(
        f"{record.getMessage()} {record.exc_text or ''}" for record in caplog.records
    )
    for secret in (*SECRETS, "hunter2"):
        assert secret not in logged, secret
        for answer in answers:
            assert secret not in answer, secret
    # The bridge's own error list reached the reader, cleaned.
    assert "Login failed at" in answers[2]


async def test_the_access_is_stored_encrypted(
    db_session: AsyncSession, client: AsyncClient, own_session: None, bridge: FakeBridge
) -> None:
    await _connect(client)
    stored = await db_session.get(AppSetting, ACCESS_KEY)
    assert stored is not None
    assert PASSWORD not in stored.value and HOST not in stored.value
    state = (await db_session.get(AppSetting, STATE_KEY)).value  # type: ignore[union-attr]  # written by the connect above
    for secret in SECRETS:
        assert secret not in state


async def test_a_sync_holds_the_one_sync_slot(
    db_session: AsyncSession, client: AsyncClient, own_session: None, bridge: FakeBridge
) -> None:
    await _connect(client)
    seen: list[bool] = []

    def watching(request: Any) -> Any:
        seen.append(sync_service.get_sync_status().is_syncing)
        # The bridge's own answer: `handle` calls `answer` while one is set, so it is off for the call.
        bridge.answer = None
        try:
            return bridge.handle(request)
        finally:
            bridge.answer = watching

    bridge.answer = watching
    asked = len(bridge.account_requests)
    assert (await client.post("/api/v1/simplefin/sync")).status_code == 202
    assert seen and all(seen)
    # The round reached the bridge's own answer and ended clean, not on an error of the watcher's.
    assert len(bridge.account_requests) == asked + 1
    assert (await client.get("/api/v1/simplefin/status")).json()["last_error"] is None

    assert await sync_service.reserve_sync_run()
    try:
        busy = await client.post("/api/v1/simplefin/sync")
        assert busy.status_code == 409
        assert busy.json()["detail"]["code"] == "simplefin.busy"
        # And an Enable Banking sync waits for the same slot.
        assert (await client.post("/api/v1/sync/trigger")).status_code == 409
    finally:
        async with sync_service._sync_state_lock:
            sync_service._is_syncing = False


async def test_a_spent_budget_starts_no_sync(
    db_session: AsyncSession, client: AsyncClient, own_session: None, bridge: FakeBridge
) -> None:
    await _connect(client)
    asked = len(bridge.requests)
    row = await db_session.get(AppSetting, STATE_KEY)
    assert row is not None
    state = json.loads(row.value)
    state["requests"] = [
        (NOW - timedelta(minutes=minutes)).isoformat() for minutes in range(simplefin_sync.DAILY_REQUEST_BUDGET)
    ]
    row.value = json.dumps(state)
    await db_session.commit()

    response = await client.post("/api/v1/simplefin/sync")
    assert response.status_code == 429
    assert response.json()["detail"]["code"] == "simplefin.budget_spent"
    assert len(bridge.requests) == asked


async def test_one_connection_per_installation(
    db_session: AsyncSession, client: AsyncClient, own_session: None, bridge: FakeBridge
) -> None:
    await _connect(client)
    again = await client.post("/api/v1/simplefin/connect", json={"setup_token": SETUP_TOKEN})
    assert again.status_code == 409
    assert again.json()["detail"]["code"] == "simplefin.already_connected"


async def test_disconnect_forgets_the_access_and_keeps_the_accounts(
    db_session: AsyncSession, client: AsyncClient, own_session: None, bridge: FakeBridge
) -> None:
    await _connect(client)
    response = await client.delete("/api/v1/simplefin")
    assert response.status_code == 200
    assert "Revoke the access at SimpleFIN Bridge" in response.json()["message"]
    assert await db_session.get(AppSetting, ACCESS_KEY) is None
    assert await db_session.get(AppSetting, STATE_KEY) is None
    assert await db_session.get(Account, local_account_id(CHK)) is not None
    assert (await client.get("/api/v1/simplefin/status")).json()["connected"] is False
    assert (await client.delete("/api/v1/simplefin")).status_code == 404
    assert (await client.post("/api/v1/simplefin/sync")).status_code == 404


async def test_the_scheduled_job_is_armed_by_a_connection_it_can_use(
    db_session: AsyncSession, client: AsyncClient, own_session: None, bridge: FakeBridge
) -> None:
    from app.main import _JOB_PREREQUISITE, job_prerequisites

    assert _JOB_PREREQUISITE["simplefin_sync"] == "simplefin_connected"
    assert (await job_prerequisites())["simplefin_connected"] is False
    await _connect(client)
    assert (await job_prerequisites())["simplefin_connected"] is True
    bridge.revoked = True
    await client.post("/api/v1/simplefin/sync")
    assert (await job_prerequisites())["simplefin_connected"] is False


async def test_the_scheduled_run_writes_the_same_ledger_row(
    db_session: AsyncSession, client: AsyncClient, own_session: None, bridge: FakeBridge
) -> None:
    from app.main import _scheduled_simplefin_sync

    # Nothing connected: the job does nothing and writes nothing.
    await _scheduled_simplefin_sync()
    assert bridge.requests == []
    await _connect(client)
    await _scheduled_simplefin_sync()
    rows = (
        await db_session.execute(select(ActivityEvent).where(ActivityEvent.event == "sync.ran"))
    ).scalars().all()
    assert [row.detail_json["scheduled"] for row in rows] == [False, True]


async def test_the_demo_has_no_simplefin_route(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch, bridge: FakeBridge
) -> None:
    from app.api.v1.endpoints import simplefin as simplefin_endpoint

    monkeypatch.setattr(simplefin_endpoint, "_is_demo_subprocess", lambda: True)
    assert (await client.get("/api/v1/simplefin/status")).status_code == 404
    connect = await client.post("/api/v1/simplefin/connect", json={"setup_token": SETUP_TOKEN})
    assert connect.status_code == 404
    assert bridge.requests == []


def test_the_scheduled_job_is_not_registered_in_the_demo() -> None:
    """Read off the lifespan as `test_the_demo_talks_to_no_one.py` reads the other jobs: the
    SimpleFIN job is added under the same predicate as the Enable Banking sync (#1117)."""
    import inspect

    from app import main

    source = inspect.getsource(main)
    lifespan = source[source.index("async def lifespan("):]
    at = lifespan.index('id="simplefin_sync"')
    guard = lifespan.rfind("if _bank_jobs:", 0, at)
    assert guard != -1
    assert lifespan.rfind("scheduler.add_job(", 0, at) > guard
    assert "_bank_jobs = not _is_demo_subprocess()" in lifespan[:guard]


async def test_the_one_sync_button_runs_simplefin_when_it_is_the_bank_connection(
    db_session: AsyncSession, client: AsyncClient, own_session: None, bridge: FakeBridge
) -> None:
    """The header's "Sync now" (`POST /sync/trigger`) on an install with no Enable Banking session:
    it runs the SimpleFIN round in the slot it reserved, where it used to run a round that could
    only fail with "No Enable Banking sessions found"."""
    from app.api.v1.endpoints import sync as sync_endpoint

    await _connect(client)
    asked = len(bridge.account_requests)
    sync_endpoint._trigger_history.clear()

    assert (await client.post("/api/v1/sync/trigger")).status_code == 202

    assert len(bridge.account_requests) == asked + 1
    status = (await client.get("/api/v1/sync/status")).json()
    assert status["is_syncing"] is False and status["last_error"] is None
    events = (await db_session.execute(select(ActivityEvent.event))).scalars().all()
    assert "sync.failed" not in events


async def test_the_sync_button_runs_simplefin_alone_without_an_enable_banking_app_id(
    db_session: AsyncSession,
    client: AsyncClient,
    own_session: None,
    bridge: FakeBridge,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No app id (#2251), an Enable Banking session left over, and SimpleFIN connected: the button
    runs the SimpleFIN round and no Enable Banking round, so nothing fails on the missing id."""
    from app.api.v1.endpoints import sync as sync_endpoint
    from app.core.config import get_settings
    from app.models.enable_banking_session import EnableBankingSession

    await _connect(client)
    db_session.add(
        EnableBankingSession(session_id="sess-left-over", aspsp_name="Test Bank", authorized=True)
    )
    await db_session.commit()
    monkeypatch.setattr(get_settings(), "ENABLE_BANKING_APP_ID", "")

    async def no_enable_banking_round(*_args: Any, **_kwargs: Any) -> None:
        raise AssertionError("an Enable Banking round ran without an app id")

    monkeypatch.setattr(sync_service, "sync_all_accounts", no_enable_banking_round)
    asked = len(bridge.account_requests)
    sync_endpoint._trigger_history.clear()

    assert (await client.post("/api/v1/sync/trigger")).status_code == 202

    assert len(bridge.account_requests) == asked + 1
    events = (await db_session.execute(select(ActivityEvent.event))).scalars().all()
    assert "sync.failed" not in events


async def test_simplefin_accounts_are_no_lost_bank_consent(
    db_session: AsyncSession, client: AsyncClient, own_session: None, bridge: FakeBridge
) -> None:
    """The bank-sessions list names an account no consent covers as one to link again; an account
    SimpleFIN syncs is covered, until SimpleFIN is disconnected."""
    await _connect(client)
    listed = (await client.get("/api/v1/sync/list-sessions")).json()
    assert listed["sessions"] == []

    await client.delete("/api/v1/simplefin")
    listed = (await client.get("/api/v1/sync/list-sessions")).json()
    assert {session["source"] for session in listed["sessions"]} == {"database_only"}
    assert len(listed["sessions"]) == 3


def test_the_schedule_runs_four_times_a_day_at_the_minute_chosen_once() -> None:
    """Every six hours from the chosen hour, at the chosen minute: 4 requests a day, well under
    SimpleFIN's 24, and not on the hour every other app asks at."""
    from app.core.timezone import local_tz
    from app.main import _simplefin_trigger

    trigger = _simplefin_trigger(3, 17)
    start = datetime(2026, 10, 1, 0, 0, tzinfo=local_tz())
    fires: list[datetime] = []
    previous = None
    moment = start
    while True:
        moment = trigger.get_next_fire_time(previous, moment)
        if moment is None or moment >= start + timedelta(days=1):
            break
        fires.append(moment)
        previous = moment
        moment = moment + timedelta(seconds=1)
    assert [(fire.hour, fire.minute) for fire in fires] == [(3, 17), (9, 17), (15, 17), (21, 17)]
    # A slot nobody stored falls back to a valid one rather than failing the start.
    assert simplefin_sync.schedule_slot({}) == (0, 0)
    assert simplefin_sync.schedule_slot({"hour": 9, "minute": 5}) == (0, 0)
    assert simplefin_sync.schedule_slot({"hour": 5, "minute": 59}) == (5, 59)


async def test_an_account_the_bridge_reports_incomplete_is_asked_about_again(
    db_session: AsyncSession, client: AsyncClient, own_session: None, bridge: FakeBridge
) -> None:
    """One request covers every account, so the next window starts where the last one ended only
    when every account came back in full: an `act.missingdata` keeps the old start."""
    await _connect(client)
    first_until = json.loads((await db_session.get(AppSetting, STATE_KEY)).value)["synced_until"]  # type: ignore[union-attr]  # stored by the first sync
    bridge.errlist.append({"code": "act.missingdata", "msg": "Incomplete listing", "account_id": CHK})

    assert (await client.post("/api/v1/simplefin/sync")).status_code == 202

    await db_session.refresh(await db_session.get(AppSetting, STATE_KEY))  # type: ignore[arg-type]  # stored above
    state = json.loads((await db_session.get(AppSetting, STATE_KEY)).value)  # type: ignore[union-attr]  # stored above
    assert state["synced_until"] == first_until
    status = (await client.get("/api/v1/sync/status")).json()
    assert status["account_errors"][local_account_id(CHK)].startswith("transactions_missing:")


# ── The access has a key of its own (#1998) ──────────────────────────────────────────────────────
# It was encrypted with `encrypt_secret`, under the TOTP secret's HKDF info, so the key that reads a
# second factor also read a bank secret. It has an info of its own now. An access stored before is
# read under the old one once, by the next sync, and stored again under its own.


async def test_the_access_is_stored_under_a_key_of_its_own(
    db_session: AsyncSession, client: AsyncClient, own_session: None, bridge: FakeBridge
) -> None:
    from app.core import security
    from app.core.config import get_settings

    await _connect(client)
    stored = await db_session.get(AppSetting, ACCESS_KEY)
    assert stored is not None
    with pytest.raises(ValueError):
        security.decrypt_secret(stored.value)
    own = security.derive_fernet(get_settings().SECRET_KEY, security.SIMPLEFIN_ACCESS_HKDF_INFO)
    assert own.decrypt(stored.value.encode()).decode() == ACCESS_URL


async def test_an_access_stored_under_the_totp_key_moves_to_its_own(
    db_session: AsyncSession, own_session: None, bridge: FakeBridge
) -> None:
    from app.core import security

    db_session.add(AppSetting(key=ACCESS_KEY, value=security.encrypt_secret(ACCESS_URL)))
    db_session.add(AppSetting(key=STATE_KEY, value=json.dumps({"connected_at": NOW.isoformat()})))
    await db_session.commit()

    await simplefin_sync.sync_simplefin(db_session)

    assert bridge.account_requests, "the access stored before was read"
    stored = await db_session.get(AppSetting, ACCESS_KEY)
    assert stored is not None
    await db_session.refresh(stored)
    with pytest.raises(ValueError):
        security.decrypt_secret(stored.value)
    assert await simplefin_sync._access_url(db_session) == ACCESS_URL


async def _state(db: AsyncSession) -> dict[str, Any]:
    db.expire_all()
    row = await db.get(AppSetting, STATE_KEY)
    assert row is not None
    return dict(json.loads(row.value))


async def test_one_account_that_fails_is_noted_and_asked_about_again(
    db_session: AsyncSession,
    client: AsyncClient,
    own_session: None,
    bridge: FakeBridge,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One request covers every account, and each is written on its own (#419): an account whose
    write fails rolls back its own rows only. The others land, the failed one carries a note, the
    round counts it as not synced, and the next window starts where this one did, so the failed
    account is asked about again from the same day (#2001)."""
    await _connect(client)
    first_until = (await _state(db_session))["synced_until"]
    card = local_account_id(CARD)
    reconcile = simplefin_sync.reconcile_sync_arrivals

    async def fails_for_the_card(session: AsyncSession, account_id: str, *args: Any, **kwargs: Any) -> Any:
        if account_id == card:
            raise RuntimeError("the card's write broke")
        return await reconcile(session, account_id, *args, **kwargs)

    monkeypatch.setattr(simplefin_sync, "reconcile_sync_arrivals", fails_for_the_card)
    bridge.accounts[0]["transactions"].append(_row("T-deli", "-42.00", 0.5, "CORNER DELI NYC"))
    bridge.accounts[1]["transactions"].append(_row("T-gas", "-38.00", 0.5, "SHELL OIL 5544"))

    assert (await client.post("/api/v1/simplefin/sync")).status_code == 202

    assert (await _txn(db_session, "T-deli")).account_id == local_account_id(CHK)
    assert await db_session.get(Transaction, "sfin_T-gas") is None
    status = (await client.get("/api/v1/sync/status")).json()
    assert status["accounts_synced"] == 2
    assert status["progress_message"] == "Sync complete with 1 error(s)"
    assert status["account_errors"][card] == "unexpected_error: RuntimeError"
    assert (await _state(db_session))["synced_until"] == first_until


async def test_a_general_bridge_error_keeps_the_window_where_it_was(
    db_session: AsyncSession, client: AsyncClient, own_session: None, bridge: FakeBridge
) -> None:
    """An `errlist` entry about no connection and no account may mean the answer left something
    out, and it names nobody to ask about again: the next window starts where this one did, as for
    an account the bridge reported incomplete, while the accounts themselves still land (#2001)."""
    await _connect(client)
    first_until = (await _state(db_session))["synced_until"]
    bridge.errlist.append({"code": "gen.auth", "msg": "Some institutions could not be reached"})
    bridge.accounts[0]["transactions"].append(_row("T-deli", "-42.00", 0.5, "CORNER DELI NYC"))

    assert (await client.post("/api/v1/simplefin/sync")).status_code == 202

    assert (await _txn(db_session, "T-deli")).account_id == local_account_id(CHK)
    assert (await client.get("/api/v1/sync/status")).json()["accounts_synced"] == 3
    assert (await _state(db_session))["synced_until"] == first_until
    errors = (await client.get("/api/v1/simplefin/status")).json()["errors"]
    assert [(entry["code"], entry["message"]) for entry in errors] == [
        ("gen.auth", "Some institutions could not be reached")
    ]


async def test_an_account_in_a_unit_that_is_no_currency_is_named_in_the_status(
    db_session: AsyncSession, client: AsyncClient, own_session: None, bridge: FakeBridge
) -> None:
    """A bridge may state an account's currency by URL: points, miles, a unit of its own. Balance
    holds no such money and skips the account, and the reader reads which one in the status's
    error list rather than in a log line nobody sees (#2001). It holds no window back: no later
    sync will write it either."""
    bridge.accounts.append(
        {
            "id": "ACT-points-1", "name": "Ultimate Rewards points", "conn_id": "CON-chase",
            "currency": "https://bridge.test/currencies/points.json", "balance": "18250",
            "balance-date": epoch(BALANCE_DATE), "transactions": [_row("T-points", "500", 2, "POINTS EARNED")],
        }
    )
    await _connect(client)

    assert await db_session.get(Account, local_account_id("ACT-points-1")) is None
    assert await db_session.get(Transaction, "sfin_T-points") is None
    errors = (await client.get("/api/v1/simplefin/status")).json()["errors"]
    assert errors == [
        {
            "code": "simplefin.not_a_currency",
            "message": (
                "Ultimate Rewards points is not synced: its balance is in a unit that is no "
                "currency code, such as points, which Balance does not hold."
            ),
            "institution": "Chase Bank",
            "account_name": None,
        }
    ]
    first_until = (await _state(db_session))["synced_until"]
    assert (await client.post("/api/v1/simplefin/sync")).status_code == 202
    assert (await _state(db_session))["synced_until"] != first_until


async def test_a_history_window_that_fails_stays_noted_until_the_history_reads(
    db_session: AsyncSession,
    client: AsyncClient,
    own_session: None,
    bridge: FakeBridge,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The recent window read, an older one refused: the round writes what it read and the history
    continues on the next run. The refusal is the status's last error until a round reads the
    history again, where the end of the round used to wipe it (#2001)."""
    fetch = simplefin.fetch_accounts
    refused = SimpleFinError(simplefin.PROVIDER_ERROR, "SimpleFIN answered HTTP 500; the next sync tries again.")

    async def refuses_the_history(access_url: str, **window: Any) -> Any:
        if window["start"] < NOW - timedelta(days=WINDOW_DAYS):
            raise refused
        return await fetch(access_url, **window)

    monkeypatch.setattr(simplefin, "fetch_accounts", refuses_the_history)
    await _connect(client)

    assert (await _txn(db_session, "T-salary")).account_id == local_account_id(CHK)
    assert await db_session.get(Transaction, "sfin_T-rent-old") is None
    status = (await client.get("/api/v1/simplefin/status")).json()
    assert status["history_complete"] is False
    assert status["last_error"] == str(refused)

    monkeypatch.setattr(simplefin, "fetch_accounts", fetch)
    assert (await client.post("/api/v1/simplefin/sync")).status_code == 202
    assert (await _txn(db_session, "T-rent-old")).account_id == local_account_id(CHK)
    status = (await client.get("/api/v1/simplefin/status")).json()
    assert status["last_error"] is None


async def test_an_account_without_a_readable_balance_leaves_a_note(
    db_session: AsyncSession, client: AsyncClient, own_session: None, bridge: FakeBridge
) -> None:
    """A bridge that sends no figure it can read states no balance: the account keeps the last one
    with its day, as an Enable Banking account does, and the status says why (#1983) where it said
    nothing. The rows were read in full, so the next window still starts where this one ended."""
    await _connect(client)
    account = await db_session.get(Account, local_account_id(CHK))
    assert account is not None
    kept = (account.balance, account.balance_as_of)
    first_until = (await _state(db_session))["synced_until"]
    bridge.accounts[0]["balance"] = "n/a"

    assert (await client.post("/api/v1/simplefin/sync")).status_code == 202

    await db_session.refresh(account)
    assert (account.balance, account.balance_as_of) == kept
    note = (await client.get("/api/v1/sync/status")).json()["account_errors"][local_account_id(CHK)]
    assert note.startswith("balance_unavailable: no readable amount in the answer at "), note
    assert (await _state(db_session))["synced_until"] != first_until


# ── A connection that fails with its accounts left out (#2273) ───────────────────────────────────
# A `con.*` error may come back with none of that connection's accounts in the answer. Nothing then
# held the window: its error named no account the round listed, so the next window started at this
# round's end, the connection's accounts dropped out of the ones the sync names, and over an outage
# longer than the overlap the bookings of the days between never reached the ledger.


async def test_a_connection_that_fails_without_its_accounts_keeps_the_window_and_its_accounts(
    db_session: AsyncSession, client: AsyncClient, own_session: None, bridge: FakeBridge
) -> None:
    await _connect(client)
    savings = local_account_id(SAV)
    assert savings in await simplefin_sync.account_ids(db_session)
    # The last round that read everything ended ten days ago: more than the five days of overlap.
    row = await db_session.get(AppSetting, STATE_KEY)
    assert row is not None
    state = json.loads(row.value)
    last_good = (NOW - timedelta(days=10)).isoformat()
    state["synced_until"] = last_good
    row.value = json.dumps(state)
    await db_session.commit()
    ally = bridge.accounts.pop(2)
    assert ally["conn_id"] == "CON-ally"
    bridge.errlist.append({"code": "con.auth", "msg": "Sign in again", "conn_id": "CON-ally"})
    bridge.accounts[0]["transactions"].append(_row("T-deli", "-42.00", 0.5, "CORNER DELI NYC"))

    assert (await client.post("/api/v1/simplefin/sync")).status_code == 202

    assert (await _txn(db_session, "T-deli")).account_id == local_account_id(CHK), "the others land"
    assert (await _state(db_session))["synced_until"] == last_good, "the window starts where it did"
    assert savings in await simplefin_sync.account_ids(db_session), "still an account the sync names"
    status = (await client.get("/api/v1/simplefin/status")).json()
    assert [(entry["code"], entry["institution"]) for entry in status["errors"]] == [("con.auth", "Ally Bank")]
    assert "Ally Bank" in [institution["name"] for institution in status["institutions"]]
    notes = (await client.get("/api/v1/sync/status")).json()["account_errors"]
    assert notes[savings].startswith("session_expired: SimpleFIN (Ally Bank): Sign in again"), notes

    # The bank answers again, with a booking of eight days ago, inside the outage: it lands.
    bridge.errlist.clear()
    ally["transactions"].append(_row("T-transfer-in", "700.00", 8, "TRANSFER FROM CHECKING"))
    bridge.accounts.append(ally)
    assert (await client.post("/api/v1/simplefin/sync")).status_code == 202
    assert (await _txn(db_session, "T-transfer-in")).account_id == savings
    assert (await _state(db_session))["synced_until"] != last_good


# ── A posted stamp at midnight UTC is a date (#2273) ─────────────────────────────────────────────
# A bridge that knows only a booking's date sends it as a moment, at 00:00 UTC. Read on an American
# clock that moment is still the evening before, so a booking dated the 1st landed in the previous
# month. A stamp exactly at midnight UTC is read as the date it names; any other moment stays the
# local day it fell on. East of UTC the two readings are the same day.


@pytest.mark.parametrize(
    ("zone", "stamp", "day"),
    [
        ("America/New_York", datetime(2026, 10, 1, 0, 0, tzinfo=UTC), "2026-10-01"),
        ("Pacific/Honolulu", datetime(2026, 10, 1, 0, 0, tzinfo=UTC), "2026-10-01"),
        ("Europe/Amsterdam", datetime(2026, 10, 1, 0, 0, tzinfo=UTC), "2026-10-01"),
        # A moment with a time is the local day it fell on: 22:00 on the 30th in New York.
        ("America/New_York", datetime(2026, 10, 1, 2, 0, tzinfo=UTC), "2026-09-30"),
        ("Europe/Amsterdam", datetime(2026, 9, 30, 23, 0, tzinfo=UTC), "2026-10-01"),
    ],
)
def test_a_posted_stamp_at_midnight_utc_is_the_date_it_names(zone: str, stamp: datetime, day: str) -> None:
    from app.core.config import apply_db_overrides

    apply_db_overrides({"INSTALLATION_TIMEZONE": zone})
    try:
        booked = simplefin_sync._raw_transaction(
            {"id": "T-1st", "posted": epoch(stamp), "transacted_at": epoch(stamp), "amount": "-10.00"},
            "USD",
        )
    finally:
        apply_db_overrides({})
    assert (booked["booking_date"], booked["value_date"], booked["transaction_date"]) == (day, day, day)


# ── A quiet quarter does not end the history (#2754) ──────────────────────────────────────────────
# The history used to count as read at the first older window that came back empty, and nothing
# reset it, so a quarter without a booking hid every booking before it. It ends now at five empty
# windows in a row (`EMPTY_WINDOWS_TO_STOP`, more than a year), or at the history setting's floor.
# The windows, in days back at the sync: the recent one to 89, then w1 to 179, w2 to 269, w3 to 359,
# w4 to 449, w5 to 539, w6 to 629, w7 to 719, w8 to 809, w9 to 899. The bridge's rent is in w1.


def _history_requests(bridge: FakeBridge) -> list[tuple[int, int]]:
    return [(int(params["start-date"][0]), int(params["end-date"][0])) for params in bridge.account_requests]


async def test_a_quiet_quarter_does_not_hide_the_bookings_before_it(
    db_session: AsyncSession, client: AsyncClient, own_session: None, bridge: FakeBridge
) -> None:
    # Full, empty, full: w2 holds no booking, w3 does.
    bridge.accounts[0]["transactions"].append(_row("T-before-quiet", "-75.00", 300, "WATER UTILITY"))

    await _connect(client)

    assert (await _txn(db_session, "T-before-quiet")).booking_date == local_date_of(NOW - timedelta(days=300))
    windows = _history_requests(bridge)
    # The recent window, w1 to w3, then the five empty ones that end it: each ends where the newer began.
    assert len(windows) == 1 + 3 + simplefin_sync.EMPTY_WINDOWS_TO_STOP
    assert all(older[1] == newer[0] for newer, older in zip(windows, windows[1:], strict=False))
    status = (await client.get("/api/v1/simplefin/status")).json()
    assert status["history_complete"] is True


async def test_five_empty_windows_in_a_row_end_the_history_counted_across_runs(
    db_session: AsyncSession, client: AsyncClient, own_session: None, bridge: FakeBridge
) -> None:
    # w2 and w3 empty, w4 full, then w5 to w8 empty: four in a row at the end of the first run.
    bridge.accounts[0]["transactions"].append(_row("T-after-two-quiet", "-75.00", 400, "WATER UTILITY"))

    await _connect(client)

    assert await db_session.get(Transaction, "sfin_T-after-two-quiet") is not None
    assert len(bridge.account_requests) == 1 + simplefin_sync.BACKFILL_WINDOWS_PER_RUN
    assert (await _state(db_session))["history_empty"] == 4
    assert (await client.get("/api/v1/simplefin/status")).json()["history_complete"] is False

    # The next run reads w9, the fifth empty window in a row, and the history is read.
    asked = len(bridge.account_requests)
    assert (await client.post("/api/v1/simplefin/sync")).status_code == 202
    assert len(bridge.account_requests) == asked + 2
    assert (await client.get("/api/v1/simplefin/status")).json()["history_complete"] is True

    # And no run after it asks for history again.
    asked = len(bridge.account_requests)
    assert (await client.post("/api/v1/simplefin/sync")).status_code == 202
    assert len(bridge.account_requests) == asked + 1


async def test_the_history_setting_ends_the_history_after_a_quiet_quarter(
    db_session: AsyncSession,
    client: AsyncClient,
    own_session: None,
    bridge: FakeBridge,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """SimpleFIN documents no history limit of its own (it "varies for each institution"); the one
    limit Balance knows is the reader's history setting, and a window never reaches past it."""
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "TRANSACTION_HISTORY_MODE", "custom")
    monkeypatch.setattr(get_settings(), "TRANSACTION_HISTORY_DAYS", 320)
    bridge.accounts[0]["transactions"] += [
        _row("T-before-quiet", "-75.00", 300, "WATER UTILITY"),
        _row("T-past-the-setting", "-75.00", 340, "WATER UTILITY"),
    ]

    before = datetime.now(tz=UTC)
    await _connect(client)
    after = datetime.now(tz=UTC)

    assert await db_session.get(Transaction, "sfin_T-before-quiet") is not None
    assert await db_session.get(Transaction, "sfin_T-past-the-setting") is None
    windows = _history_requests(bridge)
    # The recent window, w1, w2 (empty) and w3 cut at the floor: no request past it. The floor is
    # against the clock of the round itself, not of the module's import (#2772): a long suite runs
    # this minutes after `NOW` was taken.
    assert len(windows) == 4
    floor = timedelta(days=320)
    assert epoch(before - floor) <= windows[-1][0] <= epoch(after - floor)
    assert (await client.get("/api/v1/simplefin/status")).json()["history_complete"] is True


async def test_a_history_ended_by_the_old_rule_is_read_on_once(
    db_session: AsyncSession, client: AsyncClient, own_session: None, bridge: FakeBridge
) -> None:
    """A state stored before #2754 says the history is read where one empty window ended it. The
    next run reads on from there, once, under the new rule."""
    await _connect(client)
    w2_start = _history_requests(bridge)[2][0]
    # What the old rule left: w2 came back empty, so the history was done from its start on.
    state = await _state(db_session)
    state.pop("history_empty", None)
    state.update(history_done=True, history_from=datetime.fromtimestamp(w2_start, tz=UTC).isoformat())
    row = await db_session.get(AppSetting, STATE_KEY)
    assert row is not None
    row.value = json.dumps(state)
    await db_session.commit()
    bridge.accounts[0]["transactions"].append(_row("T-before-quiet", "-75.00", 300, "WATER UTILITY"))

    asked = len(bridge.account_requests)
    assert (await client.post("/api/v1/simplefin/sync")).status_code == 202

    assert await db_session.get(Transaction, "sfin_T-before-quiet") is not None
    # The recent window, w3 (full) and five empty ones; the first history window starts at w2's start.
    assert len(bridge.account_requests) == asked + 1 + 1 + simplefin_sync.EMPTY_WINDOWS_TO_STOP
    assert int(bridge.account_requests[asked + 1]["end-date"][0]) == w2_start
    assert (await client.get("/api/v1/simplefin/status")).json()["history_complete"] is True

    # Once: the run after it asks for the recent window only.
    asked = len(bridge.account_requests)
    assert (await client.post("/api/v1/simplefin/sync")).status_code == 202
    assert len(bridge.account_requests) == asked + 1


async def test_the_window_that_ended_an_old_history_counts_as_its_first_empty_one(
    db_session: AsyncSession, client: AsyncClient, own_session: None, bridge: FakeBridge
) -> None:
    """The old rule's last window was read and came back empty: four more empty ones end it."""
    await _connect(client)
    state = await _state(db_session)
    state.pop("history_empty", None)
    state.update(history_done=True, history_from=datetime.fromtimestamp(_history_requests(bridge)[2][0], tz=UTC).isoformat())
    row = await db_session.get(AppSetting, STATE_KEY)
    assert row is not None
    row.value = json.dumps(state)
    await db_session.commit()

    asked = len(bridge.account_requests)
    assert (await client.post("/api/v1/simplefin/sync")).status_code == 202

    # The recent window and four empty ones.
    assert len(bridge.account_requests) == asked + 1 + simplefin_sync.EMPTY_WINDOWS_TO_STOP - 1
    assert (await _state(db_session))["history_empty"] == simplefin_sync.EMPTY_WINDOWS_TO_STOP
    assert (await client.get("/api/v1/simplefin/status")).json()["history_complete"] is True


async def test_a_history_window_answered_with_an_error_is_no_empty_window(
    db_session: AsyncSession,
    client: AsyncClient,
    own_session: None,
    bridge: FakeBridge,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A bank that asks the reader to sign in again answers the older windows with an error and no
    account. Each counted as an empty window, so the first run ended the history and the rent of
    150 days ago was never asked about again (#2270). Now the window is not counted, the history
    stays where it was, and the run after the bank answers again reads it."""
    fetch = simplefin.fetch_accounts
    signing_in = simplefin.ErrorEntry(code="con.auth", message="Sign in again", conn_id="CON-chase")

    async def history_in_error(access_url: str, **window: Any) -> Any:
        answer = await fetch(access_url, **window)
        if window["start"] < NOW - timedelta(days=WINDOW_DAYS):
            return simplefin.AccountSet(accounts=[], connections=answer.connections, errors=[signing_in])
        return answer

    monkeypatch.setattr(simplefin, "fetch_accounts", history_in_error)
    await _connect(client)

    assert (await _txn(db_session, "T-salary")).account_id == local_account_id(CHK), "the recent window lands"
    assert len(bridge.account_requests) == 2, "one history window asked, then the run stops"
    state = await _state(db_session)
    assert state["history_empty"] == 0
    assert datetime.fromisoformat(state["history_from"]) >= NOW - timedelta(days=WINDOW_DAYS), "the history did not move"
    assert (await client.get("/api/v1/simplefin/status")).json()["history_complete"] is False

    # The next run in error asks again and still does not end the history.
    assert (await client.post("/api/v1/simplefin/sync")).status_code == 202
    assert len(bridge.account_requests) == 4
    assert (await client.get("/api/v1/simplefin/status")).json()["history_complete"] is False

    # The bank answers again: the history reads on and the old rent lands.
    monkeypatch.setattr(simplefin, "fetch_accounts", fetch)
    assert (await client.post("/api/v1/simplefin/sync")).status_code == 202
    assert (await _txn(db_session, "T-rent-old")).account_id == local_account_id(CHK)
