"""Balance files on its own only inside the 98 % cut, on every path #1354 found, in one ledger.

Since #1310 the engine files a row itself only where the pair that decided it (the stage, and the
bank's own code beside it) measured 98 % right; everything else waits in Uncategorized as a
question. Four paths filed around that: the salary pass, "Back to automatic", the memory's own
passes over a filing saved with "don't remember", and the filings from before the cut. Each has a
test of its own; this is the issue's acceptance test, which walks all four on one ledger, runs the
full re-sort, and checks the invariant over every row rather than path by path.

Three more were found after: the salary pass re-filed what a rule of the reader's had filed (now in
the ledger below), "Back to automatic" decided the row before the reader's other filings were
learned again, and the memory's passes over hand-filed rows learned a split. The last two have
tests of their own.
"""
from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.categorization_governance import CategorizationDecision
from app.models.category_memory import CategoryMemory
from app.models.rule import Rule
from app.models.transaction import Transaction
from app.services.automatic_filing import (
    TRUSTED_PAIRS,
    filings_outside_the_cut,
    reader_taught,
    transaction_code,
)
from app.services.categorization import apply_categorization, recategorize_all
from app.services.category_memory import (
    bootstrap_from_consistent_history,
    bootstrap_from_overrides,
    remember_override,
)
from app.services.merchant_lookup import learn_merchant_alias

pytestmark = pytest.mark.asyncio

# A bank code the cut does not trust: every guess beside it is a question.
_OUTSIDE = "SEPA IDEAL TRANSFERS"
_WAITING = "cat_uncategorized"


def _row(
    id_: str,
    name: str,
    *,
    amount: float = -12.0,
    description: str | None = None,
    code: str | None = _OUTSIDE,
    category: str | None = None,
    source: str | None = None,
) -> Transaction:
    return Transaction(
        id=id_, account_id=None, booking_date=date(2026, 5, 1), amount=amount, currency="EUR",
        counterparty_name=name, description=description, category_id=category,
        categorization_source=source, is_manual_override=False,
        raw_payload={"bank_transaction_code": {"description": code}} if code else None,
    )


async def _patch(client: AsyncClient, tx_id: str, body: dict[str, object]) -> None:
    r = await client.patch(f"/api/v1/transactions/{tx_id}", json=body)
    assert r.status_code == 200, r.text


async def _taught_by_the_reader(db: AsyncSession, row: Transaction) -> bool:
    """Whether the row's latest decision is an answer the reader taught: the one thing the source
    column cannot say, for a dictionary answer from the reader's own alias."""
    decisions = (await db.execute(
        select(CategorizationDecision).where(CategorizationDecision.transaction_id == row.id)
    )).scalars().all()
    if not decisions:
        return False
    latest = max(decisions, key=lambda d: (d.decided_at, d.id))
    detail = next(
        (
            step.get("detail")
            for step in latest.explanation_json.get("stage_trace", [])
            if step.get("stage") == latest.stage_name and step.get("matched")
        ),
        None,
    )
    return reader_taught(latest.stage_name, detail)


async def test_after_a_full_re_sort_only_what_the_cut_trusts_or_the_reader_taught_is_filed(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    # 1. THE SALARY PASS. A rule confirms the employer; the other two paychecks carry no keyword.
    #    The one beside a code outside the cut waits; the statement row (no code) is filed. A second
    #    rule of the reader's files the holiday pay as other income, and the pass leaves it there.
    db_session.add(Rule(pattern=r"salaris", match_field="description", category_id="cat_salary", priority=10))
    db_session.add(
        Rule(pattern=r"vakantiegeld", match_field="description", category_id="cat_income_other", priority=10)
    )
    db_session.add_all([
        _row("sal_kw", "Vrelmop Bouw BV", amount=3000.0, description="Salaris mei", code=None),
        _row("sal_held", "Vrelmop Bouw BV", amount=3000.0, description="SEPA Overboeking"),
        _row("sal_plain", "Vrelmop Bouw BV", amount=3000.0, description="SEPA Overboeking", code=None),
        _row("sal_holiday", "Vrelmop Bouw BV", amount=2500.0, description="Vakantiegeld 2026", code=None),
    ])
    # 2. "BACK TO AUTOMATIC" on a guess from before the cut, with a sibling the correction moved.
    db_session.add_all([
        _row("bta_reset", "Quorvex Blim", category="cat_groceries", source="ml"),
        _row("bta_sibling", "Quorvex Blim"),
    ])
    # 3. "DON'T REMEMBER": a row filed that way, a sibling nobody filed, and a row filed by hand and
    #    then sent back to automatic, which rebuilds the memory from the other hand-filed rows.
    db_session.add_all([
        _row("dr_declined", "Snarfel Ootka"),
        _row("dr_sibling", "Snarfel Ootka"),
        _row("dr_undone", "Snarfel Ootka", category=_WAITING),
    ])
    # 4. AN OLD FILING: the model's guess, filed before the cut existed.
    db_session.add(_row("old_model", "Tandu Wexel", category="cat_shopping", source="ml"))
    await db_session.commit()

    await _patch(client, "bta_reset", {"category_id": "cat_dining"})
    await _patch(client, "bta_reset", {"reset_to_default": True})
    r = await client.post(
        "/api/v1/transactions/bulk-categorize",
        json={"transaction_ids": ["dr_declined"], "category_id": "cat_groceries", "remember": False},
    )
    assert r.status_code == 200, r.text
    await _patch(client, "dr_undone", {"category_id": "cat_groceries"})
    await _patch(client, "dr_undone", {"reset_to_default": True})
    assert "old_model" in await filings_outside_the_cut(db_session)

    await bootstrap_from_overrides(db_session)
    await bootstrap_from_consistent_history(db_session)
    await db_session.commit()
    await recategorize_all(db_session)
    db_session.expire_all()

    rows = {row.id: row for row in (await db_session.execute(select(Transaction))).scalars().all()}
    for tx_id in ("sal_held", "bta_reset", "bta_sibling", "dr_sibling", "dr_undone", "old_model"):
        assert rows[tx_id].category_id == _WAITING, f"{tx_id} should wait as a question"
    assert rows["sal_plain"].category_id == "cat_salary"  # inside the cut, so the pass still files it
    # a row the reader's rule filed keeps that rule's category: the pass took it for its own guess
    assert (rows["sal_holiday"].category_id, rows["sal_holiday"].categorization_source) == (
        "cat_income_other",
        "rule",
    )
    for row in rows.values():
        if row.is_manual_override or row.category_id in (None, _WAITING):
            continue
        pair = (row.categorization_source, transaction_code(row.raw_payload))
        assert pair in TRUSTED_PAIRS or await _taught_by_the_reader(db_session, row), (
            f"{row.id} filed outside the cut: {pair}"
        )
    memory = (await db_session.execute(select(CategoryMemory))).scalars().all()
    assert not [m for m in memory if "snarfel" in (m.key_value or "")], "learned from a declined filing"
    assert await filings_outside_the_cut(db_session) == set()


async def test_the_readers_own_alias_stays_filed_so_a_second_start_finds_none(
    db_session: AsyncSession,
) -> None:
    """The selector re-sorts the old guess and leaves both the trusted pair and the reader's alias
    filed. The alias filing sits outside the cut by its columns alone; only its decision says whose
    it is, and without reading it every start would re-sort that row again."""
    db_session.add_all([
        _row("sel_old", "Tandu Wexel", category="cat_shopping", source="ml"),
        _row("sel_inside", "Plimsy Grob", code=None, category="cat_groceries", source="dictionary"),
        _row("sel_taught", "Yarrow Fenk"),
    ])
    await db_session.flush()
    await learn_merchant_alias(db_session, "Yarrow Fenk", None, "cat_dining")
    taught = await db_session.get(Transaction, "sel_taught")
    assert taught is not None
    await apply_categorization(db_session, [taught])
    await db_session.commit()
    assert taught.category_id == "cat_dining" and taught.categorization_source == "dictionary"

    assert await filings_outside_the_cut(db_session) == {"sel_old"}
    await recategorize_all(db_session, transaction_ids={"sel_old"})
    assert await filings_outside_the_cut(db_session) == set()


async def test_the_start_up_job_sends_an_old_filing_back_to_the_questions(
    db_session: AsyncSession, own_session: None
) -> None:
    from app.main import _scheduled_resort_filings_outside_the_cut

    db_session.add(_row("job_old", "Tandu Wexel", category="cat_shopping", source="ml"))
    await db_session.commit()

    await _scheduled_resort_filings_outside_the_cut()

    db_session.expire_all()
    row = await db_session.get(Transaction, "job_old")
    assert row is not None and row.category_id == _WAITING


async def test_back_to_automatic_files_the_row_as_the_next_re_sort_would(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """"Back to automatic" asked the engine while the memory and the aliases were forgotten, and only
    then rebuilt what the reader's other hand-filed rows of the counterparty say. The row waited as a
    question, and the next re-sort filed it after all, under the reader's other filing. It now reads
    what the rebuild says, as that re-sort does."""
    db_session.add_all([_row("bta_kept", "Worbly Tesk"), _row("bta_back", "Worbly Tesk")])
    await db_session.commit()
    await _patch(client, "bta_kept", {"category_id": "cat_dining"})
    await _patch(client, "bta_back", {"category_id": "cat_dining"})

    await _patch(client, "bta_back", {"reset_to_default": True})

    db_session.expire_all()
    row = await db_session.get(Transaction, "bta_back")
    assert row is not None and not row.is_manual_override
    after_the_reset = (row.category_id, row.categorization_source)
    await recategorize_all(db_session, transaction_ids={"bta_back"})
    db_session.expire_all()
    row = await db_session.get(Transaction, "bta_back")
    assert row is not None
    assert after_the_reset == (row.category_id, row.categorization_source) == ("cat_dining", "memory")


async def test_back_to_automatic_rebuilds_no_split(client: AsyncClient, db_session: AsyncSession) -> None:
    """The counterparty's other hand-filed rows say two things: a split (R8). The rebuild wrote each
    in turn, so the memory held whichever it read last, and the row sent back to automatic, which is
    filed through the rebuild now, would have followed a choice the reader never made for it. The
    split stays forgotten, as a split name does, and the row waits as a question."""
    db_session.add_all([_row(f"brk_{n}", "Brisk Almo") for n in range(3)])
    await db_session.commit()
    await _patch(client, "brk_0", {"category_id": "cat_dining"})
    await _patch(client, "brk_1", {"category_id": "cat_groceries"})
    await _patch(client, "brk_2", {"category_id": "cat_shopping"})

    await _patch(client, "brk_2", {"reset_to_default": True})

    db_session.expire_all()
    memory = (await db_session.execute(select(CategoryMemory))).scalars().all()
    assert not [m for m in memory if "briskalmo" in (m.key_value or "")], "rebuilt a split as a habit"
    row = await db_session.get(Transaction, "brk_2")
    assert row is not None and row.category_id == _WAITING


async def test_the_memory_bootstraps_learn_no_split(db_session: AsyncSession) -> None:
    """A counterparty the reader filed by hand under two categories is a split, not a habit (R8): the
    memory holds one category per key, and which one the reader meant is not in the rows. The first
    bootstrap wrote each hand-filed row in turn, so whichever it read last won, and the second wrote
    a four-to-one majority over the reader's latest correction. Both leave such a key as it was."""
    latest = _row("latest", "Drubb Kessel", category="cat_groceries")
    rows = [
        _row("split_one", "Glorp Vendel", category="cat_dining"),
        _row("split_two", "Glorp Vendel", category="cat_groceries"),
        *(_row(f"most_{n}", "Drubb Kessel", category="cat_dining") for n in range(4)),
        latest,
        _row("habit", "Pemsy Traal", category="cat_dining"),
    ]
    for row in rows:
        row.is_manual_override = True
        row.is_locked_by_user = True
    db_session.add_all(rows)
    await db_session.flush()
    # The reader filed Drubb Kessel as groceries last, and filing it remembered that.
    await remember_override(db_session, latest, "cat_groceries")
    await db_session.commit()

    await bootstrap_from_overrides(db_session)
    await bootstrap_from_consistent_history(db_session)
    await db_session.commit()

    memory = (await db_session.execute(select(CategoryMemory))).scalars().all()

    def learned(name_key: str) -> list[str]:
        return sorted(m.category_id for m in memory if name_key in (m.key_value or ""))

    assert learned("glorpvendel") == [], "learned a split as a habit"
    assert learned("drubbkessel") == ["cat_groceries"], "a majority overruled the reader's latest correction"
    assert learned("pemsytraal") == ["cat_dining"]
