"""A hosted scheduled send is bounded as a whole and mails only the schedule as it stands (#2322).

WHAT WAS WRONG. The pass started no PDF send past its deadline, but a send that started just before
it still built its data, waited out a busy renderer and printed with no end of its own. The template
was read once, before the retries, so an edit saved during a wait did not print; and a schedule the
owner switched off, deleted or gave another report while its PDF printed was mailed all the same.

WHAT THESE PIN. The data and the print together end within the grace past the deadline, or the
send fails as out of time; each attempt reads the template afresh; after the print the schedule is
read again, and a changed one is skipped, unmailed and unrecorded, and counted as skipped.
"""

from __future__ import annotations

import asyncio
import time
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models.base import Base
from app.models.report_template import ReportSubscription, ReportSubscriptionDispatch
from app.services import report_pdf_renderer, report_subscriptions
from app.services.report_pdf_renderer import HostedRendererError
from app.services.report_subscriptions import ScheduleChangedWhilePrinting
from tests.test_hosted_report_renderer import _due_pdf, _patience

PDF = b"%PDF-1.7 scheduled"
RUN_DATE = date(2026, 6, 20)


def _no_waits(monkeypatch: pytest.MonkeyPatch, during: Any = None) -> None:
    async def _sleep(_seconds: float) -> None:
        if during is not None:
            await during()

    monkeypatch.setattr(report_subscriptions.asyncio, "sleep", _sleep)


@pytest.mark.asyncio
@pytest.mark.parametrize("grace", [0.05, 30.0], ids=["past the grace", "control: within it"])
async def test_a_print_past_the_grace_fails_as_out_of_time(
    monkeypatch: pytest.MonkeyPatch, db_session: Any, grace: float
) -> None:
    await _due_pdf(db_session, "rpt_slow")
    subscription = await db_session.get(ReportSubscription, "rpt_slow")

    async def _slow_print(**_kwargs: Any) -> bytes:
        await asyncio.sleep(0.5)  # the data and the renderer's answer, slower than the grace
        return PDF

    monkeypatch.setattr(report_pdf_renderer, "generate_template_pdf_bytes", _slow_print)
    monkeypatch.setattr(report_subscriptions, "_HOSTED_PRINT_GRACE_SECONDS", grace)
    started = time.monotonic()

    if grace < 0.5:
        with pytest.raises(TimeoutError, match="ran out of time while this report printed"):
            await report_subscriptions._build_template_pdf(
                db=db_session, subscription=subscription, run_date=RUN_DATE, patience=_patience(seconds=0)
            )
        assert time.monotonic() - started < 0.4, "cut at the grace, not at the print's own end"
    else:
        pdf, _name = await report_subscriptions._build_template_pdf(
            db=db_session, subscription=subscription, run_date=RUN_DATE, patience=_patience(seconds=0)
        )
        assert pdf == PDF


@pytest.mark.asyncio
async def test_a_cut_inside_a_query_leaves_the_session_fit_to_record_the_failure(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # A file, as the app runs it: a cut query costs the session its connection, and the shared
    # in-memory test database would go with it.
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'balance.db'}")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as db:
            await _due_pdf(db, "rpt_cut")
            subscription = await db.get(ReportSubscription, "rpt_cut")

            async def _print_in_a_query(**_kwargs: Any) -> bytes:
                # The data, gathered in a query still running when the grace ends.
                await db.execute(
                    text(
                        "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < 3000000) "
                        "SELECT SUM(i) FROM n"
                    )
                )
                return PDF

            monkeypatch.setattr(report_pdf_renderer, "generate_template_pdf_bytes", _print_in_a_query)
            monkeypatch.setattr(report_subscriptions, "_HOSTED_PRINT_GRACE_SECONDS", 0.01)

            with pytest.raises(TimeoutError, match="ran out of time while this report printed"):
                await report_subscriptions._build_template_pdf(
                    db=db, subscription=subscription, run_date=RUN_DATE, patience=_patience(seconds=0)
                )

            await report_subscriptions.record_failed_dispatch(db, subscription, run_date=RUN_DATE, error="cut")
            await db.commit()
            rows = (await db.execute(select(ReportSubscriptionDispatch))).scalars().all()
            assert [row.subscription_id for row in rows] == ["rpt_cut"]
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_each_attempt_reads_the_template_afresh(monkeypatch: pytest.MonkeyPatch, db_session: Any) -> None:
    await _due_pdf(db_session, "rpt_edited")
    subscription = await db_session.get(ReportSubscription, "rpt_edited")
    printed: list[str] = []

    async def _print(**kwargs: Any) -> bytes:
        printed.append(kwargs["config_json"]["widgets"][0]["style"]["title"])
        if len(printed) == 1:
            raise HostedRendererError("x", reason="busy", code="queue_full")
        return PDF

    async def _owner_edits() -> None:
        await db_session.execute(
            text(
                "UPDATE report_templates SET config_json = json_set(config_json, "
                "'$.widgets[0].style.title', 'Edited') WHERE id = 'tpl_spread'"
            )
        )
        await db_session.commit()

    monkeypatch.setattr(report_pdf_renderer, "generate_template_pdf_bytes", _print)
    _no_waits(monkeypatch, during=_owner_edits)

    pdf, _name = await report_subscriptions._build_template_pdf(
        db=db_session, subscription=subscription, run_date=RUN_DATE, patience=_patience()
    )

    assert pdf == PDF
    assert printed == ["Spend by category", "Edited"], "the retry prints the template as saved now"


_CHANGES = {
    "switched off": "UPDATE report_subscriptions SET is_active = 0 WHERE id = 'rpt_changed'",
    "deleted": "DELETE FROM report_subscriptions WHERE id = 'rpt_changed'",
    "another format": "UPDATE report_subscriptions SET report_format = 'xlsx' WHERE id = 'rpt_changed'",
    "another report": "UPDATE report_subscriptions SET template_id = 'tpl_other' WHERE id = 'rpt_changed'",
    "another period": "UPDATE report_subscriptions SET period_strategy = 'previous_quarter' WHERE id = 'rpt_changed'",
    "another language": "UPDATE report_subscriptions SET locale = 'en' WHERE id = 'rpt_changed'",
    "another name": "UPDATE report_subscriptions SET name = 'Renamed' WHERE id = 'rpt_changed'",
}


@pytest.mark.asyncio
@pytest.mark.parametrize("change", [*_CHANGES, None], ids=[*_CHANGES, "control: unchanged"])
async def test_a_schedule_changed_while_it_printed_is_not_mailed(
    monkeypatch: pytest.MonkeyPatch, db_session: Any, change: str | None
) -> None:
    await _due_pdf(db_session, "rpt_changed")
    if change == "another report":
        await db_session.execute(
            text(
                "INSERT INTO report_templates (id, user_id, name, config_json, is_system, is_favorite) "
                "SELECT 'tpl_other', user_id, 'Other', config_json, 0, 0 FROM report_templates "
                "WHERE id = 'tpl_spread'"
            )
        )
        await db_session.commit()
    subscription = await db_session.get(ReportSubscription, "rpt_changed")
    mailed: list[str] = []

    async def _print(**_kwargs: Any) -> bytes:
        if change is not None:
            # The owner's own write, beside the pass's session, while the PDF prints.
            await db_session.execute(text(_CHANGES[change]))
            await db_session.commit()
        return PDF

    async def _mail(**kwargs: Any) -> Any:
        mailed.append(kwargs["recipient_email"])
        return SimpleNamespace(mocked=False, provider="smtp")

    async def _words(**_kwargs: Any) -> None:
        return None

    async def _archive(**_kwargs: Any) -> Any:
        return SimpleNamespace(id="arc_1")

    monkeypatch.setattr(report_pdf_renderer, "generate_template_pdf_bytes", _print)
    monkeypatch.setattr(report_pdf_renderer, "fetch_period_words", _words)
    monkeypatch.setattr(report_subscriptions, "send_report_email", _mail)
    monkeypatch.setattr(report_subscriptions, "archive_report_pdf", _archive)

    async def _send() -> Any:
        return await report_subscriptions.dispatch_subscription_once(
            db=db_session, subscription=subscription, run_date=RUN_DATE, mark_sent=True, patience=_patience()
        )

    if change is None:
        await _send()
        assert mailed == ["owner@example.com"]
        return
    with pytest.raises(ScheduleChangedWhilePrinting):
        await _send()
    assert mailed == []
    assert (await db_session.execute(select(ReportSubscriptionDispatch))).scalars().all() == []


@pytest.mark.asyncio
async def test_the_pass_counts_a_schedule_changed_while_it_printed_as_skipped(
    monkeypatch: pytest.MonkeyPatch, db_session: Any
) -> None:
    await _due_pdf(db_session, "rpt_kept", "rpt_changed")

    async def _dispatch(**kwargs: Any) -> None:
        if kwargs["subscription"].id == "rpt_changed":
            raise ScheduleChangedWhilePrinting("The schedule changed while it printed")

    _no_waits(monkeypatch)
    monkeypatch.setattr("app.services.report_pdf_renderer.hosted_renderer_in_use", lambda: True)
    monkeypatch.setattr(report_subscriptions, "dispatch_subscription_once", _dispatch)

    stats = await report_subscriptions.dispatch_due_report_subscriptions(db_session, run_date=RUN_DATE)

    assert (stats["sent"], stats["failed"], stats["skipped"]) == (1, 0, 1)
    assert stats["due"] == stats["sent"] + stats["failed"] + stats["skipped"]
    changed = await db_session.get(ReportSubscription, "rpt_changed")
    assert changed is not None and changed.last_error is None, "a skip is no failure"
    assert (await db_session.execute(select(ReportSubscriptionDispatch))).scalars().all() == []
