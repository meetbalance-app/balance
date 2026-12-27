"""Undoing a statement import that ran twice — in one move, and reversibly.

A tester's ledger held 1,520 duplicate pairs, 1,519 of them written by the PDF statement import on
both sides, concentrated in 2017-2019 and absent everywhere else. Pressing "Merge" 1,520 times is
not a repair anybody completes, so the repair became a script.

What has to hold, and what these pin:

  IT HIDES, IT NEVER DELETES. The rows stay in the history and `--undo` puts back exactly the ones
  this script hid — not everything that happens to be merged.

  IT ONLY ACTS ON A SECOND RUN. Two rows inserted in the same moment are one statement listing a
  payment twice, which is a real repeat; two rows from two moments are two imports. Without that
  distinction an ordinary ledger's genuine same-day repeats would be hidden as an accident, which
  is the failure mode that would make this tool worse than the problem.

  A CLUSTER RESOLVES TO ONE SURVIVOR. Three copies produce three pairs, and hiding each pair's
  later row would leave one pointing at a row that is itself hidden — a chain with nothing visible
  at its end, which the merge endpoint refuses outright.

  IT LEAVES CASH ALONE. Hiding a manual row has to move an account balance back; a script setting
  the column directly would leave the balance overstated.
"""
from __future__ import annotations

import json
from datetime import date, datetime

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from scripts import undo_duplicate_import as tool

IBAN = "NL91ABNA0417164300"
# Statement rows (`imp_`): two ids a bank issued are two bookings, never one imported twice (#1964).
RUN_ONE = datetime(2026, 6, 13, 11, 0, 0)
RUN_TWO = datetime(2026, 8, 1, 9, 30, 0)


async def _account(db: AsyncSession) -> Account:
    account = (await db.execute(select(Account).limit(1))).scalar_one_or_none()
    if account is None:
        account = Account(
            id="acc_undo", name="Undo", iban="NL01BANK0000000042", balance=0.0
        )
        db.add(account)
        await db.flush()
    return account


async def _row(
    db: AsyncSession,
    txn_id: str,
    *,
    when: datetime,
    day: date = date(2018, 4, 12),
    amount: float = -25.0,
    description: str = "Naam: Kiosk | Omschrijving: Krant",
    name: str = "Kiosk",
    manual: bool = False,
    category: str | None = None,
) -> Transaction:
    account = await _account(db)
    txn = Transaction(
        id=txn_id,
        account_id=account.id,
        booking_date=day,
        amount=amount,
        currency="EUR",
        counterparty_name=name,
        counterparty_iban=IBAN,
        description=description,
        created_at=when,
        is_manual_override=manual,
        category_id=category,
    )
    db.add(txn)
    await db.commit()
    return txn


async def _category(db: AsyncSession, cat_id: str) -> None:
    from app.models.category import Category

    db.add(Category(id=cat_id, name=cat_id))
    await db.commit()


async def _run(session: AsyncSession, monkeypatch: pytest.MonkeyPatch, *argv: str) -> None:
    """Drive the script against the test session, with argv it would have been given."""
    monkeypatch.setattr(tool.sys, "argv", ["undo_duplicate_import", *argv])

    class _Ctx:
        async def __aenter__(self) -> AsyncSession:
            return session

        async def __aexit__(self, *_: object) -> None:
            return None

    import app.core.database as db_module

    monkeypatch.setattr(db_module, "AsyncSessionLocal", lambda: _Ctx())
    await tool.main()


@pytest.fixture
def _backup_here(tmp_path, monkeypatch: pytest.MonkeyPatch):
    """Keep the backup and the run record inside the test's own directory."""
    monkeypatch.setattr(tool, "repair_backup_dir", lambda _url: tmp_path)
    monkeypatch.setattr(tool, "take_repair_backup", lambda _url, _tag: tmp_path / "copy.db")
    return tmp_path


@pytest.mark.asyncio
async def test_a_dry_run_changes_nothing(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, _backup_here
) -> None:
    await _row(db_session, "imp_dry_a", when=RUN_ONE)
    await _row(db_session, "imp_dry_b", when=RUN_TWO)

    await _run(db_session, monkeypatch)

    for txn_id in ("imp_dry_a", "imp_dry_b"):
        row = await db_session.get(Transaction, txn_id)
        assert row is not None
        await db_session.refresh(row)
        assert row.duplicate_of_id is None


@pytest.mark.asyncio
async def test_it_hides_the_later_row_and_keeps_the_earlier(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, _backup_here
) -> None:
    first = await _row(db_session, "imp_keep", when=RUN_ONE)
    second = await _row(db_session, "imp_hide", when=RUN_TWO)

    await _run(db_session, monkeypatch, "--apply")

    await db_session.refresh(first)
    await db_session.refresh(second)
    assert first.duplicate_of_id is None, "the ledger keeps its first record of the movement"
    assert second.duplicate_of_id == "imp_keep"


@pytest.mark.asyncio
async def test_rows_from_one_moment_are_left_alone(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, _backup_here
) -> None:
    """A statement that lists a payment twice is a real repeat, not a second import."""
    a = await _row(db_session, "imp_same_a", when=RUN_ONE)
    b = await _row(db_session, "imp_same_b", when=RUN_ONE)

    await _run(db_session, monkeypatch, "--apply")

    await db_session.refresh(a)
    await db_session.refresh(b)
    assert a.duplicate_of_id is None
    assert b.duplicate_of_id is None


@pytest.mark.asyncio
async def test_same_moment_too_is_the_way_past_that(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, _backup_here
) -> None:
    a = await _row(db_session, "imp_force_a", when=RUN_ONE)
    b = await _row(db_session, "imp_force_b", when=RUN_ONE)

    await _run(db_session, monkeypatch, "--apply", "--same-moment-too")

    await db_session.refresh(a)
    await db_session.refresh(b)
    assert {a.duplicate_of_id, b.duplicate_of_id} == {None, "imp_force_a"}


@pytest.mark.asyncio
async def test_a_cluster_of_three_leaves_one_visible_row(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, _backup_here
) -> None:
    """Every hidden row must point at a row that is itself visible."""
    await _row(db_session, "imp_c1", when=RUN_ONE)
    await _row(db_session, "imp_c2", when=RUN_TWO)
    await _row(db_session, "imp_c3", when=datetime(2026, 9, 1, 8, 0, 0))

    await _run(db_session, monkeypatch, "--apply")

    rows = {
        r.id: r
        for r in (
            await db_session.execute(
                select(Transaction).where(Transaction.id.in_(["imp_c1", "imp_c2", "imp_c3"]))
            )
        )
        .scalars()
        .all()
    }
    for r in rows.values():
        await db_session.refresh(r)
    visible = [i for i, r in rows.items() if r.duplicate_of_id is None]
    assert visible == ["imp_c1"], "the earliest survives, the other two are hidden"
    for hidden_id in ("imp_c2", "imp_c3"):
        assert rows[rows[hidden_id].duplicate_of_id].duplicate_of_id is None, (
            "a hidden row may never point at another hidden row"
        )


@pytest.mark.asyncio
async def test_manual_cash_rows_are_refused_not_silently_handled(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, _backup_here
) -> None:
    """Hiding one of these has to move an account balance; only the endpoint does that."""
    await _row(db_session, "imp_cash_keep", when=RUN_ONE)
    cash = await _row(db_session, "manual_cash_dupe", when=RUN_TWO)

    await _run(db_session, monkeypatch, "--apply")

    await db_session.refresh(cash)
    assert cash.duplicate_of_id is None


@pytest.mark.asyncio
async def test_a_row_dismissed_as_not_a_duplicate_is_never_hidden(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, _backup_here
) -> None:
    await _row(db_session, "imp_rev_a", when=RUN_ONE)
    reviewed = await _row(db_session, "imp_rev_b", when=RUN_TWO)
    reviewed.tags = ["duplicate-reviewed"]
    await db_session.commit()

    await _run(db_session, monkeypatch, "--apply")

    await db_session.refresh(reviewed)
    assert reviewed.duplicate_of_id is None


@pytest.mark.asyncio
async def test_undo_restores_exactly_what_this_script_hid(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, _backup_here
) -> None:
    await _row(db_session, "imp_u_keep", when=RUN_ONE)
    hidden = await _row(db_session, "imp_u_hide", when=RUN_TWO)
    # Merged by hand, before this script ever ran — `--undo` must not touch it.
    by_hand = await _row(
        db_session, "imp_u_hand", when=RUN_ONE, day=date(2019, 7, 1), amount=-9.0
    )
    by_hand.duplicate_of_id = "imp_u_keep"
    await db_session.commit()

    await _run(db_session, monkeypatch, "--apply")
    await db_session.refresh(hidden)
    assert hidden.duplicate_of_id == "imp_u_keep"

    record = json.loads((_backup_here / tool.LEDGER_NAME).read_text())
    assert record["hidden"] == ["imp_u_hide"]

    await _run(db_session, monkeypatch, "--undo")

    await db_session.refresh(hidden)
    await db_session.refresh(by_hand)
    assert hidden.duplicate_of_id is None
    assert by_hand.duplicate_of_id == "imp_u_keep", "a merge made by hand survives the undo"


@pytest.mark.asyncio
async def test_running_it_twice_changes_nothing_the_second_time(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, _backup_here
) -> None:
    await _row(db_session, "imp_i_keep", when=RUN_ONE)
    second = await _row(db_session, "imp_i_hide", when=RUN_TWO)

    await _run(db_session, monkeypatch, "--apply")
    await db_session.refresh(second)
    first_answer = second.duplicate_of_id

    await _run(db_session, monkeypatch, "--apply")
    await db_session.refresh(second)
    assert second.duplicate_of_id == first_answer


@pytest.mark.asyncio
async def test_a_clean_ledger_finds_nothing(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, _backup_here, capsys
) -> None:
    await _row(db_session, "imp_solo", when=RUN_ONE)

    await _run(db_session, monkeypatch, "--apply")

    row = await db_session.get(Transaction, "imp_solo")
    assert row is not None
    await db_session.refresh(row)
    assert row.duplicate_of_id is None
    assert not (_backup_here / tool.LEDGER_NAME).exists()


# WHICH ROW SURVIVES, measured rather than assumed: on the tester's ledger 21 earlier rows and 22
# later rows carried hand work, so neither "keep the earlier" nor "keep the later" was safe. The
# survivor is the row that carries the reader's work; the name comes from whichever copy holds the
# parsed form of it.


@pytest.mark.asyncio
async def test_the_row_carrying_your_work_survives_even_when_it_came_second(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, _backup_here
) -> None:
    early = await _row(db_session, "imp_w_early", when=RUN_ONE)
    late = await _row(db_session, "imp_w_late", when=RUN_TWO, manual=True)

    await _run(db_session, monkeypatch, "--apply")

    await db_session.refresh(early)
    await db_session.refresh(late)
    assert early.duplicate_of_id == "imp_w_late", "the copy without work is the one hidden"
    assert late.duplicate_of_id is None


@pytest.mark.asyncio
async def test_two_hand_answers_that_agree_hide_the_later_copy(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, _backup_here
) -> None:
    await _category(db_session, "cat_agree")
    early = await _row(db_session, "imp_ag_early", when=RUN_ONE, manual=True, category="cat_agree")
    late = await _row(db_session, "imp_ag_late", when=RUN_TWO, manual=True, category="cat_agree")

    await _run(db_session, monkeypatch, "--apply")

    await db_session.refresh(early)
    await db_session.refresh(late)
    assert late.duplicate_of_id == "imp_ag_early", "the later copy's work duplicates the survivor's"
    assert early.duplicate_of_id is None


@pytest.mark.asyncio
async def test_two_hand_answers_that_disagree_are_left_alone_and_named(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, _backup_here, capsys
) -> None:
    await _category(db_session, "cat_one")
    await _category(db_session, "cat_two")
    early = await _row(db_session, "imp_dis_early", when=RUN_ONE, manual=True, category="cat_one")
    late = await _row(db_session, "imp_dis_late", when=RUN_TWO, manual=True, category="cat_two")

    await _run(db_session, monkeypatch, "--apply")

    await db_session.refresh(early)
    await db_session.refresh(late)
    assert early.duplicate_of_id is None
    assert late.duplicate_of_id is None
    out = capsys.readouterr().out
    assert "disagree on the category" in out
    assert "imp_dis_early" in out and "imp_dis_late" in out, "the reader is told which rows"


@pytest.mark.asyncio
async def test_the_survivor_takes_the_parsed_name_and_undo_puts_the_raw_line_back(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, _backup_here
) -> None:
    raw = "TRIBUUT BELASTINGCENTRUM Omschrijving: TRIBUUT info 055 Valutadatum: 27-12-2019"
    early = await _row(db_session, "imp_n_early", when=RUN_ONE, name=raw)
    late = await _row(db_session, "imp_n_late", when=RUN_TWO, name="TRIBUUT BELASTINGCENTRUM")

    await _run(db_session, monkeypatch, "--apply")

    await db_session.refresh(early)
    await db_session.refresh(late)
    assert late.duplicate_of_id == "imp_n_early"
    assert early.counterparty_name == "TRIBUUT BELASTINGCENTRUM"
    record = json.loads((_backup_here / tool.LEDGER_NAME).read_text())
    assert record["renamed"] == {"imp_n_early": raw}

    await _run(db_session, monkeypatch, "--undo")

    await db_session.refresh(early)
    await db_session.refresh(late)
    assert early.counterparty_name == raw, "the undo is exact, name included"
    assert late.duplicate_of_id is None


@pytest.mark.asyncio
async def test_names_that_do_not_nest_are_left_alone(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, _backup_here
) -> None:
    early = await _row(db_session, "imp_nn_early", when=RUN_ONE, name="Kiosk Noord")
    late = await _row(db_session, "imp_nn_late", when=RUN_TWO, name="Kiosk Zuid")

    await _run(db_session, monkeypatch, "--apply")

    await db_session.refresh(early)
    await db_session.refresh(late)
    assert late.duplicate_of_id == "imp_nn_early"
    assert early.counterparty_name == "Kiosk Noord", "a name is only replaced by its own parsed form"
    record = json.loads((_backup_here / tool.LEDGER_NAME).read_text())
    assert record["renamed"] == {}
