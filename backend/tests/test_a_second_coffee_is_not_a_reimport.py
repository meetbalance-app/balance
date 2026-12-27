"""A second purchase on the same day is not a statement imported twice (#1964).

File A lists one coffee. A later, fuller export B lists the same coffee twice: its first line is the
line A brought (the source-line key refuses it) and its second is a coffee of its own, which the
import writes and does not mark, because the row A wrote is the one B's first line stands for. The
repair of a statement imported twice read only the clock, saw two rows from two moments, and
offered to hide the second coffee.

What has to hold, and what these pin:

  ROWS THAT ARRIVED TOGETHER ARE NO RE-IMPORT, by the one definition the duplicates screen uses
  (`duplicate_suspects.arrived_together`): two ids the bank issued, two rows of one import run
  whatever second each was written in, two unstamped rows of one moment.

  TWO ROWS THAT EACH CARRY A SOURCE-LINE KEY ARE TWO LINES. The later import read the earlier row's
  key and wrote its own line as a line of its own. A copy hidden behind a row, by this repair, the
  import or a merge by hand, counts as that row here: what its key tells apart is told apart from
  the row too.

  A STATEMENT IMPORTED TWICE IS STILL REPAIRED: a row without a key has nothing to tell it apart.

  THE READER'S WORK STAYS IN SIGHT. A label of their own and a row left out of the totals are their
  work, so the row carrying them survives; and what a hidden copy carried (the label, the exclusion,
  the receipts) goes to the row that stays, and the undo takes it back.
"""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.import_run import ImportRun
from app.models.transaction import Transaction
from app.models.transaction_attachment import TransactionAttachment
from app.services import duplicate_import

ACCOUNT = "acc_1964"
COFFEE = "2026-05-15,-4.50,Coffee Shop,NL22RABO0111111111,Coffee\n"
HEADER = "booking_date,amount,counterparty_name,counterparty_iban,description\n"
EARLIER = datetime(2026, 5, 16, 9, 0, 0)
LATER = datetime(2026, 6, 2, 9, 0, 0)


async def _account(db: AsyncSession) -> None:
    db.add(Account(id=ACCOUNT, iban="NL01BANK0000019640", name="Checking", balance=0.0,
                   currency="EUR", is_active=True, is_manual=False))
    await db.commit()


async def _import(client: AsyncClient, csv_text: str) -> dict:
    response = await client.post(
        "/api/v1/transactions/import",
        data={"account_id": ACCOUNT},
        files={"file": ("statement.csv", csv_text.encode(), "text/csv")},
    )
    assert response.status_code == 200, response.text
    return response.json()


async def _rows(db: AsyncSession) -> list[Transaction]:
    db.expire_all()
    result = await db.execute(select(Transaction).where(Transaction.account_id == ACCOUNT))
    return list(result.scalars().all())


@pytest.mark.asyncio
async def test_a_second_coffee_on_the_same_day_is_not_hidden(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """THE ACCEPTANCE LINE: file A with one coffee, later file B with the same coffee twice."""
    await _account(db_session)
    first = await _import(client, HEADER + COFFEE)
    assert first["imported"] == 1
    # File A came in a day after the coffee and B a fortnight later: two moments, two runs.
    await db_session.execute(update(Transaction).values(created_at=EARLIER))
    await db_session.execute(update(ImportRun).values(created_at=EARLIER))
    await db_session.commit()

    second = await _import(client, HEADER + COFFEE + COFFEE)
    assert (second["imported"], second["duplicates"]) == (1, 1), "B's first line is A's coffee"
    assert second["marked_duplicate"] == 0, "the import itself took B's second coffee for a purchase"

    rows = await _rows(db_session)
    assert len(rows) == 2 and all(row.duplicate_of_id is None for row in rows)
    assert len({row.import_run_id for row in rows}) == 2
    assert all(row.source_line_hash for row in rows)
    assert {row.created_at for row in rows} != {EARLIER}, "the second run is a later moment"

    repair = await duplicate_import.plan(db_session)
    assert repair.pairs == 1, "the two coffees are a suspect pair; the repair decides about it"
    assert repair.hide == {}
    assert repair.told_apart == 1
    assert (await duplicate_import.measure_count(db_session)).hidden_rows == 0, "nor does the notice count it"


async def _row(
    db: AsyncSession,
    txn_id: str,
    *,
    when: datetime,
    run: str | None = None,
    key: str | None = None,
    **work: object,
) -> Transaction:
    if (await db.get(Account, ACCOUNT)) is None:
        await _account(db)
    if run is not None and (await db.get(ImportRun, run)) is None:
        db.add(ImportRun(id=run, created_at=when, account_id=ACCOUNT, source_format="csv", imported=1))
        await db.flush()
    txn = Transaction(
        id=txn_id, account_id=ACCOUNT, booking_date=date(2026, 5, 15), amount=-4.5, currency="EUR",
        counterparty_name="Coffee Shop", counterparty_iban="NL22RABO0111111111", description="Coffee",
        created_at=when, import_run_id=run, source_line_hash=key, **work,
    )
    db.add(txn)
    await db.commit()
    return txn


@pytest.mark.asyncio
async def test_two_ids_the_bank_issued_are_two_bookings(db_session: AsyncSession) -> None:
    await _row(db_session, "eb_coffee_1", when=EARLIER)
    await _row(db_session, "eb_coffee_2", when=LATER)

    repair = await duplicate_import.plan(db_session)
    assert repair.pairs == 1
    assert repair.hide == {}
    assert repair.same_moment == 1, "counted with the rows that arrived together"


@pytest.mark.asyncio
async def test_one_run_written_across_a_second_is_one_file(db_session: AsyncSession) -> None:
    """A long import writes its rows over more than one second; the run, not the clock, is the file."""
    await _row(db_session, "imp_coffee_1", when=EARLIER, run="run_1964")
    await _row(db_session, "imp_coffee_2", when=EARLIER.replace(second=1), run="run_1964")

    repair = await duplicate_import.plan(db_session)
    assert repair.hide == {}
    assert repair.same_moment == 1


@pytest.mark.asyncio
async def test_a_statement_imported_twice_is_still_repaired(db_session: AsyncSession) -> None:
    """The row imported before the key existed has nothing to tell it apart: the later is a copy."""
    await _row(db_session, "imp_old", when=EARLIER)
    await _row(db_session, "imp_new", when=LATER, run="run_new", key="k_new")

    repair = await duplicate_import.plan(db_session)
    assert repair.hide == {"imp_new": "imp_old"}


@pytest.mark.asyncio
async def test_a_row_told_apart_from_a_copy_is_told_apart_from_its_survivor(db_session: AsyncSession) -> None:
    """An old unkeyed import, the same statement again with keys, then a fuller export: the second
    import is the old one's copy, and the fuller export's second coffee is a coffee of its own."""
    await _row(db_session, "imp_x_old", when=EARLIER)
    await _row(db_session, "imp_x_again", when=LATER, run="run_again", key="k_1")
    await _row(db_session, "imp_x_fuller", when=datetime(2026, 7, 1, 9, 0, 0), run="run_fuller", key="k_2")

    repair = await duplicate_import.plan(db_session)
    assert repair.hide == {"imp_x_again": "imp_x_old"}
    assert repair.told_apart == 1


@pytest.mark.parametrize("labelled", [False, True], ids=["the earlier row stays", "the reader labelled the second coffee"])
@pytest.mark.asyncio
async def test_a_copy_the_import_hid_tells_the_second_coffee_apart(
    client: AsyncClient, db_session: AsyncSession, labelled: bool
) -> None:
    """File A imported before statement lines were keyed, then the fuller file B through today's
    import, which hides B's first coffee behind A's row and writes the second. The copy the import
    hid answers for A's row, on either side of the pair, as a copy this repair hides would."""
    await _account(db_session)
    await _import(client, HEADER + COFFEE)
    await db_session.execute(
        update(Transaction).values(created_at=EARLIER, source_line_hash=None, import_run_id=None)
    )
    await db_session.commit()

    second = await _import(client, HEADER + COFFEE + COFFEE)
    assert (second["imported"], second["marked_duplicate"]) == (2, 1), "B's first coffee is hidden behind A's"
    visible = [row for row in await _rows(db_session) if row.duplicate_of_id is None]
    assert len(visible) == 2 and {row.source_line_hash is None for row in visible} == {True, False}
    if labelled:
        second_coffee = next(row for row in visible if row.source_line_hash)
        second_coffee.counterparty_label = "The corner cafe"
        await db_session.commit()

    repair = await duplicate_import.plan(db_session)
    assert repair.pairs == 1
    assert repair.hide == {}
    assert repair.told_apart == 1
    assert (await duplicate_import.measure_count(db_session)).hidden_rows == 0


@pytest.mark.asyncio
async def test_after_a_repair_the_count_says_what_the_plan_said(db_session: AsyncSession, tmp_path: Path) -> None:
    """The import hid the fuller file's first coffee behind an unkeyed re-import, which the repair
    then hides behind the first file's row: that copy, two steps down, still answers for the row."""
    await _row(db_session, "imp_c_old", when=EARLIER)
    await _row(db_session, "imp_c_again", when=datetime(2026, 5, 20, 9, 0, 0))
    await _row(db_session, "imp_c_first", when=LATER, run="run_c", key="k_1", duplicate_of_id="imp_c_again")
    await _row(db_session, "imp_c_second", when=LATER, run="run_c", key="k_2")

    repair = await duplicate_import.plan(db_session)
    assert repair.hide == {"imp_c_again": "imp_c_old"}
    assert repair.told_apart == 1
    await duplicate_import.apply(db_session, repair, ledger=tmp_path / duplicate_import.LEDGER_NAME)

    after = await duplicate_import.plan(db_session)
    assert after.hide == {}
    assert after.told_apart == 1


@pytest.mark.parametrize(
    "work",
    [{"counterparty_label": "The corner cafe"}, {"excluded_from_reports": True}],
    ids=["a label of the reader's own", "left out of the totals"],
)
@pytest.mark.asyncio
async def test_the_row_carrying_this_work_survives(db_session: AsyncSession, work: dict) -> None:
    await _row(db_session, "imp_w_early", when=EARLIER)
    await _row(db_session, "imp_w_late", when=LATER, **work)

    repair = await duplicate_import.plan(db_session)
    assert repair.hide == {"imp_w_early": "imp_w_late"}


@pytest.mark.asyncio
async def test_a_hidden_copys_label_exclusion_and_receipts_go_to_the_row_that_stays_and_come_back(
    db_session: AsyncSession, tmp_path: Path
) -> None:
    keep = await _row(db_session, "imp_h_keep", when=EARLIER, notes="Met Anna")
    copy = await _row(db_session, "imp_h_copy", when=LATER, counterparty_label="The corner cafe",
                      excluded_from_reports=True)
    receipt = TransactionAttachment(transaction_id=copy.id, filename="bon.pdf",
                                    storage_path=str(tmp_path / "bon.pdf"), content_type="application/pdf")
    db_session.add(receipt)
    await db_session.flush()
    receipt_id = receipt.id
    await db_session.commit()

    repair = await duplicate_import.plan(db_session)
    assert repair.hide == {"imp_h_copy": "imp_h_keep"}, "both carry work, the earlier stays"
    ledger = tmp_path / duplicate_import.LEDGER_NAME
    await duplicate_import.apply(db_session, repair, ledger=ledger)

    db_session.expire_all()
    keep = await db_session.get(Transaction, "imp_h_keep")
    copy = await db_session.get(Transaction, "imp_h_copy")
    assert keep is not None and copy is not None
    assert copy.duplicate_of_id == "imp_h_keep"
    assert (keep.counterparty_label, keep.excluded_from_reports, keep.notes) == ("The corner cafe", True, "Met Anna")
    assert (await db_session.get(TransactionAttachment, receipt_id)).transaction_id == "imp_h_keep"

    await duplicate_import.undo(db_session, ledger)

    db_session.expire_all()
    keep = await db_session.get(Transaction, "imp_h_keep")
    copy = await db_session.get(Transaction, "imp_h_copy")
    assert keep is not None and copy is not None
    assert copy.duplicate_of_id is None
    assert (keep.counterparty_label, keep.excluded_from_reports) == (None, False), "the undo is exact"
    assert (copy.counterparty_label, copy.excluded_from_reports) == ("The corner cafe", True)
    assert (await db_session.get(TransactionAttachment, receipt_id)).transaction_id == "imp_h_copy"


@pytest.mark.asyncio
async def test_the_survivors_own_label_stands(db_session: AsyncSession, tmp_path: Path) -> None:
    await _row(db_session, "imp_o_keep", when=EARLIER, counterparty_label="Cafe")
    await _row(db_session, "imp_o_copy", when=LATER, counterparty_label="The corner cafe")

    repair = await duplicate_import.plan(db_session)
    await duplicate_import.apply(db_session, repair, ledger=tmp_path / duplicate_import.LEDGER_NAME)

    db_session.expire_all()
    keep = await db_session.get(Transaction, "imp_o_keep")
    assert keep is not None and keep.counterparty_label == "Cafe"


@pytest.mark.asyncio
async def test_undoing_an_import_keeps_the_rows_carrying_this_work_too(db_session: AsyncSession) -> None:
    """One rule for the reader's hand (`carries_work`): an import's undo keeps these rows as well."""
    from app.services.import_runs import plan_undo

    await _row(db_session, "imp_u_plain", when=EARLIER, run="run_u")
    await _row(db_session, "imp_u_label", when=EARLIER, run="run_u", counterparty_label="The corner cafe")
    await _row(db_session, "imp_u_out", when=EARLIER, run="run_u", excluded_from_reports=True)

    undo = await plan_undo(db_session, "run_u")
    assert [row.id for row in undo.hide] == ["imp_u_plain"]
    assert undo.kept_edited == 2
