"""The start's one-off repairs run once per version, not at every start (#1528).

The memory prune and the re-sort of the filings from before the 98 % cut walked their tables at
every start to find, after their first pass, nothing; on production the re-sort held the event loop
for 19 s three minutes after a restart. A restart skips them now, and so does a deploy that leaves
the job's revision alone (#1597: the marker held the version the install reports, a new one at
every deploy). A new revision of the job, a database without the marker (a copy restored from
before they ran, the demo's own) and a run that failed run them again.

Each test puts a row the job WOULD act on in place after the first run, so a job that was skipped
and a job that ran and found nothing cannot look alike.
"""
from __future__ import annotations

import logging
from datetime import date

import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.app_setting import AppSetting
from app.models.category_memory import CategoryMemory
from app.models.transaction import Transaction
from app.services import automatic_filing, start_jobs

pytestmark = pytest.mark.asyncio

_WAITING = "cat_uncategorized"


def _old_filing(id_: str) -> Transaction:
    """A guess the engine filed before the cut: the model's answer beside a bank code the cut does
    not trust, which the re-sort sends back as a question."""
    return Transaction(
        id=id_, account_id=None, booking_date=date(2026, 5, 1), amount=-12.0, currency="EUR",
        counterparty_name="Tandu Wexel", category_id="cat_shopping", categorization_source="ml",
        is_manual_override=False,
        raw_payload={"bank_transaction_code": {"description": "SEPA IDEAL TRANSFERS"}},
    )


async def _category_of(db: AsyncSession, tx_id: str) -> str | None:
    db.expire_all()
    row = await db.get(Transaction, tx_id)
    assert row is not None
    return row.category_id


def _engine_lines(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [r.getMessage() for r in caplog.records if "apply_categorization" in r.getMessage()]


async def test_a_restart_or_a_deploy_re_sorts_nothing_and_a_new_revision_does(
    db_session: AsyncSession,
    own_session: None,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    from app.core import version
    from app.main import _scheduled_resort_filings_outside_the_cut

    monkeypatch.setattr(version, "resolve_app_version", lambda _base: "1.0.0+7.g1111111")
    db_session.add(_old_filing("once_first"))
    await db_session.commit()
    with caplog.at_level(logging.INFO, logger="app.services.categorization"):
        await _scheduled_resort_filings_outside_the_cut()             # the first start
    assert await _category_of(db_session, "once_first") == _WAITING
    assert _engine_lines(caplog), "the engine's line is heard, or its absence below proves nothing"

    db_session.add(_old_filing("once_probe"))
    await db_session.commit()
    caplog.clear()
    with caplog.at_level(logging.INFO, logger="app.services.categorization"):
        await _scheduled_resort_filings_outside_the_cut()             # a restart
    assert _engine_lines(caplog) == []
    assert await _category_of(db_session, "once_probe") == "cat_shopping"

    # A DEPLOY (#1597): a new commit, so a new version, and nothing new for this job to do.
    monkeypatch.setattr(version, "resolve_app_version", lambda _base: "1.0.0+8.g2222222")
    with caplog.at_level(logging.INFO, logger="app.services.categorization"):
        await _scheduled_resort_filings_outside_the_cut()             # the start after a deploy
    assert _engine_lines(caplog) == []
    assert await _category_of(db_session, "once_probe") == "cat_shopping"

    job = "resort_filings_outside_the_cut"
    monkeypatch.setitem(start_jobs.JOB_REVISIONS, job, start_jobs.JOB_REVISIONS[job] + 1)
    await _scheduled_resort_filings_outside_the_cut()                 # a new revision of the job
    assert await _category_of(db_session, "once_probe") == _WAITING


async def test_a_restart_does_not_prune_again_and_a_restored_copy_does(
    db_session: AsyncSession, own_session: None
) -> None:
    from app.main import _scheduled_prune_derived_memory

    async def keys() -> set[str]:
        db_session.expire_all()
        return set((await db_session.execute(select(CategoryMemory.key_value))).scalars().all())

    # Memory no hand-filed transaction supports: what the loop the prune repairs left behind.
    db_session.add(CategoryMemory(key_kind="name", key_value="tanduwexel", category_id="cat_shopping"))
    await db_session.commit()
    await _scheduled_prune_derived_memory()                           # the first start
    assert await keys() == set()

    db_session.add(CategoryMemory(key_kind="name", key_value="plimsygrob", category_id="cat_shopping"))
    await db_session.commit()
    await _scheduled_prune_derived_memory()                           # a restart
    assert await keys() == {"plimsygrob"}

    # The marker lives in the database, so a copy restored from before the prune ran carries none.
    await db_session.execute(delete(AppSetting))
    await db_session.commit()
    await _scheduled_prune_derived_memory()
    assert await keys() == set()


async def test_a_run_that_failed_runs_again_at_the_next_start(
    db_session: AsyncSession, own_session: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.main import _scheduled_resort_filings_outside_the_cut

    scan = automatic_filing.filings_outside_the_cut

    async def broken(_session: AsyncSession) -> set[str]:
        raise RuntimeError("the scan fell over")

    db_session.add(_old_filing("once_failed"))
    await db_session.commit()
    monkeypatch.setattr(automatic_filing, "filings_outside_the_cut", broken)
    await _scheduled_resort_filings_outside_the_cut()                 # logged, and no marker
    assert await _category_of(db_session, "once_failed") == "cat_shopping"

    monkeypatch.setattr(automatic_filing, "filings_outside_the_cut", scan)
    await _scheduled_resort_filings_outside_the_cut()                 # the next start
    assert await _category_of(db_session, "once_failed") == _WAITING
