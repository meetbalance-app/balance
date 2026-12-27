from __future__ import annotations

import io
from datetime import date, datetime

import pytest
from httpx import AsyncClient
from openpyxl import load_workbook
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.auth import AuthUser
from app.models.report_template import ReportSubscription, ReportTemplate
from app.services import report_subscriptions as subscription_service
from app.services.report_mailer import ReportMailDelivery
from app.services.report_pdf_renderer import ReportPdfRenderError
from tests.test_report_templates import _seed_account, _txn

pytestmark = pytest.mark.asyncio

_TEMPLATE_CONFIG = {
    "layout": [{"widgetId": "w1", "x": 0, "y": 0, "w": 6, "h": 4}],
    "widgets": [
        {
            "id": "w1",
            "type": "table",
            "datasource": {
                "key": "cashflow_by_category",
                "dimensions": ["category"],
                "metrics": ["income", "expense", "net"],
                "filters": {},
            },
            "style": {"title": "Spend by category"},
        }
    ],
}


async def _open_api_without_auth(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)


async def _template_for(db: AsyncSession, template_id: str, user_id: int) -> None:
    """Since #734 a schedule is a report: every create in this file needs one to hang on."""
    db.add(
        ReportTemplate(
            id=template_id,
            user_id=user_id,
            name="Cashflow",
            config_json=_TEMPLATE_CONFIG,
            is_system=False,
            is_favorite=False,
        )
    )
    await db.commit()


async def test_report_subscription_crud_and_user_scope(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _open_api_without_auth(monkeypatch)

    db_session.add_all(
        [
            AuthUser(username="reports_owner", password_hash="dummy_hash"),
            AuthUser(username="reports_other", password_hash="dummy_hash"),
        ]
    )
    await db_session.flush()

    user_ids = list((await db_session.execute(select(AuthUser.id).order_by(AuthUser.id))).scalars().all())
    owner_id = user_ids[0]
    other_id = next((user_id for user_id in user_ids if user_id != owner_id), owner_id)
    await _template_for(db_session, "tpl_crud", owner_id)

    create_resp = await client.post(
        "/api/v1/reports/subscriptions",
        json={
            "name": "Monthly board pack",
            "recipient_email": "board@example.com",
            "template_id": "tpl_crud",
            "day_of_month": 12,
            "locale": "nl",
            "report_format": "pdf",
            "is_active": True,
        },
    )
    assert create_resp.status_code == 201, create_resp.text
    created_payload = create_resp.json()
    created_id = created_payload["id"]
    assert created_payload["user_id"] == owner_id

    db_session.add(
        ReportSubscription(
            id="rpt_sub_other",
            user_id=other_id,
            name="Other user subscription",
            recipient_email="other@example.com",
            report_format="pdf",
            locale="nl",
            day_of_month=15,
            is_active=True,
        )
    )
    await db_session.commit()

    list_resp = await client.get("/api/v1/reports/subscriptions")
    assert list_resp.status_code == 200, list_resp.text
    listed = list_resp.json()
    assert len(listed) == 1
    assert listed[0]["id"] == created_id

    update_resp = await client.patch(
        f"/api/v1/reports/subscriptions/{created_id}",
        json={"day_of_month": 28, "is_active": False},
    )
    assert update_resp.status_code == 200, update_resp.text
    updated = update_resp.json()
    assert updated["day_of_month"] == 28
    assert updated["is_active"] is False

    delete_resp = await client.delete(f"/api/v1/reports/subscriptions/{created_id}")
    assert delete_resp.status_code == 200, delete_resp.text
    assert delete_resp.json() == {"deleted": True}


async def test_report_subscription_test_delivery_success(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _open_api_without_auth(monkeypatch)

    db_session.add(AuthUser(username="report_test_owner", password_hash="dummy_hash"))
    await db_session.flush()
    owner_id = (await db_session.execute(select(AuthUser.id))).scalars().first()
    assert owner_id is not None
    await _template_for(db_session, "tpl_digest", owner_id)

    create_resp = await client.post(
        "/api/v1/reports/subscriptions",
        json={
            "name": "Finance digest",
            "recipient_email": "digest@example.com",
            "template_id": "tpl_digest",
            "day_of_month": 1,
        },
    )
    assert create_resp.status_code == 201, create_resp.text
    subscription_id = create_resp.json()["id"]

    async def _stub_dispatch(**kwargs):
        assert kwargs["mark_sent"] is False
        return subscription_service.ReportSubscriptionDispatchResult(
            archive_id="rpt_arc_stub",
            filename="finance-digest.pdf",
            provider="mock-local",
            mocked_delivery=True,
            generated_at=datetime(2026, 6, 11, 8, 30, 0),
        )

    monkeypatch.setattr(
        "app.api.v1.endpoints.reports.report_subscription_service.dispatch_subscription_once",
        _stub_dispatch,
    )

    test_resp = await client.post(f"/api/v1/reports/subscriptions/{subscription_id}/test")
    assert test_resp.status_code == 200, test_resp.text
    payload = test_resp.json()
    assert payload["sent"] is True
    assert payload["archive_id"] == "rpt_arc_stub"
    assert payload["provider"] == "mock-local"
    assert payload["mocked_delivery"] is True

    row = await db_session.get(ReportSubscription, subscription_id)
    assert row is not None
    assert row.last_sent_period is None


async def test_report_subscription_test_delivery_failure_sets_last_error(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _open_api_without_auth(monkeypatch)

    db_session.add(AuthUser(username="report_test_fail_owner", password_hash="dummy_hash"))
    await db_session.flush()
    owner_id = (await db_session.execute(select(AuthUser.id))).scalars().first()
    assert owner_id is not None
    await _template_for(db_session, "tpl_failure", owner_id)

    create_resp = await client.post(
        "/api/v1/reports/subscriptions",
        json={
            "name": "Failure digest",
            "recipient_email": "digest@example.com",
            "template_id": "tpl_failure",
            "day_of_month": 1,
        },
    )
    assert create_resp.status_code == 201, create_resp.text
    subscription_id = create_resp.json()["id"]

    async def _failing_dispatch(**_kwargs):
        raise RuntimeError("simulated report delivery failure")

    monkeypatch.setattr(
        "app.api.v1.endpoints.reports.report_subscription_service.dispatch_subscription_once",
        _failing_dispatch,
    )

    test_resp = await client.post(f"/api/v1/reports/subscriptions/{subscription_id}/test")
    assert test_resp.status_code == 502

    row = await db_session.get(ReportSubscription, subscription_id)
    assert row is not None
    assert row.last_error is not None
    assert "simulated report delivery failure" in row.last_error


async def test_the_dispatcher_hands_the_data_edge_to_the_grace_rule(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Section 24: a schedule whose figures are not all in waits up to three days — THROUGH THE
    DISPATCHER, not only when the rule is called by hand. Measured 13 September (status readers,
    section 24 row 86): the rule had `data_through` since 2 September and the dispatcher never
    passed it, so every schedule went out on its due day."""
    owner = AuthUser(username="grace_owner", password_hash="dummy_hash")
    db_session.add(owner)
    await db_session.flush()
    await _template_for(db_session, "tpl_grace", owner.id)
    account = await _seed_account(db_session, account_id="acc_grace")
    # The ledger reaches the 29th of May; the previous-month window ends on the 31st.
    db_session.add(
        _txn(
            txn_id="grace1",
            account_id=account.id,
            booking_date=date(2026, 5, 29),
            amount=-12.0,
            category_id="cat_groceries",
            counterparty_name="Shop",
        )
    )
    db_session.add(
        ReportSubscription(
            id="rpt_sub_grace",
            user_id=owner.id,
            name="Waits for the data",
            recipient_email="grace@example.com",
            report_format="pdf",
            template_id="tpl_grace",
            locale="nl",
            day_of_month=1,
            is_active=True,
        )
    )
    await db_session.commit()

    called: list[date] = []

    async def _stub_dispatch(**kwargs):
        called.append(kwargs["run_date"])
        return subscription_service.ReportSubscriptionDispatchResult(
            archive_id="rpt_arc_grace",
            filename="grace.pdf",
            provider="mock-local",
            mocked_delivery=True,
            generated_at=datetime(2026, 6, 1, 8, 0, 0),
        )

    monkeypatch.setattr(subscription_service, "dispatch_subscription_once", _stub_dispatch)

    # Due on the 1st, the figures stop two days short: held.
    stats = await subscription_service.dispatch_due_report_subscriptions(
        db_session, run_date=date(2026, 6, 1)
    )
    assert stats["due"] == 0, "the three days of grace hold the send back"
    assert called == []
    # Her three days over: sent regardless, with the refresh moment in the head.
    stats = await subscription_service.dispatch_due_report_subscriptions(
        db_session, run_date=date(2026, 6, 4)
    )
    assert stats["due"] == 1
    # Handed the day it fell due, whose window it carries (#1629): May either way here.
    assert called == [date(2026, 6, 1)]


async def test_dispatch_due_report_subscriptions_marks_sent_and_errors(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner = AuthUser(username="dispatch_owner", password_hash="dummy_hash")
    db_session.add(owner)
    await db_session.flush()
    await _template_for(db_session, "tpl_due", owner.id)

    db_session.add_all(
        [
            ReportSubscription(
                id="rpt_sub_due_ok",
                user_id=owner.id,
                name="Due OK",
                recipient_email="ok@example.com",
                report_format="pdf",
                template_id="tpl_due",
                locale="nl",
                day_of_month=10,
                is_active=True,
            ),
            ReportSubscription(
                id="rpt_sub_due_fail",
                user_id=owner.id,
                name="Due Fail",
                recipient_email="fail@example.com",
                report_format="pdf",
                template_id="tpl_due",
                locale="nl",
                day_of_month=12,
                is_active=True,
            ),
            ReportSubscription(
                id="rpt_sub_not_due",
                user_id=owner.id,
                name="Not Due",
                recipient_email="not-due@example.com",
                report_format="pdf",
                template_id="tpl_due",
                locale="nl",
                day_of_month=25,
                is_active=True,
            ),
            ReportSubscription(
                id="rpt_sub_already_sent",
                user_id=owner.id,
                name="Already Sent",
                recipient_email="sent@example.com",
                report_format="pdf",
                template_id="tpl_due",
                locale="nl",
                day_of_month=1,
                is_active=True,
                last_sent_period="2026-06",
            ),
            # THE OLD PRODUCT'S ROW (#734): a schedule with no report. Switched off with its
            # reason on the first pass, never dispatched, never counted.
            ReportSubscription(
                id="rpt_sub_annual_relic",
                user_id=owner.id,
                name="Annual relic",
                recipient_email="relic@example.com",
                report_format="pdf",
                template_id=None,
                locale="nl",
                day_of_month=1,
                is_active=True,
            ),
        ]
    )
    await db_session.commit()

    called_ids: list[str] = []

    async def _stub_dispatch(**kwargs):
        subscription: ReportSubscription = kwargs["subscription"]
        run_date: date = kwargs["run_date"]
        mark_sent: bool = kwargs["mark_sent"]

        called_ids.append(subscription.id)
        if subscription.id == "rpt_sub_due_fail":
            raise RuntimeError("smtp down")

        if mark_sent:
            subscription.last_sent_at = datetime(2026, 6, 20, 8, 0, 0)
            subscription.last_sent_period = run_date.strftime("%Y-%m")
            subscription.last_error = None

        return subscription_service.ReportSubscriptionDispatchResult(
            archive_id=f"rpt_arc_{subscription.id}",
            filename=f"{subscription.id}.pdf",
            provider="mock-local",
            mocked_delivery=True,
            generated_at=datetime(2026, 6, 20, 8, 0, 0),
        )

    monkeypatch.setattr(subscription_service, "dispatch_subscription_once", _stub_dispatch)

    stats = await subscription_service.dispatch_due_report_subscriptions(
        db_session,
        run_date=date(2026, 6, 20),
    )
    assert stats == {"checked": 4, "due": 2, "sent": 1, "failed": 1, "skipped": 0}
    assert set(called_ids) == {"rpt_sub_due_ok", "rpt_sub_due_fail"}

    relic = await db_session.get(ReportSubscription, "rpt_sub_annual_relic")
    assert relic is not None
    assert relic.is_active is False
    assert relic.last_error is not None and "retired" in relic.last_error

    due_ok = await db_session.get(ReportSubscription, "rpt_sub_due_ok")
    due_fail = await db_session.get(ReportSubscription, "rpt_sub_due_fail")
    not_due = await db_session.get(ReportSubscription, "rpt_sub_not_due")

    assert due_ok is not None
    assert due_ok.last_sent_period == "2026-06"
    assert due_ok.last_error is None

    assert due_fail is not None
    assert due_fail.last_sent_period is None
    assert due_fail.last_error is not None
    assert "smtp down" in due_fail.last_error

    assert not_due is not None
    assert not_due.last_sent_period is None


async def test_subscription_create_validates_template_and_format(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _open_api_without_auth(monkeypatch)
    db_session.add(AuthUser(username="tpl_owner", password_hash="dummy_hash"))
    await db_session.flush()
    owner_id = (await db_session.execute(select(AuthUser.id))).scalars().first()
    db_session.add(
        ReportTemplate(
            id="tpl_sub_1",
            user_id=owner_id,
            name="Cashflow",
            config_json=_TEMPLATE_CONFIG,
            is_system=False,
            is_favorite=False,
        )
    )
    # A SECOND REPORT, because one report may now carry only one schedule (her section 24: "Twee
    # ritmes betekent twee rapporten"). This test is about the FORMAT, so it needs two reports to
    # ask its own question twice.
    db_session.add(
        ReportTemplate(
            id="tpl_sub_2",
            user_id=owner_id,
            name="Cashflow, the other one",
            config_json=_TEMPLATE_CONFIG,
            is_system=False,
            is_favorite=False,
        )
    )
    await db_session.commit()

    # A template subscription may be PDF (headless builder render) or Excel.
    pdf_ok = await client.post(
        "/api/v1/reports/subscriptions",
        json={"name": "pdf", "recipient_email": "a@b.com", "template_id": "tpl_sub_1", "report_format": "pdf"},
    )
    assert pdf_ok.status_code == 201, pdf_ok.text
    assert pdf_ok.json()["report_format"] == "pdf"

    # Unknown / inaccessible template is rejected.
    missing = await client.post(
        "/api/v1/reports/subscriptions",
        json={"name": "x", "recipient_email": "a@b.com", "template_id": "nope", "report_format": "xlsx"},
    )
    assert missing.status_code == 422

    # Annual (no template) must stay PDF.
    annual_xlsx = await client.post(
        "/api/v1/reports/subscriptions",
        json={"name": "x", "recipient_email": "a@b.com", "report_format": "xlsx"},
    )
    assert annual_xlsx.status_code == 422

    ok = await client.post(
        "/api/v1/reports/subscriptions",
        json={
            "name": "Monthly cashflow",
            "recipient_email": "board@example.com",
            "template_id": "tpl_sub_2",
            "report_format": "xlsx",
            "period_strategy": "previous_month",
        },
    )
    assert ok.status_code == 201, ok.text
    body = ok.json()
    assert body["template_id"] == "tpl_sub_2"
    assert body["report_format"] == "xlsx"
    assert body["period_strategy"] == "previous_month"



async def test_one_report_carries_one_schedule(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Her section 24: "Een schema per rapport. Twee ritmes betekent twee rapporten -- en dan is er
    ook iets om ze in het archief uit elkaar te houden."

    WHY IT IS A RULE AND NOT A PREFERENCE. Two schedules on one report produce two mails carrying
    the same title and the same attachment name; nothing in the inbox, and nothing in the archive,
    tells the reader which rhythm produced which. The refusal names the way forward rather than
    only saying no."""
    await _open_api_without_auth(monkeypatch)
    db_session.add(AuthUser(username="one_schedule", password_hash="dummy_hash"))
    await db_session.flush()
    owner_id = (await db_session.execute(select(AuthUser.id))).scalars().first()
    db_session.add(
        ReportTemplate(
            id="tpl_one",
            user_id=owner_id,
            name="Household cashflow",
            config_json=_TEMPLATE_CONFIG,
            is_system=False,
            is_favorite=False,
        )
    )
    await db_session.commit()

    first = await client.post(
        "/api/v1/reports/subscriptions",
        json={
            "name": "Monthly",
            "recipient_email": "a@b.com",
            "template_id": "tpl_one",
            "report_format": "pdf",
            "period_strategy": "previous_month",
        },
    )
    assert first.status_code == 201, first.text

    second = await client.post(
        "/api/v1/reports/subscriptions",
        json={
            "name": "And quarterly",
            "recipient_email": "a@b.com",
            "template_id": "tpl_one",
            "report_format": "pdf",
            "period_strategy": "previous_quarter",
        },
    )
    assert second.status_code == 409, second.text
    assert "already has a schedule" in second.json()["detail"]


async def test_the_three_rhythms_are_the_only_ones_accepted(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The window follows the rhythm and is not a separate choice (section 24).

    `month_to_date` was accepted until 31 August. A month-to-date report sent on the first of the
    month covers one day, and every one after it repeats what the last already said."""
    await _open_api_without_auth(monkeypatch)
    db_session.add(AuthUser(username="rhythms", password_hash="dummy_hash"))
    await db_session.flush()
    owner_id = (await db_session.execute(select(AuthUser.id))).scalars().first()
    db_session.add(
        ReportTemplate(
            id="tpl_rhythm",
            user_id=owner_id,
            name="Cashflow",
            config_json=_TEMPLATE_CONFIG,
            is_system=False,
            is_favorite=False,
        )
    )
    await db_session.commit()

    refused = await client.post(
        "/api/v1/reports/subscriptions",
        json={
            "name": "To date",
            "recipient_email": "a@b.com",
            "template_id": "tpl_rhythm",
            "report_format": "pdf",
            "period_strategy": "month_to_date",
        },
    )
    assert refused.status_code == 422, refused.text


async def test_dispatch_template_subscription_renders_xlsx(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sent: dict[str, object] = {}

    async def _stub_send(**kwargs: object) -> ReportMailDelivery:
        sent.update(kwargs)
        # A mail server that took it: a mail left in the local outbox is not a send (#1629).
        return ReportMailDelivery(provider="smtp", mocked=False)

    monkeypatch.setattr(subscription_service, "send_report_email", _stub_send)

    # THE MAIL'S ONE LINE (her section 24) travels from the frontend's route to the mailer, with
    # the subject's window: the dispatcher asks once and hands both on.
    asked: dict[str, object] = {}

    async def _stub_words(**kwargs: object) -> dict[str, str]:
        asked.update(kwargs)
        return {
            "label": "1–31 January 2026",
            "bodyLine": "Your monthly report from Balance. Figures updated on 15 February 06:12.",
        }

    monkeypatch.setattr("app.services.report_pdf_renderer.fetch_period_words", _stub_words)

    db_session.add(AuthUser(username="disp_owner", password_hash="dummy_hash"))
    await db_session.flush()
    owner_id = (await db_session.execute(select(AuthUser.id))).scalars().first()

    account = await _seed_account(db_session, account_id="acc_disp")
    db_session.add_all(
        [
            _txn(
                txn_id="dt1",
                account_id=account.id,
                booking_date=date(2026, 1, 10),
                amount=2500.0,
                category_id="cat_salary",
                counterparty_name="Employer",
            ),
            _txn(
                txn_id="dt2",
                account_id=account.id,
                booking_date=date(2026, 1, 12),
                amount=-120.0,
                category_id="cat_groceries",
                counterparty_name="Albert Heijn",
            ),
        ]
    )
    db_session.add(
        ReportTemplate(
            id="tpl_disp",
            user_id=owner_id,
            name="Cashflow",
            config_json=_TEMPLATE_CONFIG,
            is_system=False,
            is_favorite=False,
        )
    )
    subscription = ReportSubscription(
        id="rpt_sub_disp",
        user_id=owner_id,
        name="Monthly cashflow",
        recipient_email="board@example.com",
        report_format="xlsx",
        template_id="tpl_disp",
        period_strategy="previous_month",
        locale="en",
        day_of_month=5,
        is_active=True,
    )
    db_session.add(subscription)
    await db_session.commit()

    # Dispatch on 15 Feb → previous_month window = Jan 2026 (covers the seeded txns).
    result = await subscription_service.dispatch_subscription_once(
        db=db_session,
        subscription=subscription,
        run_date=date(2026, 2, 15),
        mark_sent=True,
    )

    assert result.filename.endswith(".xlsx")
    assert result.archive_id is None  # template (xlsx) deliveries are email-only
    # THE WINDOW, not the month it went out in. `last_sent_period` used to hold the calendar
    # month, which is the same string for every rhythm — so one quarter looked unsent again in its
    # second month. See `period_sent_key` and `test_report_subscription_rhythm.py`.
    assert subscription.last_sent_period == "2026-01-01..2026-01-31"
    assert sent["mime_subtype"] == "vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    assert asked["rhythm"] == "previous_month" and asked["locale"] == "en"
    assert asked["generated_at"] is not None
    assert sent["period_label"] == "1–31 January 2026"
    assert sent["body_line"] == (
        "Your monthly report from Balance. Figures updated on 15 February 06:12."
    )

    # The delivered attachment is a valid multi-sheet workbook with the widget's data.
    xlsx_bytes, name = await subscription_service._build_template_xlsx(
        db=db_session, subscription=subscription, run_date=date(2026, 2, 15)
    )
    assert name.endswith(".xlsx")
    workbook = load_workbook(io.BytesIO(xlsx_bytes))
    assert "Overview" in workbook.sheetnames
    assert "Spend by category" in workbook.sheetnames


async def test_dispatch_template_subscription_pdf(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sent: dict[str, object] = {}
    rendered: dict[str, object] = {}

    async def _stub_send(**kwargs: object) -> ReportMailDelivery:
        sent.update(kwargs)
        return ReportMailDelivery(provider="smtp", mocked=False)

    async def _stub_render(**kwargs: object) -> bytes:
        rendered.update(kwargs)
        return b"%PDF-1.4 headless-template-render"

    monkeypatch.setattr(subscription_service, "send_report_email", _stub_send)
    # _build_template_pdf imports generate_template_pdf_bytes from the renderer module at call
    # time, so patch it at the source.
    monkeypatch.setattr(
        "app.services.report_pdf_renderer.generate_template_pdf_bytes", _stub_render
    )

    db_session.add(AuthUser(username="pdf_owner", password_hash="dummy_hash"))
    await db_session.flush()
    owner_id = (await db_session.execute(select(AuthUser.id))).scalars().first()
    db_session.add(
        ReportTemplate(
            id="tpl_pdf",
            user_id=owner_id,
            name="Board pack",
            config_json=_TEMPLATE_CONFIG,
            is_system=False,
            is_favorite=False,
        )
    )
    subscription = ReportSubscription(
        id="rpt_sub_pdf",
        user_id=owner_id,
        name="Board pack PDF",
        recipient_email="board@example.com",
        report_format="pdf",
        template_id="tpl_pdf",
        period_strategy="previous_month",
        locale="en",
        day_of_month=5,
        is_active=True,
    )
    db_session.add(subscription)
    await db_session.commit()

    result = await subscription_service.dispatch_subscription_once(
        db=db_session,
        subscription=subscription,
        run_date=date(2026, 2, 15),
        mark_sent=True,
    )

    # The headless PDF is built, emailed as a PDF, AND archived (unlike the xlsx path).
    assert result.filename.endswith(".pdf")
    assert result.archive_id is not None
    assert sent["mime_subtype"] == "pdf"
    # The renderer received the template's config + the resolved period window (previous month).
    assert rendered["config_json"] == _TEMPLATE_CONFIG
    assert rendered["from_date"] == date(2026, 1, 1)
    assert rendered["to_date"] == date(2026, 1, 31)


async def test_dispatch_template_subscription_pdf_fails_loudly_when_the_render_fails(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A failed headless render FAILS (#734, the owner's decision of 5 September). Until then it
    quietly replaced the PDF with the workbook — the one document without the footnote, the scope
    words and the filter line — and mailed that on the one route nobody watches. Nothing is sent,
    nothing is archived, and the schedule carries the reason."""
    sent: dict[str, object] = {}

    async def _stub_send(**kwargs: object) -> ReportMailDelivery:
        sent.update(kwargs)
        return ReportMailDelivery(provider="mock-local", mocked=True)

    async def _failing_render(**_kwargs: object) -> bytes:
        raise ReportPdfRenderError("PDF renderer returned 500: Executable doesn't exist")

    monkeypatch.setattr(subscription_service, "send_report_email", _stub_send)
    monkeypatch.setattr(
        "app.services.report_pdf_renderer.generate_template_pdf_bytes", _failing_render
    )

    db_session.add(AuthUser(username="fallback_owner", password_hash="dummy_hash"))
    await db_session.flush()
    owner_id = (await db_session.execute(select(AuthUser.id))).scalars().first()

    account = await _seed_account(db_session, account_id="acc_fallback")
    db_session.add(
        _txn(
            txn_id="fb1",
            account_id=account.id,
            booking_date=date(2026, 1, 12),
            amount=-120.0,
            category_id="cat_groceries",
            counterparty_name="Albert Heijn",
        )
    )
    db_session.add(
        ReportTemplate(
            id="tpl_fallback",
            user_id=owner_id,
            name="Board pack",
            config_json=_TEMPLATE_CONFIG,
            is_system=False,
            is_favorite=False,
        )
    )
    subscription = ReportSubscription(
        id="rpt_sub_fallback",
        user_id=owner_id,
        name="Board pack PDF",
        recipient_email="board@example.com",
        report_format="pdf",
        template_id="tpl_fallback",
        period_strategy="previous_month",
        locale="en",
        day_of_month=5,
        is_active=True,
    )
    db_session.add(subscription)
    await db_session.commit()

    with pytest.raises(ReportPdfRenderError):
        await subscription_service.dispatch_subscription_once(
            db=db_session,
            subscription=subscription,
            run_date=date(2026, 2, 15),
            mark_sent=True,
        )
    assert sent == {}, "nothing left the house"

    # And through the scheduled loop the failure is a row in the history with its reason.
    stats = await subscription_service.dispatch_due_report_subscriptions(
        db_session, run_date=date(2026, 2, 15)
    )
    assert stats["failed"] == 1 and stats["sent"] == 0
    assert subscription.last_error is not None and "Executable" in subscription.last_error
    from app.models.report_template import ReportSubscriptionDispatch

    rows = (await db_session.execute(select(ReportSubscriptionDispatch))).scalars().all()
    assert [row.status for row in rows] == ["failed"]
    assert subscription.last_sent_period is None, "a send that failed is not a send that went out"

    # A manual test (mark_sent=False) must NOT silently degrade — it re-raises so the owner
    # learns the PDF renderer is broken (the /test endpoint turns this into a 502 + last_error).
    with pytest.raises(ReportPdfRenderError):
        await subscription_service.dispatch_subscription_once(
            db=db_session,
            subscription=subscription,
            run_date=date(2026, 2, 15),
            mark_sent=False,
        )
