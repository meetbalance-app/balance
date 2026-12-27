"""The tester's case, encoded: one statement, two parser versions, zero rows through (#794).

On 3 September 2026 a tester's ledger held 1,519 pairs from one PDF statement imported twice. The
first import's parser stored the whole raw line as the counterparty name; the second, after an
update, stored the parsed name. Both defences read parser output — the row id (line number,
cleaned merchant, description slice) and the 0.74 name similarity — so both let every row through.
These tests import a statement, change the parser, and preflight the same statement again: every
row must come back as already imported, while the id and the name check are shown to have failed.
"""
from __future__ import annotations

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.services.bank_importers import AbnAmroTextParser
from app.services.bank_statement_import import (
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


async def _account(db: AsyncSession) -> Account:
    account = Account(id="acc_794", name="Betaalrekening", iban="NL05INGB9000000794", balance=0.0)
    db.add(account)
    await db.commit()
    return account


async def _commit_as_the_route_would(db: AsyncSession, account: Account, preflight) -> list[str]:
    """Insert what the commit route inserts: the parser's fields of the moment, plus the hash."""
    ids: list[str] = []
    for item in preflight.transactions:
        source = item.source
        txn_id = make_import_entry_reference(account.id, source)
        ids.append(txn_id)
        db.add(
            Transaction(
                id=txn_id,
                account_id=account.id,
                booking_date=source.booking_date,
                amount=source.amount,
                currency="EUR",
                counterparty_name=(source.counterparty_name or source.merchant_clean or source.description_raw)[:255],
                counterparty_iban=source.counterparty_iban,
                description=source.description_raw[:500],
                source_line_hash=item.source_line_hash,
            )
        )
    await db.commit()
    return ids


@pytest.mark.asyncio
async def test_a_statement_imported_under_one_parser_is_recognised_under_the_next(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    account = await _account(db_session)
    first = await build_bank_import_preflight(
        db_session, STATEMENT.encode(), target_account_id=account.id, filename="afschrift.txt"
    )
    assert len(first.transactions) == 2
    assert all(item.source_line_hash for item in first.transactions), "every row carries the key"
    assert not any(item.already_imported for item in first.transactions)
    first_ids = await _commit_as_the_route_would(db_session, account, first)

    # THE PARSER CHANGES between the two imports — every cleaned name is different now, and so
    # is every parsed counterparty name. This is what happened to the tester, in one line.
    monkeypatch.setattr(AbnAmroTextParser, "_clean_merchant_name", lambda self, raw: "NEW " + raw.upper())
    monkeypatch.setattr(AbnAmroTextParser, "_counterparty_name", lambda self, *_: None)

    second = await build_bank_import_preflight(
        db_session, STATEMENT.encode(), target_account_id=account.id, filename="afschrift.txt"
    )
    assert [item.already_imported for item in second.transactions] == [True, True], (
        "the raw line is the same line; the hash sees it whatever the parser did"
    )
    # And the two defences that existed before would both have let these rows through:
    second_ids = [make_import_entry_reference(account.id, item.source) for item in second.transactions]
    assert set(second_ids).isdisjoint(first_ids), "the id defence: every id moved with the parser"
    assert not any(item.potential_duplicate for item in second.transactions), (
        "the name defence: not consulted once the hash has answered, and it would have been silent"
    )


@pytest.mark.asyncio
async def test_the_same_statement_again_under_the_same_parser_is_already_imported_too(
    db_session: AsyncSession,
) -> None:
    account = await _account(db_session)
    first = await build_bank_import_preflight(
        db_session, STATEMENT.encode(), target_account_id=account.id, filename="afschrift.txt"
    )
    await _commit_as_the_route_would(db_session, account, first)
    again = await build_bank_import_preflight(
        db_session, STATEMENT.encode(), target_account_id=account.id, filename="afschrift.txt"
    )
    assert all(item.already_imported for item in again.transactions)


@pytest.mark.asyncio
async def test_without_a_target_account_there_is_no_key_and_no_verdict(db_session: AsyncSession) -> None:
    """The statement carries no account IBAN, so nothing resolves: the hash needs an account."""
    preflight = await build_bank_import_preflight(db_session, STATEMENT.encode(), filename="afschrift.txt")
    assert preflight.matched_account is None
    assert all(item.source_line_hash is None and not item.already_imported for item in preflight.transactions)


@pytest.mark.asyncio
async def test_the_unique_index_refuses_a_second_row_with_the_same_key(db_session: AsyncSession) -> None:
    """The check above is a courtesy; the constraint is what holds when the check is bypassed."""
    # The id as a plain string: the rollback below expires every loaded object, and reading
    # `account.id` after it would refresh synchronously — I/O where the async session forbids it.
    account_id = (await _account(db_session)).id
    from datetime import date

    def row(txn_id: str) -> Transaction:
        return Transaction(
            id=txn_id, account_id=account_id, booking_date=date(2022, 4, 29), amount=-500.0,
            currency="EUR", source_line_hash="a" * 64,
        )

    db_session.add(row("imp_stmt_one"))
    await db_session.commit()
    db_session.add(row("imp_stmt_two"))
    with pytest.raises(IntegrityError):
        await db_session.flush()
    await db_session.rollback()
    # NULLs never collide: synced rows and pre-#794 rows carry none.
    db_session.add(Transaction(id="sync_a", account_id=account_id, booking_date=date(2022, 4, 29), amount=-1.0, currency="EUR"))
    db_session.add(Transaction(id="sync_b", account_id=account_id, booking_date=date(2022, 4, 29), amount=-1.0, currency="EUR"))
    await db_session.commit()


@pytest.mark.asyncio
async def test_drop_already_imported_keeps_unkeyed_rows_and_drops_known_keys(db_session: AsyncSession) -> None:
    from datetime import date

    from app.services.source_line import drop_already_imported

    account_id = (await _account(db_session)).id
    day = date(2022, 4, 29)
    db_session.add(Transaction(id="imp_known", account_id=account_id, booking_date=day, amount=-5.0, currency="EUR", source_line_hash="k" * 64))
    await db_session.commit()
    candidates = [
        Transaction(id="imp_a", account_id=account_id, booking_date=day, amount=-5.0, currency="EUR", source_line_hash="k" * 64),
        Transaction(id="imp_b", account_id=account_id, booking_date=day, amount=-6.0, currency="EUR", source_line_hash="n" * 64),
        Transaction(id="imp_c", account_id=account_id, booking_date=day, amount=-7.0, currency="EUR", source_line_hash=None),
    ]
    kept, dropped = await drop_already_imported(db_session, account_id, candidates)
    assert [t.id for t in kept] == ["imp_b", "imp_c"], "a known key goes; an unknown one and a row without a key stay"
    assert dropped == 1
