"""Stamping a key onto rows that were imported before the key existed (#794, part 3).

WHY IT IS NEEDED AT ALL, measured rather than argued: on the maintainer's own ledger on
10 September 2026, 9,549 rows came from statement imports and **nought** of them carry a key. The
key protects a row from the moment it is written, so every row older than it is still exposed to
the defect #794 is about — re-import an old statement after a parser change and it all comes in
again.

WHAT MAKES IT SAFE IS WHAT IT REFUSES. A key on the WRONG row is worse than no key: it makes the
next import refuse the real line, which is a silent hole rather than a visible duplicate. So the
rule matches on the two fields no parser version can move — the date and the amount — and on the
order within that group, and it stamps nothing at all where the file and the ledger disagree about
how many rows there are.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy import select

from app.services.source_line import (
    STAMP_ALREADY_KEYED,
    STAMP_COUNT_DIFFERS,
    STAMP_MATCHED,
    plan_stamp,
    source_line_hashes,
)

ACCOUNT = "acc_stamp"
DAY = date(2019, 12, 27)


def _plan(parsed, existing):
    return plan_stamp(account_id=ACCOUNT, parsed=parsed, existing=existing)


def test_a_row_takes_the_key_its_own_line_would_have_produced() -> None:
    """The point of the whole exercise: after stamping, a re-import of the same file recognises
    the row — which is only true if the key equals the one the import itself would mint."""
    parsed = [(DAY, Decimal("-42.5"), "  TRIBUUT   BELASTINGCENTRUM   Omschrijving: aanslag  ")]
    verdicts = _plan(parsed, [("txn_1", DAY, -42.5, None)])

    assert [v.outcome for v in verdicts] == [STAMP_MATCHED]
    assert verdicts[0].pairs == (("txn_1", str(source_line_hashes(ACCOUNT, parsed)[0])),)


def test_two_identical_lines_stamp_two_rows_in_file_order() -> None:
    """One statement, two identical direct debits: they are two movements and must stay two rows,
    so they get the n-th-line keys — and the second row of the ledger takes the second one."""
    line = "INCASSO ZORGVERZEKERAAR"
    parsed = [(DAY, Decimal("-137.0"), line), (DAY, Decimal("-137.0"), line)]
    keys = source_line_hashes(ACCOUNT, parsed)

    verdicts = _plan(parsed, [("txn_a", DAY, -137.0, None), ("txn_b", DAY, -137.0, None)])

    assert keys[0] != keys[1], "the fixture is pointless if the two lines hash alike"
    assert verdicts[0].pairs == (("txn_a", str(keys[0])), ("txn_b", str(keys[1])))


def test_a_group_whose_counts_disagree_is_named_and_never_stamped() -> None:
    """Three lines in the file against two rows in the ledger is not the same history, and there
    is no honest way to say which two of the three these are."""
    parsed = [(DAY, Decimal("-10.0"), f"LINE {n}") for n in range(3)]

    verdicts = _plan(parsed, [("txn_a", DAY, -10.0, None), ("txn_b", DAY, -10.0, None)])

    assert [v.outcome for v in verdicts] == [STAMP_COUNT_DIFFERS]
    assert verdicts[0].pairs == ()
    assert (verdicts[0].in_file, verdicts[0].in_ledger) == (3, 2)


def test_a_line_the_ledger_does_not_have_is_named_and_never_inserted() -> None:
    """Stamping never adds a row. A line with no counterpart is a count that disagrees — zero
    against one — and it says so instead of quietly importing it."""
    verdicts = _plan([(DAY, Decimal("-10.0"), "A LINE")], [])

    assert [v.outcome for v in verdicts] == [STAMP_COUNT_DIFFERS]
    assert verdicts[0].in_ledger == 0


def test_a_row_that_already_carries_a_key_is_left_alone() -> None:
    """It was written by an import that knew its own line; this run is reconstructing, and a
    reconstruction does not overwrite a first-hand record."""
    verdicts = _plan([(DAY, Decimal("-10.0"), "A LINE")], [("txn_a", DAY, -10.0, "deadbeef")])

    assert [v.outcome for v in verdicts] == [STAMP_ALREADY_KEYED]
    assert verdicts[0].pairs == ()


def test_a_line_whose_key_a_row_on_another_day_carries_is_not_planned_onto_a_stranger() -> None:
    """#2101: an MT940 import since #1962 puts the row on its booking day and keys it on the value
    date the file still gives. The value date's group held only an unrelated row, which was planned
    the key the booked row carries: the write then broke the unique index, after the copy."""
    parsed = [(date(2026, 5, 15), Decimal("-12.5"), "COFFEE SHOP 15-05")]
    (key,) = source_line_hashes(ACCOUNT, parsed)
    existing = [("booked", date(2026, 5, 18), -12.5, key), ("other", date(2026, 5, 15), -12.5, None)]

    verdicts = _plan(parsed, existing)

    assert [(v.outcome, v.pairs) for v in verdicts] == [(STAMP_ALREADY_KEYED, ())]


def test_the_rule_reads_neither_the_name_nor_the_description() -> None:
    """THE CASE THAT WOULD REPRODUCE THE DEFECT INSIDE THE REPAIR.

    The two parser versions of the tester's ledger stored two different names for one line. A
    matcher that read the name would fail exactly where it is needed most — so the ledger row here
    carries no name at all, and the match still lands on date, amount and order.
    """
    parsed = [(DAY, Decimal("-42.5"), "TRIBUUT BELASTINGCENTRUM Omschrijving: aanslag Valutadatum: 27-12-2019")]

    verdicts = _plan(parsed, [("txn_1", DAY, -42.5, None)])

    assert verdicts[0].outcome == STAMP_MATCHED


def test_groups_come_back_in_a_stated_order() -> None:
    """A run that reports its refusals has to report them the same way twice, or the operator
    cannot tell a second run's list from the first one's."""
    parsed = [
        (date(2019, 12, 28), Decimal("-1.0"), "B"),
        (DAY, Decimal("-2.0"), "A"),
        (DAY, Decimal("-1.0"), "C"),
    ]
    verdicts = _plan(parsed, [])

    assert [(v.booking_date, v.amount) for v in verdicts] == [
        (DAY, -1.0),
        (DAY, -2.0),
        (date(2019, 12, 28), -1.0),
    ]


# ── the acceptance case: a ledger with no keys at all, and a re-import after it ────────────────
#
# The rule above is measured over a table. This is the end of the plan's own acceptance list: a
# statement imported before the key existed, stamped from the original file, and then offered to
# the import again under a CHANGED parser — which must recognise every row.

import pytest  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: E402

from app.models.account import Account  # noqa: E402
from app.models.transaction import Transaction  # noqa: E402
from app.services.bank_importers import AbnAmroTextParser  # noqa: E402
from app.services.bank_statement_import import (  # noqa: E402
    build_bank_import_preflight,
    make_import_entry_reference,
)

STATEMENT = """\
Rekeningafschrift
X ABN-AMRO
BIC ABNANL2A
Datum afschrift 29-04-2022
Boekdatum
Omschrijving
Bedrag af (debet)
Bedrag bij (credit)
(Rentedatum)
29-04
SEPA Periodieke overb.
2.500,00
(29-04)
IBAN: NL91ABNA0417164300
BIC: ABNANL2A
Naam: Vaste Lasten
Omschrijving: Vaste Lasten april
29-04
SEPA Periodieke overb.
500,00
(29-04)
IBAN: NL02ABNA0123456789
BIC: ABNANL2A
Naam: Boodschappen
Omschrijving: Huishoudgeld april
"""


async def _ledger_from_before_the_key(db: AsyncSession) -> Account:
    """The state every install was in before #849: rows imported, and not one of them keyed."""
    account = Account(id="acc_stamp_e2e", name="Betaalrekening", iban="NL05INGB9000000795", balance=0.0)
    db.add(account)
    await db.commit()

    preflight = await build_bank_import_preflight(
        db, STATEMENT.encode(), target_account_id=account.id, filename="afschrift.txt"
    )
    for item in preflight.transactions:
        source = item.source
        db.add(
            Transaction(
                id=make_import_entry_reference(account.id, source),
                account_id=account.id,
                booking_date=source.booking_date,
                amount=source.amount,
                currency="EUR",
                counterparty_name=(source.counterparty_name or source.merchant_clean)[:255],
                description=source.description_raw[:500],
                source_line_hash=None,  # the whole point: the column did not exist yet
            )
        )
    await db.commit()
    return account


@pytest.mark.asyncio
async def test_a_stamped_ledger_recognises_the_statement_under_a_changed_parser(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """THE ACCEPTANCE CASE. Without the stamp these rows have only the name to defend them, and
    the tester's ledger is what that is worth: 1 pair in 1,520."""
    account = await _ledger_from_before_the_key(db_session)

    file_rows = await build_bank_import_preflight(
        db_session, STATEMENT.encode(), target_account_id=account.id, filename="afschrift.txt"
    )
    existing = [
        (t.id, t.booking_date, float(t.amount), t.source_line_hash)
        for t in (await db_session.execute(select(Transaction))).scalars().all()
    ]
    verdicts = plan_stamp(
        account_id=account.id,
        parsed=[
            (i.source.booking_date, i.source.amount, i.source.raw_line)
            for i in file_rows.transactions
        ],
        existing=existing,
    )
    assert all(v.outcome == STAMP_MATCHED for v in verdicts)

    by_id = {t.id: t for t in (await db_session.execute(select(Transaction))).scalars().all()}
    for verdict in verdicts:
        for txn_id, key in verdict.pairs:
            by_id[txn_id].source_line_hash = key
    await db_session.commit()

    # The parser changes, exactly as it did between the tester's two imports.
    monkeypatch.setattr(
        AbnAmroTextParser, "_clean_merchant_name", lambda self, raw: "NEW " + raw.upper()
    )
    monkeypatch.setattr(AbnAmroTextParser, "_counterparty_name", lambda self, *_: None)

    again = await build_bank_import_preflight(
        db_session, STATEMENT.encode(), target_account_id=account.id, filename="afschrift.txt"
    )

    assert [item.already_imported for item in again.transactions] == [True, True]


@pytest.mark.asyncio
async def test_without_the_stamp_the_same_ledger_lets_the_statement_straight_back_in(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """THE FALSIFYING HALF, and it is the whole argument for the script existing. Same ledger,
    same file, same parser change — only the stamping is missing."""
    account = await _ledger_from_before_the_key(db_session)

    monkeypatch.setattr(
        AbnAmroTextParser, "_clean_merchant_name", lambda self, raw: "NEW " + raw.upper()
    )
    monkeypatch.setattr(AbnAmroTextParser, "_counterparty_name", lambda self, *_: None)

    again = await build_bank_import_preflight(
        db_session, STATEMENT.encode(), target_account_id=account.id, filename="afschrift.txt"
    )

    assert [item.already_imported for item in again.transactions] == [False, False]
    assert not any(item.potential_duplicate for item in again.transactions), (
        "and the name check is silent too — which is the 1-in-1,520 the tester measured"
    )
