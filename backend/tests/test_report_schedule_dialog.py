"""Her schedule dialog's backend half (designer's `BOUWERSCHERM.md` section 24, 12 September 2026).

Five of her sentences become five measurable claims:

- "de ontvangers" — several, each removable: a schedule carries a LIST, the list is what a send
  goes to, and one refused mailbox does not stop the next address.
- "per zending een regel met Bekijken": every send is a row pointing at the archived PDF the
  recipients got; a send that never left is a row too, with its reason.
- "Staat het aan, dan toont de dialoog de volgende zending": `Volgende` is computed on the calendar
  and skips a window that already went out.
- "Het rapport verwijderen stopt de zending": deleting the report deletes its schedule, rather than
  leaving a row whose SET NULL foreign key would turn it into the legacy annual report.
- "Eén schema per rapport" already held (409); it still does.
"""

from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.auth import AuthUser
from app.models.report_template import ReportSubscription, ReportTemplate
from app.services import report_subscriptions as subscription_service
from app.services.report_mailer import ReportMailDelivery

_CONFIG = {
    "layout": [{"widgetId": "w1", "x": 0, "y": 0, "w": 12, "h": 4}],
    "widgets": [
        {
            "id": "w1",
            "type": "table",
            "datasource": {"key": "top_merchants", "dimensions": ["merchant"], "metrics": ["amount"]},
        }
    ],
}


async def _open_api_without_auth(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _not_setup)


async def _owner_with_template(db: AsyncSession, tag: str) -> int:
    db.add(AuthUser(username=f"sched_{tag}", password_hash="dummy_hash"))
    await db.flush()
    owner_id = (await db.execute(select(AuthUser.id))).scalars().first()
    assert owner_id is not None
    db.add(
        ReportTemplate(
            id=f"tpl_{tag}",
            user_id=owner_id,
            name="Cashflow",
            config_json=_CONFIG,
            is_system=False,
            is_favorite=False,
        )
    )
    await db.commit()
    return owner_id


def _schedule(day: int = 1, strategy: str = "previous_month", **extra: object) -> ReportSubscription:
    return ReportSubscription(
        id="rpt_sub_next",
        user_id=1,
        name="Monthly",
        recipient_email="a@b.com",
        report_format="pdf",
        template_id=None,
        period_strategy=strategy,
        locale="en",
        day_of_month=day,
        is_active=True,
        **extra,
    )


# ── the recipients ────────────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_a_schedule_carries_a_list_and_the_first_address_fills_the_old_column(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _open_api_without_auth(monkeypatch)
    await _owner_with_template(db_session, "list")

    created = await client.post(
        "/api/v1/reports/subscriptions",
        json={
            "name": "Monthly",
            "recipients": ["Erik@Example.com", "marit@example.com", "erik@example.com"],
            "template_id": "tpl_list",
            "report_format": "pdf",
        },
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["recipients"] == ["erik@example.com", "marit@example.com"], "lower-cased, no repeat"
    assert body["recipient_email"] == "erik@example.com"
    assert body["sent_count"] == 0
    assert body["next_run_date"] is not None

    changed = await client.patch(
        f"/api/v1/reports/subscriptions/{body['id']}",
        json={"recipients": ["marit@example.com"]},
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["recipients"] == ["marit@example.com"]
    assert changed.json()["recipient_email"] == "marit@example.com"

    listed = await client.get("/api/v1/reports/subscriptions")
    assert listed.status_code == 200
    assert listed.json()[0]["recipients"] == ["marit@example.com"]

    empty = await client.patch(f"/api/v1/reports/subscriptions/{body['id']}", json={"recipients": []})
    assert empty.status_code == 422, "a schedule with nobody on it is not a schedule"


@pytest.mark.asyncio
async def test_a_schedule_needs_at_least_one_address(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _open_api_without_auth(monkeypatch)
    await _owner_with_template(db_session, "none")
    refused = await client.post(
        "/api/v1/reports/subscriptions",
        json={"name": "Monthly", "template_id": "tpl_none", "report_format": "pdf"},
    )
    assert refused.status_code == 422, refused.text


# ── the send ──────────────────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_a_send_goes_to_every_address_and_one_refusal_does_not_stop_the_next(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    went_to: list[str] = []

    async def _stub_send(**kwargs: object) -> ReportMailDelivery:
        address = str(kwargs["recipient_email"])
        if address == "bounce@example.com":
            raise RuntimeError("550 mailbox unavailable")
        went_to.append(address)
        # A mail server that took it: a mail left in the local outbox is not a send (#1629).
        return ReportMailDelivery(provider="smtp", mocked=False)

    async def _stub_render(**kwargs: object) -> bytes:
        return b"%PDF-1.4 stub"

    monkeypatch.setattr(subscription_service, "send_report_email", _stub_send)
    monkeypatch.setattr("app.services.report_pdf_renderer.generate_template_pdf_bytes", _stub_render)

    owner_id = await _owner_with_template(db_session, "send")
    subscription = ReportSubscription(
        id="rpt_sub_send",
        user_id=owner_id,
        name="Monthly",
        recipient_email="first@example.com",
        report_format="pdf",
        template_id="tpl_send",
        period_strategy="previous_month",
        locale="en",
        day_of_month=1,
        is_active=True,
    )
    db_session.add(subscription)
    await db_session.commit()
    from app.models.report_template import ReportSubscriptionRecipient

    db_session.add_all(
        [
            ReportSubscriptionRecipient(id="r1", subscription_id="rpt_sub_send", email="first@example.com"),
            ReportSubscriptionRecipient(id="r2", subscription_id="rpt_sub_send", email="bounce@example.com"),
            ReportSubscriptionRecipient(id="r3", subscription_id="rpt_sub_send", email="third@example.com"),
        ]
    )
    await db_session.commit()

    result = await subscription_service.dispatch_subscription_once(
        db=db_session, subscription=subscription, run_date=date(2026, 2, 1), mark_sent=True
    )
    await db_session.commit()
    assert went_to == ["first@example.com", "third@example.com"]
    assert result.delivered_to == ("first@example.com", "third@example.com")
    assert result.archive_id is not None, "the version the recipients got is archived"

    from app.models.report_template import ReportSubscriptionDispatch

    rows = (await db_session.execute(select(ReportSubscriptionDispatch))).scalars().all()
    assert len(rows) == 1
    row = rows[0]
    assert row.status == "sent"
    assert row.archive_id == result.archive_id
    assert row.recipients == "first@example.com, third@example.com", "as sent, not as listed"
    assert row.error is not None and "bounce@example.com" in row.error
    assert (row.period_from, row.period_to) == (date(2026, 1, 1), date(2026, 1, 31))


@pytest.mark.asyncio
async def test_a_send_nobody_got_is_a_failed_row_and_a_render_failure_is_one_too(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def _refuse(**kwargs: object) -> ReportMailDelivery:
        raise RuntimeError("550 mailbox unavailable")

    async def _stub_render(**kwargs: object) -> bytes:
        return b"%PDF-1.4 stub"

    monkeypatch.setattr(subscription_service, "send_report_email", _refuse)
    monkeypatch.setattr("app.services.report_pdf_renderer.generate_template_pdf_bytes", _stub_render)
    owner_id = await _owner_with_template(db_session, "fail")
    subscription = ReportSubscription(
        id="rpt_sub_fail",
        user_id=owner_id,
        name="Monthly",
        recipient_email="only@example.com",
        report_format="pdf",
        template_id="tpl_fail",
        period_strategy="previous_month",
        locale="en",
        day_of_month=1,
        is_active=True,
    )
    db_session.add(subscription)
    await db_session.commit()

    summary = await subscription_service.dispatch_due_report_subscriptions(
        db_session, run_date=date(2026, 2, 1)
    )
    assert summary["failed"] == 1 and summary["sent"] == 0

    from app.models.report_template import ReportSubscriptionDispatch

    rows = (await db_session.execute(select(ReportSubscriptionDispatch))).scalars().all()
    assert len(rows) == 1, "one row for the one send, not one per code path"
    assert rows[0].status == "failed"
    assert rows[0].archive_id is None, "nobody got a version, so there is none to open"

    # And a failure BEFORE the mail — the renderer itself throws — is a row as well.
    async def _broken_render(**kwargs: object) -> bytes:
        raise ValueError("no browser on this box")

    monkeypatch.setattr(
        "app.services.report_pdf_renderer.generate_template_pdf_bytes", _broken_render
    )
    summary = await subscription_service.dispatch_due_report_subscriptions(
        db_session, run_date=date(2026, 2, 1)
    )
    assert summary["failed"] == 1
    rows = (await db_session.execute(select(ReportSubscriptionDispatch))).scalars().all()
    assert len(rows) == 2
    assert all(row.status == "failed" for row in rows)


@pytest.mark.asyncio
async def test_the_history_endpoint_lists_sends_newest_first_with_their_pages(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _open_api_without_auth(monkeypatch)
    owner_id = await _owner_with_template(db_session, "hist")
    from datetime import datetime

    from app.models.report_template import ReportArchive, ReportSubscriptionDispatch

    db_session.add(
        ReportSubscription(
            id="rpt_sub_hist",
            user_id=owner_id,
            name="Monthly",
            recipient_email="a@b.com",
            report_format="pdf",
            template_id="tpl_hist",
            period_strategy="previous_month",
            locale="en",
            day_of_month=1,
            is_active=True,
        )
    )
    db_session.add(
        ReportArchive(
            id="arc_hist",
            user_id=owner_id,
            filename="monthly-2026-07.pdf",
            storage_path="reports/monthly-2026-07.pdf",
            title="Monthly",
            pages=3,
        )
    )
    db_session.add_all(
        [
            ReportSubscriptionDispatch(
                id="d_old",
                subscription_id="rpt_sub_hist",
                sent_at=datetime(2026, 7, 1, 4, 40),
                period_from=date(2026, 6, 1),
                period_to=date(2026, 6, 30),
                archive_id=None,
                recipients="a@b.com",
                status="failed",
                error="renderer down",
            ),
            ReportSubscriptionDispatch(
                id="d_new",
                subscription_id="rpt_sub_hist",
                sent_at=datetime(2026, 8, 1, 4, 40),
                period_from=date(2026, 7, 1),
                period_to=date(2026, 7, 31),
                archive_id="arc_hist",
                recipients="a@b.com, c@d.com",
                status="sent",
                error=None,
            ),
        ]
    )
    await db_session.commit()

    response = await client.get("/api/v1/reports/subscriptions/rpt_sub_hist/dispatches")
    assert response.status_code == 200, response.text
    rows = response.json()
    assert [row["id"] for row in rows] == ["d_new", "d_old"]
    assert rows[0]["pages"] == 3
    assert rows[0]["recipients"] == ["a@b.com", "c@d.com"]
    assert rows[1]["pages"] is None and rows[1]["status"] == "failed"

    listed = await client.get("/api/v1/reports/subscriptions")
    assert listed.json()[0]["sent_count"] == 1, "a failed send does not count as sent"


# ── the next send ─────────────────────────────────────────────────────────────────────────────


def test_next_run_is_the_next_due_day_whose_window_has_not_gone_out() -> None:
    today = date(2026, 9, 12)
    # Monthly on the 1st, nothing sent yet: the 1st has come and August has not gone out, so the
    # next pass sends it and the dialog says today (#2825, TIME-5).
    assert subscription_service.next_run(_schedule(day=1), today) == (
        date(2026, 9, 12),
        date(2026, 8, 1),
        date(2026, 8, 31),
    )
    # August sent on the 1st: 1 October, carrying September.
    sent_august = _schedule(day=1, last_sent_period="2026-08-01..2026-08-31")
    assert subscription_service.next_run(sent_august, today) == (
        date(2026, 10, 1),
        date(2026, 9, 1),
        date(2026, 9, 30),
    )
    # Due today counts as today.
    assert subscription_service.next_run(_schedule(day=12), today)[0] == date(2026, 9, 12)
    # "De laatste dag" is stored as 31 and clamps to the month.
    assert subscription_service.next_run(_schedule(day=31), today)[0] == date(2026, 9, 30)
    # Quarterly on the 5th, in September, K2 sent in July: the next quarter starts in October,
    # carrying K3.
    quarter_sent = _schedule(day=5, strategy="previous_quarter", last_sent_period="2026-04-01..2026-06-30")
    assert subscription_service.next_run(quarter_sent, today) == (
        date(2026, 10, 5),
        date(2026, 7, 1),
        date(2026, 9, 30),
    )
    # A window that already went out is skipped: the September send is done, so November.
    sent = _schedule(day=1, last_sent_period="2026-09-01..2026-09-30")
    assert subscription_service.next_run(sent, date(2026, 10, 1))[0] == date(2026, 11, 1)
    # Stopped: no next.
    stopped = _schedule(day=1)
    stopped.is_active = False
    assert subscription_service.next_run(stopped, today) is None


# ── deleting the report ───────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_deleting_the_report_deletes_its_schedule_rather_than_orphaning_it(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _open_api_without_auth(monkeypatch)
    await _owner_with_template(db_session, "gone")
    created = await client.post(
        "/api/v1/reports/subscriptions",
        json={
            "name": "Monthly",
            "recipients": ["a@b.com"],
            "template_id": "tpl_gone",
            "report_format": "pdf",
        },
    )
    assert created.status_code == 201, created.text

    deleted = await client.delete("/api/v1/reports/templates/tpl_gone")
    assert deleted.status_code == 200, deleted.text

    remaining = (await db_session.execute(select(ReportSubscription))).scalars().all()
    assert remaining == [], (
        "the foreign key is SET NULL, and a schedule with no template is the legacy annual report "
        "— the send would have kept coming, as a different document"
    )


@pytest.mark.asyncio
async def test_the_subject_names_the_window_the_way_the_sheet_does(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Section 24, R13: the subject reads `titel · 1–31 augustus 2026`, in the schedule's
    language — the string the sheet's head prints, asked of the frontend — and never an ISO
    window (measured 13 September: `2026-08-01 - 2026-08-31`). The ISO pair stays the fallback
    when the frontend cannot answer, so a label never holds a delivery back."""
    seen: list[dict[str, object]] = []
    asked: list[dict[str, object]] = []

    async def _stub_send(**kwargs: object) -> ReportMailDelivery:
        seen.append(dict(kwargs))
        return ReportMailDelivery(provider="smtp", mocked=False)

    async def _stub_render(**kwargs: object) -> bytes:
        return b"%PDF-1.4 stub"

    # The dispatcher asks for the window and the mail's line in one call since 14 September
    # (`fetch_period_words`); the window is the same string the label route wrote.
    async def _stub_words(**kwargs: object) -> dict[str, str] | None:
        asked.append(dict(kwargs))
        return {"label": "1–31 januari 2026"} if kwargs["locale"] == "nl" else None

    monkeypatch.setattr(subscription_service, "send_report_email", _stub_send)
    monkeypatch.setattr("app.services.report_pdf_renderer.generate_template_pdf_bytes", _stub_render)
    monkeypatch.setattr("app.services.report_pdf_renderer.fetch_period_words", _stub_words)

    owner_id = await _owner_with_template(db_session, "label")
    from app.models.report_template import ReportSubscriptionRecipient

    for sub_id, locale in (("rpt_sub_label_nl", "nl"), ("rpt_sub_label_xx", "xx")):
        db_session.add(
            ReportSubscription(
                id=sub_id,
                user_id=owner_id,
                name="Monthly",
                recipient_email="r@example.com",
                report_format="pdf",
                template_id="tpl_label",
                period_strategy="previous_month",
                locale=locale,
                day_of_month=1,
                is_active=True,
            )
        )
        db_session.add(
            ReportSubscriptionRecipient(id=f"{sub_id}_r", subscription_id=sub_id, email="r@example.com")
        )
    await db_session.commit()

    for sub_id in ("rpt_sub_label_nl", "rpt_sub_label_xx"):
        subscription = await db_session.get(ReportSubscription, sub_id)
        assert subscription is not None
        await subscription_service.dispatch_subscription_once(
            db=db_session, subscription=subscription, run_date=date(2026, 2, 1), mark_sent=False
        )

    assert [a["locale"] for a in asked] == ["nl", "xx"], "asked in the schedule's language"
    assert asked[0]["from_date"] == date(2026, 1, 1) and asked[0]["to_date"] == date(2026, 1, 31)
    labels = [str(s["period_label"]) for s in seen]
    assert labels[0] == "1–31 januari 2026"
    assert labels[1] == "2026-01-01 – 2026-01-31", "the ISO window when the frontend cannot answer"
