from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.auth import AuthUser
from app.models.report_template import ReportArchive


@pytest.mark.asyncio
async def test_list_report_archives_is_paginated_and_user_scoped(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)

    archive_dir = get_settings().REPORT_ARCHIVE_DIR
    archive_dir.mkdir(parents=True, exist_ok=True)

    db_session.add_all(
        [
            AuthUser(username="archive_owner", password_hash="dummy_hash"),
            AuthUser(username="archive_other", password_hash="dummy_hash"),
        ]
    )
    await db_session.flush()

    user_ids = list((await db_session.execute(select(AuthUser.id).order_by(AuthUser.id))).scalars().all())
    owner_id = user_ids[0]
    other_id = next((user_id for user_id in user_ids if user_id != owner_id), owner_id)

    old_path = archive_dir / "rpt_arc_old.pdf"
    new_path = archive_dir / "rpt_arc_new.pdf"
    other_path = archive_dir / "rpt_arc_other.pdf"
    old_path.write_bytes(b"old")
    new_path.write_bytes(b"new")
    other_path.write_bytes(b"other")

    db_session.add_all(
        [
            ReportArchive(
                id="rpt_arc_old",
                user_id=owner_id,
                filename="old.pdf",
                storage_path=str(old_path),
                created_at=datetime(2026, 6, 1, 8, 0, 0),
            ),
            ReportArchive(
                id="rpt_arc_new",
                user_id=owner_id,
                filename="new.pdf",
                storage_path=str(new_path),
                created_at=datetime(2026, 6, 2, 9, 30, 0),
            ),
            ReportArchive(
                id="rpt_arc_other",
                user_id=other_id,
                filename="other.pdf",
                storage_path=str(other_path),
                created_at=datetime(2026, 6, 3, 10, 0, 0),
            ),
        ]
    )
    await db_session.commit()

    page_one = await client.get("/api/v1/reports/archive?page=1&page_size=1")
    assert page_one.status_code == 200
    payload_one = page_one.json()
    assert payload_one["total"] == 2
    assert payload_one["pages"] == 2
    assert payload_one["items"][0]["id"] == "rpt_arc_new"

    page_two = await client.get("/api/v1/reports/archive?page=2&page_size=1")
    assert page_two.status_code == 200
    payload_two = page_two.json()
    assert payload_two["items"][0]["id"] == "rpt_arc_old"


@pytest.mark.asyncio
async def test_download_report_archive_enforces_ownership(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)

    archive_dir = get_settings().REPORT_ARCHIVE_DIR
    archive_dir.mkdir(parents=True, exist_ok=True)

    db_session.add_all(
        [
            AuthUser(username="download_owner", password_hash="dummy_hash"),
            AuthUser(username="download_other", password_hash="dummy_hash"),
        ]
    )
    await db_session.flush()

    user_ids = list((await db_session.execute(select(AuthUser.id).order_by(AuthUser.id))).scalars().all())
    owner_id = user_ids[0]
    other_id = next((user_id for user_id in user_ids if user_id != owner_id), owner_id)

    owner_path = archive_dir / "rpt_arc_owner_download.pdf"
    other_path = archive_dir / "rpt_arc_other_download.pdf"
    owner_path.write_bytes(b"%PDF-1.4\nown")
    other_path.write_bytes(b"%PDF-1.4\nother")

    db_session.add_all(
        [
            ReportArchive(
                id="rpt_arc_owner_download",
                user_id=owner_id,
                filename="owner.pdf",
                storage_path=str(owner_path),
                created_at=datetime(2026, 6, 3, 11, 0, 0),
            ),
            ReportArchive(
                id="rpt_arc_other_download",
                user_id=other_id,
                filename="other.pdf",
                storage_path=str(other_path),
                created_at=datetime(2026, 6, 3, 12, 0, 0),
            ),
        ]
    )
    await db_session.commit()

    own_resp = await client.get("/api/v1/reports/archive/rpt_arc_owner_download/download")
    assert own_resp.status_code == 200
    assert own_resp.headers["content-type"].startswith("application/pdf")
    assert own_resp.content.startswith(b"%PDF-1.4")
    assert "Balance_Report_2026-06-03.pdf" in own_resp.headers["content-disposition"]

    other_resp = await client.get("/api/v1/reports/archive/rpt_arc_other_download/download")
    assert other_resp.status_code == 404


@pytest.mark.asyncio
async def test_delete_report_archive_removes_file_and_row(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)

    archive_dir = get_settings().REPORT_ARCHIVE_DIR
    archive_dir.mkdir(parents=True, exist_ok=True)

    db_session.add(AuthUser(username="delete_owner", password_hash="dummy_hash"))
    await db_session.flush()

    owner_id = int(await db_session.scalar(select(AuthUser.id).order_by(AuthUser.id).limit(1)) or 0)

    archive_path = archive_dir / "rpt_arc_delete_me.pdf"
    archive_path.write_bytes(b"to-delete")

    db_session.add(
        ReportArchive(
            id="rpt_arc_delete_me",
            user_id=owner_id,
            filename="delete-me.pdf",
            storage_path=str(archive_path),
            created_at=datetime(2026, 6, 4, 10, 0, 0),
        )
    )
    await db_session.commit()

    resp = await client.delete("/api/v1/reports/archive/rpt_arc_delete_me")
    assert resp.status_code == 200
    assert resp.json() == {"deleted": True}

    assert not archive_path.exists()
    row = await db_session.scalar(select(ReportArchive).where(ReportArchive.id == "rpt_arc_delete_me"))
    assert row is None


@pytest.mark.asyncio
async def test_share_archived_report_sends_email_for_owner_only(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    captured: dict[str, str] = {}

    async def _mock_send_report_email(**kwargs):
        captured["recipient"] = kwargs["recipient_email"]
        captured["attachment_name"] = kwargs["attachment_name"]
        return SimpleNamespace(provider="mock-local", mocked=True)

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)
    monkeypatch.setattr("app.api.v1.endpoints.reports.send_report_email", _mock_send_report_email)

    archive_dir = get_settings().REPORT_ARCHIVE_DIR
    archive_dir.mkdir(parents=True, exist_ok=True)

    db_session.add_all(
        [
            AuthUser(username="share_owner", password_hash="dummy_hash"),
            AuthUser(username="share_other", password_hash="dummy_hash"),
        ]
    )
    await db_session.flush()

    user_ids = list((await db_session.execute(select(AuthUser.id).order_by(AuthUser.id))).scalars().all())
    owner_id = user_ids[0]
    other_id = next((user_id for user_id in user_ids if user_id != owner_id), owner_id)

    owner_path = archive_dir / "rpt_arc_share_owner.pdf"
    other_path = archive_dir / "rpt_arc_share_other.pdf"
    owner_path.write_bytes(b"share-owner")
    other_path.write_bytes(b"share-other")

    db_session.add_all(
        [
            ReportArchive(
                id="rpt_arc_share_owner",
                user_id=owner_id,
                filename="share-owner.pdf",
                storage_path=str(owner_path),
                created_at=datetime(2026, 6, 5, 9, 0, 0),
            ),
            ReportArchive(
                id="rpt_arc_share_other",
                user_id=other_id,
                filename="share-other.pdf",
                storage_path=str(other_path),
                created_at=datetime(2026, 6, 5, 10, 0, 0),
            ),
        ]
    )
    await db_session.commit()

    own_resp = await client.post(
        "/api/v1/reports/archive/rpt_arc_share_owner/share",
        json={
            "recipient_email": "board@example.com",
            "message": "Please review",
        },
    )
    assert own_resp.status_code == 200
    assert own_resp.json()["mocked_delivery"] is True
    assert captured["recipient"] == "board@example.com"
    assert captured["attachment_name"].endswith(".pdf")

    other_resp = await client.post(
        "/api/v1/reports/archive/rpt_arc_share_other/share",
        json={
            "recipient_email": "board@example.com",
        },
    )
    assert other_resp.status_code == 404


@pytest.mark.asyncio
async def test_an_archived_report_keeps_the_name_the_reader_gave_it(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An archived report is filed under its own name, in its own script.

    The only label a row carried was reverse-engineered from the on-disk filename, and that
    filename is a slug: `_safe_filename_base` replaces every run of non-`[a-z0-9]` with a dash,
    so a name written in any script but Latin leaves nothing behind. The Greek, Japanese and
    Bulgarian household-cashflow presets all collapse to exactly "balance-report", and the vault
    title-cases that back into "Balance Report" — so in a 22-locale app a reader's entire archive
    is one repeated English phrase, and two runs of one template over different periods are the
    same row twice.
    """

    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)

    db_session.add(AuthUser(username="archive_named", password_hash="dummy_hash"))
    await db_session.flush()
    owner_id = (await db_session.execute(select(AuthUser.id))).scalars().first()

    from app.services.report_archives import archive_report_pdf

    # Greek, because it is the case the slug destroys completely rather than merely mangles.
    name = "Ταμειακή ροή νοικοκυριού"
    archive = await archive_report_pdf(
        db=db_session,
        user_id=owner_id,
        pdf_bytes=b"%PDF-1.4 archived",
        requested_file_name=name,
    )
    await db_session.commit()

    # THE INSTRUMENT: the filename really did lose the name, so the assertion below is about the
    # stored title and not about a slug that happened to survive.
    assert archive.filename.startswith("balance-report-"), (
        f"the slug kept something after all ({archive.filename}); this test is measuring the "
        "wrong thing"
    )

    resp = await client.get("/api/v1/reports/archive")
    assert resp.status_code == 200, resp.text
    row = resp.json()["items"][0]
    assert row["title"] == name


async def test_a_print_carries_its_window_size_and_report_and_the_register_reads_them(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Her section 16: the register shows the window a print covered, its size in pages, and the
    report it came from — with that report's description under the name and the rhythm of an
    active schedule behind it. The page count is read off the PDF's own bytes."""
    from datetime import date

    from app.models.report_template import ReportSubscription, ReportTemplate
    from app.services.report_archives import archive_report_pdf, pdf_page_count

    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)

    db_session.add(AuthUser(username="archive_register", password_hash="dummy_hash"))
    await db_session.flush()
    owner_id = (await db_session.execute(select(AuthUser.id))).scalars().first()
    db_session.add(
        ReportTemplate(
            id="tpl_register",
            user_id=owner_id,
            name="Kwartaal voor de boekhouder",
            description="Zonder tegenpartijen, met de resultaatstaat vooraan",
            config_json={"layout": [], "widgets": []},
            is_system=False,
            is_favorite=False,
        )
    )
    db_session.add(
        ReportSubscription(
            id="sub_register",
            user_id=owner_id,
            name="Kwartaal voor de boekhouder",
            recipient_email="a@b.com",
            report_format="pdf",
            template_id="tpl_register",
            period_strategy="previous_quarter",
            locale="nl",
            day_of_month=1,
            is_active=True,
        )
    )
    await db_session.commit()

    # A page tree the way Chromium writes one: the root's Count is the total, a kid counts its own.
    pdf = (
        b"%PDF-1.4\n1 0 obj << /Type /Pages /Kids [2 0 R] /Count 3 >> endobj\n"
        b"2 0 obj << /Type /Pages /Parent 1 0 R /Kids [3 0 R 4 0 R 5 0 R] /Count 3 >> endobj\n"
        b"3 0 obj << /Type /Page >> endobj 4 0 obj << /Type /Page >> endobj "
        b"5 0 obj << /Type /Page >> endobj\n"
    )
    assert pdf_page_count(pdf) == 3
    assert pdf_page_count(b"%PDF-1.7 no page tree here") is None

    archive = await archive_report_pdf(
        db=db_session,
        user_id=owner_id,
        pdf_bytes=pdf,
        requested_file_name="Kwartaal voor de boekhouder",
        period_from=date(2026, 4, 1),
        period_to=date(2026, 6, 30),
        template_id="tpl_register",
    )
    await db_session.commit()
    assert archive.pages == 3

    resp = await client.get("/api/v1/reports/archive")
    assert resp.status_code == 200, resp.text
    row = resp.json()["items"][0]
    assert row["period_from"] == "2026-04-01"
    assert row["period_to"] == "2026-06-30"
    assert row["pages"] == 3
    assert row["template_name"] == "Kwartaal voor de boekhouder"
    assert row["description"] == "Zonder tegenpartijen, met de resultaatstaat vooraan"
    assert row["schedule"] == "previous_quarter"

    # Searching narrows on the print's own name, and a miss is an empty page, not an error.
    hit = await client.get("/api/v1/reports/archive", params={"q": "boekhouder"})
    assert hit.status_code == 200 and hit.json()["total"] == 1
    miss = await client.get("/api/v1/reports/archive", params={"q": "vakantie"})
    assert miss.status_code == 200 and miss.json()["total"] == 0


async def test_a_percent_or_an_underscore_in_the_archive_search_is_a_character_not_a_wildcard(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """SECURITY.md promises LIKE-wildcard escaping (#2022): "100%" found "1000" as well, and
    "q_1" found "q-1"."""

    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)
    db_session.add(AuthUser(username="archive_search", password_hash="dummy_hash"))
    await db_session.flush()
    owner_id = (await db_session.execute(select(AuthUser.id))).scalars().first()
    titles = {
        "rpt_pct": "Budget 100% met",
        "rpt_thousand": "Budget 1000 euro",
        "rpt_q1": "Kwartaal q_1",
        "rpt_q_dash": "Kwartaal q-1",
    }
    db_session.add_all(
        [
            ReportArchive(id=rid, user_id=owner_id, filename=f"{rid}.pdf", storage_path=f"/nowhere/{rid}.pdf", title=title)
            for rid, title in titles.items()
        ]
    )
    await db_session.commit()

    percent = await client.get("/api/v1/reports/archive", params={"q": "100%"})
    assert [item["id"] for item in percent.json()["items"]] == ["rpt_pct"]
    underscore = await client.get("/api/v1/reports/archive", params={"q": "q_1"})
    assert [item["id"] for item in underscore.json()["items"]] == ["rpt_q1"]


async def test_a_print_naming_a_report_that_is_not_the_readers_files_under_none(
    db_session: AsyncSession,
) -> None:
    """The archive row's foreign key must never fail an INSERT after the PDF is rendered, so a
    report the reader does not own — or one that no longer exists — is dropped, not written."""
    from app.api.v1.endpoints.reports import _owned_template_id
    from app.models.report_template import ReportTemplate

    db_session.add(AuthUser(username="owner_a", password_hash="dummy_hash"))
    db_session.add(AuthUser(username="owner_b", password_hash="dummy_hash"))
    await db_session.flush()
    ids = (await db_session.execute(select(AuthUser.id).order_by(AuthUser.id))).scalars().all()
    a, b = ids[-2], ids[-1]
    db_session.add(
        ReportTemplate(
            id="tpl_of_b", user_id=b, name="B's", config_json={"layout": [], "widgets": []},
            is_system=False, is_favorite=False,
        )
    )
    db_session.add(
        ReportTemplate(
            id="tpl_balance", user_id=b, name="Balance's", config_json={"layout": [], "widgets": []},
            is_system=True, is_favorite=False,
        )
    )
    await db_session.commit()

    assert await _owned_template_id(db_session, user_id=a, template_id="tpl_of_b") is None
    assert await _owned_template_id(db_session, user_id=a, template_id="tpl_gone") is None
    assert await _owned_template_id(db_session, user_id=a, template_id=None) is None
    assert await _owned_template_id(db_session, user_id=a, template_id="tpl_balance") == "tpl_balance"
    assert await _owned_template_id(db_session, user_id=b, template_id="tpl_of_b") == "tpl_of_b"


async def test_open_serves_the_print_inline_and_download_still_saves_it(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Her `Openen` shows the PDF in a tab; `Download` keeps saving it. Same bytes, one header."""
    from app.services.report_archives import archive_report_pdf

    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)
    db_session.add(AuthUser(username="archive_inline", password_hash="dummy_hash"))
    await db_session.flush()
    owner_id = (await db_session.execute(select(AuthUser.id))).scalars().first()
    archive = await archive_report_pdf(
        db=db_session,
        user_id=owner_id,
        pdf_bytes=b"%PDF-1.4 inline",
        requested_file_name="Kwartaal",
    )
    await db_session.commit()

    shown = await client.get(f"/api/v1/reports/archive/{archive.id}/download", params={"inline": "true"})
    assert shown.status_code == 200, shown.text
    assert shown.headers["content-disposition"].startswith("inline;")
    saved = await client.get(f"/api/v1/reports/archive/{archive.id}/download")
    assert saved.headers["content-disposition"].startswith("attachment;")
    assert shown.content == saved.content == b"%PDF-1.4 inline"
