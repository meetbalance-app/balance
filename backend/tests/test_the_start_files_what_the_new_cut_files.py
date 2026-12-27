"""The first start after #1914 files, once, what waited only because the old cut held its bank code.

The cut of #1914 files a dictionary answer beside a tester's BETAALAUTOMAAT, but a row the old
allowlist had already held kept waiting: a sync re-sorts only the rows it touches, and the start's
other re-sort picks filed rows, never held ones. So one start job asks for the rows whose latest
decision waited outside the cut while the cut now files that (stage, code) pair, and sends just those
through the engine. It leaves a row the reader filed, a question the reader closed, a row the model
vetoed and a row whose older decision is the only one that waited; it runs once, a second pass finds
nothing, and the log says that it ran — no figure read off the ledger.

And it waits for the labels (#1926): until a tester's labels measured the cut the engine files by at the
line, at least 50 rows it files and none wrong (#1946), it files nothing of this and does not count as
done, so the start after the measurement lands runs it. Every re-sort waits with it, the salary pass included.
"""
from __future__ import annotations

import logging
from datetime import date, timedelta

import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import now_utc
from app.models.app_setting import AppSetting
from app.models.categorization_governance import CategorizationDecision
from app.models.transaction import Transaction
from app.services import automatic_filing, questions
from app.services.automatic_filing import CUT_ALLOWLIST, held_rows_the_cut_now_files
from app.services.categorization import (
    _propagate_employer_salary,
    apply_categorization,
    recategorize_all,
)
from app.services.category_memory import question_key
from app.services.merchant_lookup import bulk_upsert_aliases
from app.services.start_jobs import done_for_this_version

pytestmark = pytest.mark.asyncio

_WAITING = "cat_uncategorized"
_VETO_KEY = question_key(None, "Quorn Brood", None)
_JOB = "file_what_the_new_cut_files"
# The line (#1946): at least 50 rows the cut files, none wrong. 49 of 49 is too few.
_AT_THE_LINE, _UNDER_THE_LINE = (50, 50), (49, 49)


def _labels_measured(monkeypatch: pytest.MonkeyPatch, measured: dict[str, tuple[int, int]]) -> None:
    """What a tester's labels measured per cut: (rows the cut files, right of them), #1926."""
    monkeypatch.setattr(automatic_filing, "CUTS_ON_THE_LABELS", measured, raising=False)


def _row(id_: str, name: str, code: str | None) -> Transaction:
    return Transaction(
        id=id_, account_id=None, booking_date=date(2026, 9, 3), amount=-8.0, currency="EUR",
        counterparty_name=name, is_manual_override=False,
        raw_payload={"bank_transaction_code": {"description": code}} if code else None,
    )


async def _ledger(db: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    """A tester's ledger as the allowlist left it: every answer beside his codes held."""
    await bulk_upsert_aliases(
        db,
        [(name, "cat_groceries", name.lower(), "name") for name in ("Harlo Brood", "Plimsy Bakker", "Quorn Brood")],
        source="curated",
    )
    rows = [
        _row("card", "Harlo Brood", "BETAALAUTOMAAT"),  # waits only because of the old cut
        _row("ideal", "Harlo Brood", "IDEAL"),  # the iDEAL family waits under the new cut too
        _row("by_hand", "Harlo Brood", "BETAALAUTOMAAT"),  # the reader files it below
        _row("closed", "Plimsy Bakker", "BETAALAUTOMAAT"),  # the reader said "I don't know"
        _row("vetoed", "Quorn Brood", None),  # the model said something else, with certainty
        _row("older", "Zorblat Quim", "BETAALAUTOMAAT"),  # only an older decision waited
        _row("stale", "Harlo Brood", "BETAALAUTOMAAT"),  # its decision predates the reason it waits
    ]
    db.add_all(rows)
    await db.flush()
    assert _VETO_KEY is not None
    with monkeypatch.context() as decided:  # the model switched on, and the cut before the update
        decided.setattr(
            "app.services.categorization.answers_for_veto",
            lambda enabled: {_VETO_KEY: {"category_id": "cat_dining", "certainty": "certain"}},
        )
        decided.setattr(automatic_filing, "CUT", CUT_ALLOWLIST)
        await apply_categorization(db, rows)
        await db.flush()

    # A decision kept from before the cut wrote its reason: the same stage and answer, no `held`.
    stale = (await db.execute(
        select(CategorizationDecision).where(CategorizationDecision.transaction_id == "stale")
    )).scalar_one()
    assert stale.explanation_json["held"] == "outside_cut"
    stale.explanation_json = {"stage": "dictionary"}

    by_hand = await db.get(Transaction, "by_hand")
    assert by_hand is not None
    by_hand.category_id, by_hand.categorization_source, by_hand.is_manual_override = "cat_dining", "manual", True
    closed = question_key(None, "Plimsy Bakker", None)
    assert closed is not None
    await questions.save_state(db, {"closed": {questions.question_id(closed): {"at": "2026-10-01", "kind": "dont_know"}}})
    # A row whose latest decision held the model's guess, beside an older one that held a dictionary
    # answer: only the latest decision speaks for the row.
    policy = (await db.execute(
        select(CategorizationDecision.policy_version_id).where(CategorizationDecision.transaction_id == "card")
    )).scalar_one()
    older = await db.get(Transaction, "older")
    assert older is not None
    older.category_id, older.categorization_source = _WAITING, None
    await db.execute(delete(CategorizationDecision).where(CategorizationDecision.transaction_id == "older"))
    db.add_all([
        CategorizationDecision(
            id="catdec_older_then", transaction_id="older", policy_version_id=policy, stage_name="dictionary",
            chosen_category_id="cat_groceries", confidence=0.9, explanation_json={"held": "outside_cut"},
            decided_at=now_utc() - timedelta(days=3),
        ),
        CategorizationDecision(
            id="catdec_older_now", transaction_id="older", policy_version_id=policy, stage_name="ml",
            chosen_category_id="cat_shopping", confidence=0.7, explanation_json={"held": "outside_cut"},
            decided_at=now_utc(),
        ),
    ])
    await db.commit()


async def _rows(db: AsyncSession) -> dict[str, tuple[str | None, str | None]]:
    db.expire_all()
    return {t.id: (t.category_id, t.categorization_source) for t in (await db.execute(select(Transaction))).scalars()}


async def test_the_selector_picks_only_what_waited_for_the_old_cut(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _ledger(db_session, monkeypatch)
    _labels_measured(monkeypatch, {automatic_filing.CUT: _AT_THE_LINE})
    before = await _rows(db_session)
    assert {k: v for k, v in before.items() if k != "by_hand"} == dict.fromkeys(
        ("card", "ideal", "closed", "vetoed", "older", "stale"), (_WAITING, None)
    )

    assert await held_rows_the_cut_now_files(db_session) == {"card", "stale"}


async def test_the_first_start_files_it_once_and_a_second_pass_finds_nothing(
    db_session: AsyncSession, own_session: None, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    from app.main import (
        _scheduled_file_what_the_new_cut_files,
        _scheduled_resort_filings_outside_the_cut,
    )

    await _ledger(db_session, monkeypatch)
    _labels_measured(monkeypatch, {automatic_filing.CUT: _AT_THE_LINE})
    await _scheduled_resort_filings_outside_the_cut()  # the start's other re-sort picks filed rows only
    before = await _rows(db_session)
    assert before["card"] == (_WAITING, None)

    with caplog.at_level(logging.INFO, logger="app.main"):
        await _scheduled_file_what_the_new_cut_files()  # the first start after the update

    after = await _rows(db_session)
    assert after["card"] == after["stale"] == ("cat_groceries", "dictionary")
    assert await done_for_this_version(db_session, _JOB)
    untouched = set(after) - {"card", "stale"}
    assert {k: after[k] for k in untouched} == {k: before[k] for k in untouched}
    # That it ran, and no figure read off the ledger: the owner's decision of 25 September 2026.
    assert _said(caplog) == [_RAN]

    assert await held_rows_the_cut_now_files(db_session) == set()  # a second pass finds nothing
    caplog.clear()
    with caplog.at_level(logging.INFO, logger="app.main"):
        await _scheduled_file_what_the_new_cut_files()  # a restart: the marker says it ran
    assert _said(caplog) == []
    await db_session.execute(delete(AppSetting))
    await db_session.commit()
    with caplog.at_level(logging.INFO, logger="app.main"):
        await _scheduled_file_what_the_new_cut_files()  # a copy without the marker: it runs, files nothing
    assert await _rows(db_session) == after
    assert _said(caplog) == [_RAN]


@pytest.mark.parametrize(
    "measured",
    [
        pytest.param({}, id="no measurement"),
        pytest.param({automatic_filing.CUT: _UNDER_THE_LINE}, id="under the line"),
        pytest.param({automatic_filing.CUT: (51, 50)}, id="one wrong"),
        pytest.param(
            {cut: _AT_THE_LINE for cut in automatic_filing.CUTS if cut != automatic_filing.CUT},
            id="only the other cuts at the line",
        ),
    ],
)
async def test_until_the_labels_measure_the_cut_at_the_line_the_start_files_nothing_and_is_not_done(
    db_session: AsyncSession, own_session: None, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
    measured: dict[str, tuple[int, int]],
) -> None:
    """#1926: the cut files on a tester's ledger rows the allowlist held, before his labelled rows have
    measured it. Until they have, the rows keep asking, and the job stays undone, so the start after
    the measurement lands files them."""
    from app.main import _scheduled_file_what_the_new_cut_files

    await _ledger(db_session, monkeypatch)
    _labels_measured(monkeypatch, measured)
    before = await _rows(db_session)

    with caplog.at_level(logging.INFO, logger="app.main"):
        await _scheduled_file_what_the_new_cut_files()

    assert await _rows(db_session) == before
    assert not await done_for_this_version(db_session, _JOB)
    assert _said(caplog) == []

    _labels_measured(monkeypatch, {automatic_filing.CUT: _AT_THE_LINE})  # the version that records it
    await _scheduled_file_what_the_new_cut_files()
    after = await _rows(db_session)
    assert after["card"] == after["stale"] == ("cat_groceries", "dictionary")
    assert await done_for_this_version(db_session, _JOB)


@pytest.mark.parametrize(
    "measured",
    [pytest.param({}, id="no measurement"), pytest.param({automatic_filing.CUT: _UNDER_THE_LINE}, id="under the line")],
)
async def test_until_the_labels_measure_the_cut_no_re_sort_files_what_the_allowlist_held(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, measured: dict[str, tuple[int, int]]
) -> None:
    """#1926, the review: the wait held only the start's job. A whole re-sort (the manual one, a force
    sync, the retrain after twenty answers, a reset) filed the same rows by the cut. Until the labels
    measured it, a row the allowlist held keeps asking through every re-sort; a row that arrives is the
    cut's to file (#1914), and at the line a re-sort files the held ones too."""
    await _ledger(db_session, monkeypatch)
    _labels_measured(monkeypatch, measured)
    db_session.add(_row("arrives", "Harlo Brood", "BETAALAUTOMAAT"))
    await db_session.commit()
    before = await _rows(db_session)

    await recategorize_all(db_session)

    after = await _rows(db_session)
    assert after["card"] == after["stale"] == (_WAITING, None)
    assert after["arrives"] == ("cat_groceries", "dictionary")
    assert after["ideal"] == before["ideal"] == (_WAITING, None)  # the iDEAL family: held by both cuts

    _labels_measured(monkeypatch, {automatic_filing.CUT: _AT_THE_LINE})
    assert await held_rows_the_cut_now_files(db_session) == {"card", "stale"}  # still the start's to file
    await recategorize_all(db_session)
    after = await _rows(db_session)
    assert after["card"] == after["stale"] == ("cat_groceries", "dictionary")


async def test_until_the_labels_measure_the_cut_the_salary_pass_files_none_of_what_the_allowlist_held(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#1926: the salary pass of every re-sort asks the cut too. A payment of a confirmed employer that
    the allowlist held beside a code no ledger measured keeps asking until the labels measured the cut;
    one that arrives without a decision is the cut's to file (#1914)."""
    employer = "NL48INGB9000000019"

    def pay(id_: str, day: int, code: str | None, category: str) -> Transaction:
        return Transaction(
            id=id_, account_id=None, booking_date=date(2026, 9, day), amount=3000.0, currency="EUR",
            counterparty_iban=employer, counterparty_name="Vendel Werkhuis", description="SEPA Overboeking",
            is_manual_override=False, category_id=category,
            raw_payload={"bank_transaction_code": {"description": code}} if code else None,
        )

    await bulk_upsert_aliases(db_session, [("Vendel Werkhuis", "cat_income_other", "vendel werkhuis", "name")], source="curated")
    held = pay("held", 3, "GIRO", _WAITING)
    db_session.add_all([pay("paid", 1, None, "cat_salary"), held, pay("arrives", 5, "GIRO", _WAITING)])
    await db_session.flush()
    with monkeypatch.context() as before_the_update:
        before_the_update.setattr(automatic_filing, "CUT", CUT_ALLOWLIST)
        await apply_categorization(db_session, [held])
    await db_session.commit()
    assert (await _rows(db_session))["held"] == (_WAITING, None)

    _labels_measured(monkeypatch, {})
    await _propagate_employer_salary(db_session)
    await db_session.commit()
    rows = await _rows(db_session)
    assert rows["held"] == (_WAITING, None)
    assert rows["arrives"][0] == "cat_salary"

    _labels_measured(monkeypatch, {automatic_filing.CUT: _AT_THE_LINE})
    await _propagate_employer_salary(db_session)
    await db_session.commit()
    assert (await _rows(db_session))["held"][0] == "cat_salary"


_RAN = "Sorted again the transactions that waited only for the old cut's bank codes (#1914)."


def _said(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [r.getMessage() for r in caplog.records if "old cut" in r.getMessage()]


@pytest.mark.parametrize(
    ("measured", "at"),
    [((50, 50), True), ((71, 71), True), ((49, 49), False), ((51, 50), False), ((0, 0), False)],
)
async def test_the_labels_measure_the_cut_at_the_line_from_fifty_rows_with_none_wrong(
    monkeypatch: pytest.MonkeyPatch, measured: tuple[int, int], at: bool
) -> None:
    """#1946, the owner's line of 4 October 2026: 100 % right over at least 50 rows the cut files."""
    _labels_measured(monkeypatch, {automatic_filing.CUT: measured})
    assert automatic_filing.cut_at_the_line() is at
