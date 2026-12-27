"""The activity log: one row per thing that happened, read with four filters, pruned past thirty days.

The owner's ruling of 19 September 2026 — a real log, nothing silly in it, no access log — and the
designer's panel 39. What is measured here: that the things a reader asks about leave a row where
they happen (a rule, a category), that `login_audit` comes in as the kind "access" without being
written twice, that the four filters cut the way the screen says, and that the detail never
carries an amount.
"""
from __future__ import annotations

import re
from datetime import UTC, date, time, timedelta
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import local_date_of, local_tz, now_utc
from app.models.account import Account
from app.models.activity_event import ActivityEvent
from app.models.auth import LoginAudit
from app.models.transaction import Transaction
from app.services.activity_log import prune, record


async def _rows(db: AsyncSession) -> list[ActivityEvent]:
    return list((await db.execute(select(ActivityEvent).order_by(ActivityEvent.id))).scalars().all())


@pytest.mark.asyncio
async def test_a_rule_leaves_a_row_on_the_way_in_and_on_the_way_out(client: AsyncClient, db_session: AsyncSession) -> None:
    created = await client.post(
        "/api/v1/rules",
        json={"pattern": "(?i)netflix", "match_field": "counterparty_name", "category_id": "cat_transport", "priority": 100},
    )
    assert created.status_code == 201, created.text
    rule_id = created.json()["rule"]["id"]
    switched = await client.patch(f"/api/v1/rules/{rule_id}", json={"is_active": False})
    assert switched.status_code == 200
    gone = await client.delete(f"/api/v1/rules/{rule_id}")
    assert gone.status_code == 200

    rows = await _rows(db_session)
    assert [r.event for r in rows] == ["rule.created", "rule.switched", "rule.deleted"]
    assert all(r.kind == "rule" for r in rows)
    assert rows[0].detail_json["pattern"] == "(?i)netflix"
    assert rows[0].detail_json["field"] == "counterparty_name"
    assert rows[1].detail_json["active"] is False
    # Counts and words only — the redaction line of the table.
    for r in rows:
        assert set(r.detail_json) <= {"pattern", "field", "moved", "active", "fields"}


@pytest.mark.asyncio
async def test_a_deleted_rule_logs_the_count_its_answer_gives(client: AsyncClient, db_session: AsyncSession) -> None:
    """#2056: the log and the screen read the same number of re-filed rows."""
    db_session.add(Account(id="acc_log_delete", name="Log", iban="NL01BANK0000002056", balance=0.0))
    db_session.add(Transaction(id="txn_log_delete", account_id="acc_log_delete", booking_date=date(2026, 3, 1),
                               amount=-12.0, currency="EUR", counterparty_name="Netflix", description="Netflix"))
    await db_session.commit()
    created = await client.post(
        "/api/v1/rules",
        json={"pattern": "(?i)netflix", "match_field": "counterparty_name", "category_id": "cat_transport", "priority": 100},
    )
    assert created.json()["recategorized"] == 1, created.text

    gone = await client.delete(f"/api/v1/rules/{created.json()['rule']['id']}")

    assert gone.status_code == 200, gone.text
    deleted = [r for r in await _rows(db_session) if r.event == "rule.deleted"]
    assert gone.json()["recategorized"] == 1
    assert [r.detail_json["moved"] for r in deleted] == [gone.json()["recategorized"]]


@pytest.mark.asyncio
async def test_a_category_says_it_was_made_renamed_and_archived(client: AsyncClient, db_session: AsyncSession) -> None:
    created = await client.post("/api/v1/categories", json={"name": "Model trains", "icon": "tag", "monthly_budget": 0})
    assert created.status_code in (200, 201), created.text
    cat_id = created.json()["id"]
    renamed = await client.patch(f"/api/v1/categories/{cat_id}", json={"name": "Trains"})
    assert renamed.status_code == 200, renamed.text
    archived = await client.delete(f"/api/v1/categories/{cat_id}")
    assert archived.status_code in (200, 204), archived.text

    rows = await _rows(db_session)
    assert [r.event for r in rows] == ["category.created", "category.renamed", "category.archived"]
    assert rows[1].detail_json == {"name": "Trains", "previous": "Model trains"}


@pytest.mark.asyncio
async def test_the_log_reads_newest_first_with_access_from_login_audit(client: AsyncClient, db_session: AsyncSession) -> None:
    then = now_utc() - timedelta(days=3)
    record(db_session, kind="sync", event="sync.ran", detail={"accounts": 2, "transactions": 14}, occurred_at=then)
    record(db_session, kind="sync", event="sync.failed", detail={"error": "bank did not answer"}, failed=True)
    db_session.add(LoginAudit(username="mark", event="login_passkey", success=True, ip_address="198.51.100.7", user_agent="Firefox", created_at=then + timedelta(hours=1)))
    db_session.add(LoginAudit(username="mark", event="login_password", success=False, ip_address="203.0.113.9", user_agent="curl", created_at=now_utc() - timedelta(hours=1)))
    db_session.add(LoginAudit(username="mark", event="change_password", success=True, created_at=then - timedelta(hours=1)))
    await db_session.commit()

    page = (await client.get("/api/v1/activity")).json()
    assert page["total"] == 5
    assert page["retention_days"] == 30
    assert [item["event"] for item in page["items"]] == [
        "sync.failed", "access.refused", "access.login", "sync.ran", "access.password_changed",
    ]
    # Marked as UTC on the wire: a bare "2026-09-19T08:12:03" is LOCAL time to a browser.
    assert all(item["occurred_at"].endswith(("Z", "+00:00")) for item in page["items"])
    refused = page["items"][1]
    assert refused["kind"] == "access" and refused["failed"] is True
    assert refused["detail"]["ip"] == "203.0.113.9" and refused["detail"]["method"] == "login_password"
    # Access rows carry a negated id so the two tables cannot collide in one list.
    assert refused["id"] < 0

    # The span the log covers, over the whole window whatever the filter asks: the password
    # change three days and an hour ago is the oldest row, the failed sync just now the newest.
    assert page["span_from"] == local_date_of(then - timedelta(hours=1)).isoformat()
    assert page["span_to"] == local_date_of(now_utc()).isoformat()
    only_failed = (await client.get("/api/v1/activity", params={"failed": "true"})).json()
    assert only_failed["span_from"] == page["span_from"] and only_failed["span_to"] == page["span_to"]
    assert [i["event"] for i in only_failed["items"]] == ["sync.failed", "access.refused"]
    only_sync = (await client.get("/api/v1/activity", params={"kind": "sync"})).json()
    assert [i["event"] for i in only_sync["items"]] == ["sync.failed", "sync.ran"]
    only_access = (await client.get("/api/v1/activity", params={"kind": "access"})).json()
    assert only_access["total"] == 3
    searched = (await client.get("/api/v1/activity", params={"q": "bank did not"})).json()
    assert [i["event"] for i in searched["items"]] == ["sync.failed"]
    # THE LOCAL DATE, because the window is answered in local dates (`span_to` above is one). The
    # UTC date stood here and the test went red between 22:00 and midnight UTC in summer: the rows
    # recorded "now" fell on the local tomorrow, outside a window that ended on the UTC today.
    today = local_date_of(now_utc())
    this_window = (await client.get("/api/v1/activity", params={"date_from": (today - timedelta(days=1)).isoformat(), "date_to": today.isoformat()})).json()
    assert this_window["total"] >= 2
    wrong = await client.get("/api/v1/activity", params={"date_from": "september"})
    assert wrong.status_code == 422
    backwards = await client.get("/api/v1/activity", params={"date_from": today.isoformat(), "date_to": (today - timedelta(days=2)).isoformat()})
    assert backwards.status_code == 422
    unknown = await client.get("/api/v1/activity", params={"kind": "gossip"})
    assert unknown.status_code == 422


@pytest.mark.asyncio
async def test_a_page_is_a_hundred_and_the_total_is_the_whole(client: AsyncClient, db_session: AsyncSession) -> None:
    empty = (await client.get("/api/v1/activity")).json()
    assert empty["total"] == 0 and empty["span_from"] is None and empty["span_to"] is None
    for i in range(130):
        record(db_session, kind="receipt", event="receipt.uploaded", detail={"filename": f"bon_{i}.jpg", "kilobytes": 12})
    await db_session.commit()
    first = (await client.get("/api/v1/activity")).json()
    assert len(first["items"]) == 100 and first["total"] == 130
    rest = (await client.get("/api/v1/activity", params={"offset": 100})).json()
    assert len(rest["items"]) == 30
    assert {i["id"] for i in first["items"]}.isdisjoint({i["id"] for i in rest["items"]})


@pytest.mark.asyncio
async def test_rows_past_the_window_are_neither_read_nor_kept(client: AsyncClient, db_session: AsyncSession) -> None:
    record(db_session, kind="update", event="update.started", detail={"from_version": "1.2.3"}, occurred_at=now_utc() - timedelta(days=31))
    record(db_session, kind="update", event="update.started", detail={"from_version": "1.2.4"}, occurred_at=now_utc() - timedelta(days=2))
    await db_session.commit()
    page = (await client.get("/api/v1/activity")).json()
    assert [i["detail"]["from_version"] for i in page["items"]] == ["1.2.4"]
    gone = await prune(db_session, retention_days=30)
    assert gone == 1
    assert len(await _rows(db_session)) == 1


@pytest.mark.asyncio
async def test_the_date_range_cuts_on_the_readers_midnight(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A row written at 22:30 UTC on 2 September is 00:30 on 3 September in Amsterdam: it is the
    3rd's, and a range ending on the 2nd must not claim it. Both ends inclusive, in local days. The
    window is widened so the test does not expire with the calendar."""
    from datetime import datetime
    from types import SimpleNamespace

    from app.api.v1.endpoints import activity as activity_endpoint

    monkeypatch.setattr(activity_endpoint, "get_settings", lambda: SimpleNamespace(ACTIVITY_LOG_RETENTION_DAYS=36500))
    record(db_session, kind="update", event="update.started", detail={"from_version": "late"}, occurred_at=datetime(2026, 9, 2, 22, 30))
    record(db_session, kind="update", event="update.started", detail={"from_version": "early"}, occurred_at=datetime(2026, 9, 2, 21, 30))
    await db_session.commit()
    second = (await client.get("/api/v1/activity", params={"date_from": "2026-09-02", "date_to": "2026-09-02", "kind": "update"})).json()
    assert [i["detail"]["from_version"] for i in second["items"]] == ["early"]
    third = (await client.get("/api/v1/activity", params={"date_from": "2026-09-03", "date_to": "2026-09-03", "kind": "update"})).json()
    assert [i["detail"]["from_version"] for i in third["items"]] == ["late"]
    both = (await client.get("/api/v1/activity", params={"date_from": "2026-09-02", "date_to": "2026-09-03", "kind": "update"})).json()
    assert both["total"] == 2
    open_ended = (await client.get("/api/v1/activity", params={"date_from": "2026-09-03", "kind": "update"})).json()
    assert open_ended["total"] == 1


@pytest.mark.asyncio
async def test_the_scheduled_sync_says_what_it_did(
    db_session: AsyncSession, own_session: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """main.py's job: one row with the counts when it ran, one marked failed with the bank's
    sentence when it did not."""
    import app.main as main_module
    from app.schemas.dashboard import SyncStatus
    from app.services import sync_service

    async def ran(session: AsyncSession, **_: object) -> SyncStatus:
        return SyncStatus(status="ok", accounts_synced=2, transactions_synced=9)

    monkeypatch.setattr(sync_service, "sync_all_accounts", ran)
    await main_module._scheduled_sync()

    async def failed(session: AsyncSession, **_: object) -> SyncStatus:
        raise RuntimeError("bank did not answer")

    monkeypatch.setattr(sync_service, "sync_all_accounts", failed)
    await main_module._scheduled_sync()

    rows = await _rows(db_session)
    assert [(r.event, r.failed) for r in rows] == [("sync.ran", False), ("sync.failed", True)]
    assert rows[0].detail_json == {"scheduled": True, "accounts": 2, "transactions": 9, "error": None}
    assert rows[1].detail_json["error"] == "bank did not answer"


@pytest.mark.asyncio
async def test_a_scheduled_round_in_which_every_account_failed_is_a_failure(
    db_session: AsyncSession, own_session: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#1296: the job wrote `sync.ran` with nothing synced when every account failed, because
    `sync_all_accounts` returns rather than raises — and no failure survived for "Last" to show
    beside the date. The owner's rule: no account synced while a bank is linked is a failed round."""
    import app.main as main_module
    from app.models.enable_banking_session import EnableBankingSession
    from app.schemas.dashboard import SyncStatus
    from app.services import sync_service

    db_session.add(EnableBankingSession(session_id="sess-job", aspsp_name="Test Bank", authorized=True))
    await db_session.commit()

    async def every_account_failed(session: AsyncSession, **_: object) -> SyncStatus:
        return SyncStatus(status="ok", accounts_synced=0, accounts_total=1,
                          account_errors={"acc-a": "502 from the bank"})

    monkeypatch.setattr(sync_service, "sync_all_accounts", every_account_failed)
    await main_module._scheduled_sync()

    rows = await _rows(db_session)
    assert [(r.event, r.failed) for r in rows] == [("sync.failed", True)]
    assert rows[0].detail_json == {
        "scheduled": True, "accounts": 0, "transactions": 0,
        "error": "1 account(s) could not be synchronized",
    }


@pytest.mark.asyncio
async def test_a_scheduled_round_that_found_the_button_round_running_writes_nothing(
    db_session: AsyncSession, own_session: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With a manual sync holding the slot, `sync_all_accounts` hands back that sync's live status
    and does nothing; the job wrote `sync.ran` with no accounts for it — a round that never ran,
    and under the all-fail rule a failure that never happened. The button's round writes its own."""
    import app.main as main_module
    from app.models.enable_banking_session import EnableBankingSession
    from app.schemas.dashboard import SyncStatus
    from app.services import sync_service

    db_session.add(EnableBankingSession(session_id="sess-busy", aspsp_name="Test Bank", authorized=True))
    await db_session.commit()

    async def busy(session: AsyncSession, **_: object) -> SyncStatus:
        return SyncStatus(status="ok", is_syncing=True, accounts_synced=0)

    monkeypatch.setattr(sync_service, "sync_all_accounts", busy)
    await main_module._scheduled_sync()

    assert await _rows(db_session) == []


@pytest.mark.asyncio
async def test_the_technical_log_is_a_kind_read_only_by_name(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The owner, 19 September 2026: one log, the journal as a kind you filter on. Not part of
    "all kinds" — nine thousand lines a day would make it the wrong log again — and read for the
    date range, newest first, with the four filters cutting the same way."""
    from datetime import datetime

    from app.api.v1.endpoints import activity as activity_endpoint

    record(db_session, kind="rule", event="rule.created", detail={"pattern": "x", "field": "description", "moved": 0})
    await db_session.commit()

    # Noon of the local day, not the clock: the three lines sit minutes apart, and at 00:00 in
    # Amsterdam they straddled midnight, so the one-day range below held only one of them.
    noon = datetime.combine(local_date_of(now_utc()), time(12), tzinfo=local_tz())
    now = noon.astimezone(UTC).replace(tzinfo=None)
    seen: dict[str, object] = {}

    async def fake_journal(unit: str, **kw: object) -> list[dict[str, str]]:
        seen.update(kw)
        return [
            {"timestamp": (now - timedelta(minutes=1)).replace(tzinfo=UTC).isoformat(), "level": "ERROR", "logger": "app.sync", "message": "bank refused: password=abc123secret"},
            {"timestamp": (now - timedelta(minutes=2)).replace(tzinfo=UTC).isoformat(), "level": "WARNING", "logger": "app.access", "message": "request GET /api/v1/x -> 401"},
            {"timestamp": (now - timedelta(minutes=3)).replace(tzinfo=UTC).isoformat(), "level": "INFO", "logger": "app.main", "message": "started"},
            {"timestamp": "not a stamp", "level": "INFO", "logger": "", "message": "skipped"},
        ]

    monkeypatch.setattr(activity_endpoint, "_read_journal_entries", fake_journal)

    everything = (await client.get("/api/v1/activity")).json()
    assert [i["kind"] for i in everything["items"]] == ["rule"], "all kinds is the nine, never the journal"

    journal = (await client.get("/api/v1/activity", params={"kind": "journal"})).json()
    assert [i["event"] for i in journal["items"]] == ["journal.error", "journal.warning", "journal.info"]
    assert journal["total"] == 3
    assert seen["newest_first"] is True and seen["lines"] == 2000
    error = journal["items"][0]
    assert error["failed"] is True and error["detail"]["level"] == "ERROR" and error["detail"]["logger"] == "app.sync"
    assert "abc123secret" not in error["detail"]["message"], "redacted the way the system screen redacted it"
    assert error["id"] < -1_000_000
    assert all(i["kind"] == "journal" for i in journal["items"])

    only_failed = (await client.get("/api/v1/activity", params={"kind": "journal", "failed": "true"})).json()
    assert [i["event"] for i in only_failed["items"]] == ["journal.error"]
    searched = (await client.get("/api/v1/activity", params={"kind": "journal", "q": "401"})).json()
    assert [i["event"] for i in searched["items"]] == ["journal.warning"]

    # The range reaches journalctl as its own --since/--until, and cuts the rows read back.
    today = local_date_of(now).isoformat()
    ranged = (await client.get("/api/v1/activity", params={"kind": "journal", "date_from": today, "date_to": today})).json()
    assert ranged["total"] == 3
    assert isinstance(seen["since"], datetime) and isinstance(seen["until"], datetime)
    yesterday = local_date_of(now - timedelta(days=1)).isoformat()
    earlier = (await client.get("/api/v1/activity", params={"kind": "journal", "date_from": yesterday, "date_to": yesterday})).json()
    assert earlier["total"] == 0, "the rows read back are cut to the range even when journalctl ignores it"


@pytest.mark.asyncio
async def test_the_technical_log_falls_back_to_the_file_when_journald_is_silent(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch, tmp_path: pytest.TempPathFactory
) -> None:
    from fastapi import HTTPException

    from app.api.v1.endpoints import activity as activity_endpoint

    async def no_journal(unit: str, **kw: object) -> list[dict[str, str]]:
        raise HTTPException(status_code=503, detail="journalctl unavailable")

    monkeypatch.setattr(activity_endpoint, "_read_journal_entries", no_journal)
    monkeypatch.setattr(
        activity_endpoint,
        "_read_log_file_entries",
        lambda path, *, lines: [
            {"timestamp": now_utc().replace(tzinfo=UTC).isoformat(), "level": "INFO", "logger": "app.main", "message": "from the file"}
        ],
    )
    journal = (await client.get("/api/v1/activity", params={"kind": "journal"})).json()
    assert [i["detail"]["message"] for i in journal["items"]] == ["from the file"]


def test_an_event_must_belong_to_its_kind(db_session: AsyncSession) -> None:
    with pytest.raises(ValueError):
        record(db_session, kind="rule", event="sync.ran")


@pytest.mark.asyncio
async def test_a_percent_or_an_underscore_in_the_search_is_a_character_not_a_wildcard(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """SECURITY.md promises LIKE-wildcard escaping (#2022): "50%" found "5000" as well, and
    "statement_1" found "statement-1", in the log's own rows and in the access rows alike."""
    record(db_session, kind="receipt", event="receipt.uploaded", detail={"filename": "50% off.jpg"})
    record(db_session, kind="receipt", event="receipt.uploaded", detail={"filename": "5000 euro.jpg"})
    record(db_session, kind="import", event="import.committed", detail={"filename": "statement_1.csv"})
    record(db_session, kind="import", event="import.committed", detail={"filename": "statement-1.csv"})
    db_session.add(LoginAudit(username="mark", event="login_password", success=True, user_agent="agent_x", created_at=now_utc()))
    db_session.add(LoginAudit(username="mark", event="login_password", success=True, user_agent="agent-x", created_at=now_utc()))
    await db_session.commit()

    percent = (await client.get("/api/v1/activity", params={"q": "50%"})).json()
    assert [i["detail"]["filename"] for i in percent["items"]] == ["50% off.jpg"]
    underscore = (await client.get("/api/v1/activity", params={"q": "statement_1"})).json()
    assert [i["detail"]["filename"] for i in underscore["items"]] == ["statement_1.csv"]
    access = (await client.get("/api/v1/activity", params={"kind": "access", "q": "agent_x"})).json()
    assert [i["detail"]["agent"] for i in access["items"]] == ["agent_x"]
#: Every event `login_audit` is written with, as it succeeded or was refused, and the line the log
#: shows for it (#1961). A refused sign-in names its way in in the detail; every other event is a
#: line of its own, where adding a passkey read "Signed in" and a refused confirmation "Sign-in
#: refused".
_ACCESS_LINES = {
    ("login", True): "access.login",
    ("login_passkey", True): "access.login",
    ("login_recovery", True): "access.login",
    ("login_password", False): "access.refused",
    ("login_totp", False): "access.refused",
    ("login_passkey", False): "access.refused",
    ("setup_complete", True): "access.setup",
    ("setup_refused", False): "access.setup_refused",
    ("change_password", True): "access.password_changed",
    ("change_password", False): "access.password_change_refused",
    ("password_reset", True): "access.password_reset",
    ("password_reset_recovery", True): "access.password_reset",
    ("password_reset_full", True): "access.password_reset_full",
    ("password_reset", False): "access.password_reset_refused",
    ("password_reset_issued_password", True): "access.reset_link_issued",
    ("password_reset_issued_full", True): "access.reset_link_issued",
    ("password_reset_revoked", True): "access.reset_links_revoked",
    ("passkey_added", True): "access.passkey_added",
    ("passkey_add_refused", False): "access.passkey_add_refused",
    ("passkey_deleted", True): "access.passkey_deleted",
    ("passkey_delete_refused", False): "access.passkey_delete_refused",
    ("passkeys_deleted_all", True): "access.passkeys_deleted",
    ("passkeys_delete_all_refused", False): "access.passkeys_delete_refused",
    ("passkey_unlock_refused", False): "access.passkey_unlock_refused",
    ("logout_all", True): "access.logout_all",
    ("logout_all_refused", False): "access.logout_all_refused",
    ("recovery_codes_regenerated", True): "access.recovery_codes",
    ("recovery_codes_regenerate_refused", False): "access.recovery_codes_refused",
    ("recovery_key_made", True): "access.recovery_key",
    ("recovery_key_refused", False): "access.recovery_key_refused",
    ("totp_reenroll_begun", True): "access.totp_reenroll_begun",
    ("totp_reenroll_recovery", True): "access.totp_reenroll_begun",
    ("totp_reenrolled", True): "access.totp_reenrolled",
    ("totp_reenroll_refused", False): "access.totp_reenroll_refused",
    ("api_key_created", True): "access.api_key_created",
    ("api_key_deleted", True): "access.api_key_deleted",
    ("api_key_create_refused", False): "access.api_key_create_refused",
    ("backup_refused", False): "access.backup_refused",
    ("restore_refused", False): "access.restore_refused",
    ("erase_requested", True): "access.erase_requested",
    ("erase_request_refused", False): "access.erase_request_refused",
}
_APP = Path(__file__).resolve().parents[1] / "app"
_LOGS_TSX = Path(__file__).resolve().parents[2] / "frontend/src/components/settings/sections/logs.tsx"


@pytest.mark.asyncio
async def test_every_access_event_reads_as_what_it_was(client: AsyncClient, db_session: AsyncSession) -> None:
    start = now_utc() - timedelta(hours=2)
    for offset, (event, success) in enumerate(_ACCESS_LINES):
        db_session.add(LoginAudit(username="mark", event=event, success=success, created_at=start + timedelta(minutes=offset)))
    db_session.add(LoginAudit(username="mark", event="something_new", success=True, created_at=start - timedelta(minutes=1)))
    await db_session.commit()

    page = (await client.get("/api/v1/activity", params={"kind": "access", "limit": 100})).json()
    shown = {(item["detail"]["method"], not item["failed"]): item["event"] for item in page["items"]}
    assert shown == {**_ACCESS_LINES, ("something_new", True): "access.other"}
    # One line per event: only the sign-in, a new authenticator's begin, a reset by link and the
    # link's minting share their line across the ways in, which the detail names (#2146).
    shared = {
        "access.login", "access.refused", "access.totp_reenroll_begun",
        "access.password_reset", "access.reset_link_issued",
    }
    own = [line for line in _ACCESS_LINES.values() if line not in shared]
    assert len(own) == len(set(own))


def test_every_event_the_app_writes_has_its_line_and_the_screen_its_words() -> None:
    written: set[str] = set()
    for path in _APP.rglob("*.py"):
        source = path.read_text(encoding="utf-8")
        written |= set(re.findall(r'(?:refused_event|event)="([a-z_]+)"', source))
        written |= set(re.findall(r'_require_database_step_up\([^)]*"([a-z_]+)"\)', source))
    assert written, "the scan found no login_audit event"
    assert written <= {event for event, _ in _ACCESS_LINES}, written - {event for event, _ in _ACCESS_LINES}
    screen = _LOGS_TSX.read_text(encoding="utf-8")
    missing = {line for line in [*_ACCESS_LINES.values(), "access.other"] if f'"{line}":' not in screen}
    assert not missing, missing
