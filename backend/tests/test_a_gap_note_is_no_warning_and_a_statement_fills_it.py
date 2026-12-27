"""The stored gap's note is no warning, and a statement that covers the gap's days clears it (#1988).

WHAT THIS PINS, the owner's decision B of 5 October 2026. A window the bank refused is stored per
account and noted until a listing fetches it (#1988's first half, `test_sync_service.py`). A bank that
never lists further back than 90 days kept that note for good, and every account note was also a
`sync:account:<id>` warning, so the daily digest went out every day by email, Apprise and push.

1. A note that says only that the stored gap is missing stays on the account, but is no warning: not
   in the alerts list and not in the daily digest. Any other account note stays the warning it is,
   also with a gap stored beside it, or found in the same run.
2. A statement whose rows cover the gap's days clears it, or the part it covers, on every import
   path: the one-step route (CSV, CAMT.053, MT940), the dialog's commit and the import task. The
   rows cover from a block's first day to its last; more than two weeks without a row is a hole,
   which stays noted, and a row the account already holds within two weeks of a block's end
   extends it, one step and never as a chain. A sync that writes the gaps reads them afresh, so it
   never writes back a gap an import cleared meanwhile.
3. The help page that sends the reader to a statement says so, in English and in German.

The bank is the fake transport of `test_sync_service.py`, behind the real client.
"""

from __future__ import annotations

import asyncio
import json
from datetime import date, timedelta
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

import app.main as main
from app.core.timezone import today_local
from app.models.app_setting import AppSetting
from app.schemas.dashboard import Alert
from app.services import sync_service, task_queue
from app.services.alerts import detect_alerts
from tests.conftest import TestAsyncSessionLocal
from tests.test_import_no_duplicates import _eb
from tests.test_sync_service import IBANS, A, B, _a_refused_window, _Bank, _note, _reload, _sync

pytestmark = pytest.mark.asyncio

REPO = Path(__file__).resolve().parents[2]


async def _sync_alert_ids(db: AsyncSession) -> set[str]:
    alerts = await detect_alerts(
        db, low_balance_threshold=0.0, sync_status=sync_service.get_sync_status(), reference=today_local()
    )
    return {alert.id for alert in alerts if alert.kind == "sync_error"}


async def _stored(db: AsyncSession) -> list[list[str]] | None:
    """The account's stored gaps as the database holds them now, past any session's own copy."""
    value = (
        await db.execute(select(AppSetting.value).where(AppSetting.key == sync_service.LISTING_GAPS_KEY))
    ).scalar_one_or_none()
    return json.loads(value).get(A) if value else None


# ── 1. the note of the stored gap alone is no warning ────────────────────────────────────────────


async def test_the_note_of_a_stored_gap_alone_is_on_the_account_and_in_no_alert(db_session: AsyncSession) -> None:
    bank = _Bank(A)
    _, note = await _a_refused_window(db_session, bank)

    assert _note(A) == note, "the note stays on the account, where the card shows it"
    assert f"sync:account:{A}" not in await _sync_alert_ids(db_session), "the run that found the gap"

    await _sync(db_session, bank)
    assert _note(A) == note
    assert f"sync:account:{A}" not in await _sync_alert_ids(db_session), "a run that noted the stored gap"


async def test_the_daily_digest_sends_no_alert_for_the_stored_gap(
    db_session: AsyncSession, own_session: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The digest hands one list to the email, the Apprise channels and the push."""
    bank = _Bank(A)
    await _a_refused_window(db_session, bank)
    handed: dict[str, list[Alert]] = {}

    async def email(db: AsyncSession, *, alerts: list[Alert]) -> None:
        handed["email"] = alerts

    async def channels(db: AsyncSession, alerts: list[Alert]) -> int:
        handed["apprise"] = alerts
        return 0

    async def push(db: AsyncSession, alerts: list[Alert]) -> None:
        handed["push"] = alerts

    monkeypatch.setattr("app.services.email_alerts.send_alert_email", email)
    monkeypatch.setattr("app.services.notification_channels.dispatch_daily_alert_digest", channels)
    monkeypatch.setattr("app.services.push_notifications.notify_daily_alert_digest", push)

    await main._scheduled_alert_email()

    assert set(handed) == {"email", "apprise", "push"}
    for route, alerts in handed.items():
        assert f"sync:account:{A}" not in {alert.id for alert in alerts}, route


@pytest.mark.parametrize(
    "other", ["balance_refused", "balance_refused_in_the_gap_run", "consent_ended", "gap_and_page_cap"]
)
async def test_any_other_account_note_stays_a_warning_beside_a_stored_gap(
    db_session: AsyncSession, other: str
) -> None:
    bank = _Bank(A)
    if other == "balance_refused_in_the_gap_run":
        # The run that finds the gap is refused the balance too: the gap is stored all the same.
        today = today_local()
        bank.listing[A] = [_eb("b-old", ((today - timedelta(days=120)).isoformat(), "-12.00", "Bakker", None))]
        await _sync(db_session, bank)
        bank.listing[A].append(_eb("b-new", ((today - timedelta(days=5)).isoformat(), "-3.10", "Kiosk", None)))
        bank.refuses_older_than_90_days = bank.refuses_balance = True
        await _sync(db_session, bank)
        assert await _stored(db_session), "the run did not store the gap it found"
    else:
        gap_from, note = await _a_refused_window(db_session, bank)

    if other == "balance_refused":
        bank.refuses_balance = True
        await _sync(db_session, bank)
        assert _note(A).startswith("balance_unavailable:"), _note(A)
    elif other == "consent_ended":
        sync_service._record_account_error(
            A, "session_expired: the bank answered status=401 code=EXPIRED_SESSION for this account; link the bank again"
        )
    elif other == "gap_and_page_cap":
        bank.refuses_older_than_90_days = False
        bank.endless = True
        await _reload(db_session, bank, A, gap_from)
        assert _note(A) != note and "page cap" in _note(A), _note(A)

    assert f"sync:account:{A}" in await _sync_alert_ids(db_session)


# ── 2. a statement that covers the gap's days clears it ──────────────────────────────────────────


def _days(first: date, last: date, step: int = 5) -> list[date]:
    days = [first + timedelta(days=n) for n in range(0, (last - first).days + 1, step)]
    return days if days[-1] == last else [*days, last]


def _csv(days: list[date]) -> str:
    rows = "".join(f"{day.isoformat()},-3.00,Winkel {n},Boodschappen {n}\n" for n, day in enumerate(days))
    return "booking_date,amount,counterparty_name,description\n" + rows


def _dialog_csv(days: list[date]) -> str:
    rows = "".join(f"{day:%d-%m-%Y}\tWinkel {n}\t-3,00\n" for n, day in enumerate(days))
    return "Datum\tOmschrijving\tBedrag\n" + rows


def _camt(days: list[date]) -> str:
    entries = "".join(
        f'<Ntry><Amt Ccy="EUR">3.{n:02d}</Amt><CdtDbtInd>DBIT</CdtDbtInd>'
        f"<BookgDt><Dt>{day.isoformat()}</Dt></BookgDt></Ntry>\n"
        for n, day in enumerate(days)
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Document xmlns="urn:iso:std:iso:20022:tech:xsd:camt.053.001.02"><BkToCstmrStmt><Stmt>\n'
        f"<Acct><Id><IBAN>{IBANS[A]}</IBAN></Id><Ccy>EUR</Ccy></Acct>\n{entries}"
        "</Stmt></BkToCstmrStmt></Document>\n"
    )


def _mt940(days: list[date]) -> str:
    lines = [
        f":61:{day:%y%m%d}{day:%m%d}D3,00NTRFNONREF//REF{n:03d}\r\n:86:/NAME/Winkel {n}/REMI/Boodschappen\r\n"
        for n, day in enumerate(days)
    ]
    closing = f"{1000 - 3 * len(days)},00"
    return (
        f":20:STARTUMS\r\n:25:{IBANS[A]}\r\n:28C:00001/001\r\n:60F:C{days[0]:%y%m%d}EUR1000,00\r\n"
        + "".join(lines)
        + f":62F:C{days[-1]:%y%m%d}EUR{closing}\r\n-"
    )


async def _import(client: AsyncClient, route: str, days: list[date], account: str = A) -> None:
    """A statement with a row on each day, through one of the import paths."""
    if route in ("csv", "camt053", "mt940"):
        name, text, kind = {
            "csv": ("statement.csv", _csv(days), "text/csv"),
            "camt053": ("statement.xml", _camt(days), "application/xml"),
            "mt940": ("statement.sta", _mt940(days), "text/plain"),
        }[route]
        response = await client.post(
            "/api/v1/transactions/import",
            data={"account_id": account},
            files={"file": (name, text.encode(), kind)},
        )
        assert response.status_code == 200, response.text
        assert response.json()["imported"] == len(days), response.text
        return
    text = _dialog_csv(days)
    checked = await client.post(
        "/api/v1/transactions/import/bank/preflight",
        data={"target_account_id": account},
        files={"file": ("statement.csv", text.encode(), "text/csv")},
    )
    assert checked.status_code == 200, checked.text
    tokens = [row["import_token"] for row in checked.json()["rows"]]
    assert len(tokens) == len(days)
    if route == "commit":
        response = await client.post(
            "/api/v1/transactions/import/bank/commit",
            data={"target_account_id": account, "selected_tokens_json": json.dumps(tokens)},
            files={"file": ("statement.csv", text.encode(), "text/csv")},
        )
        assert response.status_code == 200, response.text
        assert response.json()["imported"] == len(days), response.text
        return
    task_queue.reset_for_tests()
    started = await client.post(
        "/api/v1/transactions/import/bank/start",
        files=[("files", ("statement.csv", text.encode(), "text/csv"))],
        data={"plan_json": json.dumps([{"target_account_id": account, "selected_tokens": tokens}])},
    )
    assert started.status_code == 202, started.text
    for _ in range(500):
        task = task_queue.current("import")
        if task is not None and task.status != "running":
            break
        await asyncio.sleep(0.01)
    assert task is not None and task.status == "done", task and task.error
    task_queue.reset_for_tests()


@pytest.mark.parametrize("route", ["csv", "camt053", "mt940", "commit", "task"])
async def test_a_statement_that_covers_the_gap_clears_it(
    client: AsyncClient, db_session: AsyncSession, own_session: None, route: str
) -> None:
    bank = _Bank(A)
    gap_from, _ = await _a_refused_window(db_session, bank)
    listed = today_local() - timedelta(days=89)

    # From before the gap's first day to past its last, a row every five days.
    await _import(client, route, _days(gap_from - timedelta(days=2), listed + timedelta(days=3)))

    assert await _stored(db_session) is None, "the statement covered the gap and it is still stored"
    assert _note(A) == "", "the note stayed after the statement covered the gap"
    assert A not in (await _sync(db_session, bank)).account_errors, "the next run noted the gap again"


async def test_a_statement_that_covers_part_of_the_gap_leaves_the_rest_noted(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    bank = _Bank(A)
    gap_from, _ = await _a_refused_window(db_session, bank)
    listed = today_local() - timedelta(days=89)
    halfway = gap_from + timedelta(days=30)

    await _import(client, "csv", _days(halfway, listed + timedelta(days=3)))

    assert await _stored(db_session) == [[gap_from.isoformat(), halfway.isoformat()]]
    note = _note(A)
    assert f"refused the window from {gap_from} and listed transactions from {halfway} only" in note, note
    assert (await _sync(db_session, bank)).account_errors.get(A) == note
    assert f"sync:account:{A}" not in await _sync_alert_ids(db_session)


async def test_a_statement_with_a_hole_leaves_the_hole_noted(client: AsyncClient, db_session: AsyncSession) -> None:
    bank = _Bank(A)
    gap_from, _ = await _a_refused_window(db_session, bank)
    listed = today_local() - timedelta(days=89)
    # Rows up to the gap's ninth day, none for three weeks, then rows to past its last day.
    before_the_hole = _days(gap_from - timedelta(days=2), gap_from + timedelta(days=8))
    after_the_hole = _days(gap_from + timedelta(days=30), listed + timedelta(days=3))

    await _import(client, "csv", before_the_hole + after_the_hole)

    hole = [(gap_from + timedelta(days=9)).isoformat(), (gap_from + timedelta(days=30)).isoformat()]
    assert await _stored(db_session) == [hole], "the hole is not covered"
    assert f"refused the window from {hole[0]} and listed transactions from {hole[1]} only" in _note(A)


async def test_two_statements_one_after_the_other_clear_the_days_between_them(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Monthly statements, one file each: the last row of one and the first of the next lie days apart."""
    bank = _Bank(A)
    gap_from, _ = await _a_refused_window(db_session, bank)
    listed = today_local() - timedelta(days=89)

    await _import(client, "csv", _days(gap_from - timedelta(days=2), gap_from + timedelta(days=12)))
    await _import(client, "csv", _days(gap_from + timedelta(days=17), listed + timedelta(days=3)))

    assert await _stored(db_session) is None
    assert _note(A) == ""


async def test_a_statement_for_other_days_or_another_account_leaves_the_gap(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    bank = _Bank(A, B)
    gap_from, note = await _a_refused_window(db_session, bank)
    listed = today_local() - timedelta(days=89)
    stored = await _stored(db_session)

    await _import(client, "csv", _days(today_local() - timedelta(days=60), today_local() - timedelta(days=30)))
    await _import(client, "csv", _days(gap_from - timedelta(days=2), listed + timedelta(days=3)), account=B)

    assert await _stored(db_session) == stored
    assert _note(A) == note


async def test_the_banks_rows_around_a_short_gap_reach_a_statement_one_step_only(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """A consent that lapsed for about three months leaves a short gap with the bank's rows days apart
    on both sides. They join a statement's rows next to them, never as a chain from far away."""
    bank = _Bank(A)
    today = today_local()
    bank.listing[A] = [
        _eb(f"old-{n}", ((today - timedelta(days=95 + 3 * n)).isoformat(), "-1.00", f"Bakker {n}", None))
        for n in range(10)
    ]
    await _sync(db_session, bank)
    bank.listing[A] += [
        _eb(f"new-{n}", ((today - timedelta(days=88 - 3 * n)).isoformat(), "-2.00", f"Kiosk {n}", None))
        for n in range(29)
    ]
    bank.refuses_older_than_90_days = True
    bank.asked.clear()
    await _sync(db_session, bank)
    gap_from = next(asked for uid, asked in bank.asked if uid == A)
    listed = today - timedelta(days=89)
    gap = [[gap_from.isoformat(), listed.isoformat()]]
    assert await _stored(db_session) == gap
    assert (listed - gap_from).days <= sync_service.STATEMENT_HOLE_DAYS, "the gap is no longer than a hole"

    await _import(client, "csv", _days(today - timedelta(days=30), today - timedelta(days=20)))
    assert await _stored(db_session) == gap, "a statement for last month cleared a gap it does not cover"

    # Rows inside the gap only: the bank's rows within two weeks of them reach its first and last day.
    await _import(client, "csv", _days(gap_from + timedelta(days=2), listed - timedelta(days=2)))
    assert await _stored(db_session) is None
    assert _note(A) == ""


async def test_a_run_that_writes_the_gaps_after_an_import_cleared_one_keeps_it_cleared(
    db_session: AsyncSession,
) -> None:
    """A run keeps its session from account to account; an import may clear a gap in between."""
    bank = _Bank(A)
    gap_from, _ = await _a_refused_window(db_session, bank)
    listed = today_local() - timedelta(days=89)
    held = await db_session.get(AppSetting, sync_service.LISTING_GAPS_KEY)
    assert held is not None and A in json.loads(held.value), "the run's session holds the stored gaps"

    async with TestAsyncSessionLocal() as other:
        await sync_service.fill_listing_gaps(other, A, _days(gap_from - timedelta(days=2), listed + timedelta(days=3)))
        await other.commit()
    # The run's next account: the bank refuses its window too, so the run writes the gaps.
    await sync_service._listing_note(
        db_session, B, today_local() - timedelta(days=200), listed, "the bank's 90-day window", 0, 0
    )
    await db_session.commit()

    assert await _stored(db_session) is None, "the run wrote back the gap the import had cleared"


# ── 3. the help says so ──────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("page", "locale", "sends_to_a_statement"),
    [
        ("banks-and-consent.md", "en", "Anything older has to be imported from a statement"),
        ("de/banks-and-consent.md", "de", "Alles, was älter ist, musst du aus einem Kontoauszug importieren"),
    ],
)
def test_the_help_that_sends_the_reader_to_a_statement_names_the_note_it_clears(
    page: str, locale: str, sends_to_a_statement: str
) -> None:
    """In the paragraph that sends the reader to a statement, the note as the account card shows it."""
    messages = json.loads((REPO / "frontend/src/lib/i18n/messages" / f"{locale}.json").read_text(encoding="utf-8"))
    label = messages["accountsPanel"]["syncFailure"]["transactions_missing"]
    text = (REPO / "docs" / "help" / page).read_text(encoding="utf-8")
    paragraph = next(block for block in text.split("\n\n") if sends_to_a_statement in block)
    assert f"*{label}*" in paragraph, paragraph
