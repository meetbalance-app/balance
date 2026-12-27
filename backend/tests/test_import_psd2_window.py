"""The PSD2 window is what the bank link delivered, from its first day to its last (#1457).

A statement row inside the window arrives unticked in the import dialog: the sync has probably
brought it in already. The window used to open at the oldest row on the account that did not come
from a statement, and it never closed. One row typed by hand before the statement, or one from the
one-step import, turned every later statement row into "already synced", on an account that had
never been linked as well. Nothing tested the window.
"""

from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.services.bank_statement_import import BankImportPreflight, build_bank_import_preflight

pytestmark = pytest.mark.asyncio

# A March statement as `pdftotext -layout` reads it, newest row first: one row after the synced
# span, one on each of its edges, one before it.
STATEMENT = """\
Rekeningafschrift
X ABN-AMRO
BIC ABNANL2A
Datum afschrift 31-03-2026
Boekdatum  Omschrijving  Bedrag af (debet)  Bedrag bij (credit)
21-03 BEA Supermarkt        45,00
20-03 BEA Bakkerij          12,50
01-03 SEPA Overboeking      500,00
28-02 BEA Tankstation       60,00
"""

BOOKED = [date(2026, 3, 21), date(2026, 3, 20), date(2026, 3, 1), date(2026, 2, 28)]


def _row(tx_id: str, account_id: str, booked: date, amount: float) -> Transaction:
    return Transaction(
        id=tx_id,
        account_id=account_id,
        booking_date=booked,
        amount=amount,
        currency="EUR",
        counterparty_name="Somewhere else",
    )


async def _preflight(db: AsyncSession, account_id: str) -> BankImportPreflight:
    return await build_bank_import_preflight(
        db, STATEMENT.encode(), target_account_id=account_id, filename="afschrift.txt"
    )


async def test_a_row_typed_by_hand_opens_no_window_on_an_account_without_a_link(
    db_session: AsyncSession,
) -> None:
    db_session.add(
        Account(
            id="acc_hand", name="Spaarpot", iban="NL05INGB9000001457", balance=0.0, is_manual=True
        )
    )
    db_session.add(_row("manual_0f1e2d3c4b5a6978", "acc_hand", date(2026, 2, 1), -20.0))
    await db_session.commit()

    preflight = await _preflight(db_session, "acc_hand")

    # Every statement row is dated after the hand-typed one, so the old rule put all four in the
    # window; this account was never linked, so none of them is.
    assert [item.source.booking_date for item in preflight.transactions] == BOOKED
    assert (preflight.psd2_coverage_start, preflight.psd2_coverage_end) == (None, None)
    assert [item.in_psd2_window for item in preflight.transactions] == [False, False, False, False]


async def test_only_the_statement_rows_inside_the_synced_span_are_in_the_window(
    db_session: AsyncSession,
) -> None:
    db_session.add(
        Account(id="acc_linked", name="Betaalrekening", iban="NL05INGB9000002457", balance=0.0)
    )
    # What the sync delivered: 1 to 20 March.
    db_session.add(_row("ebtx-0301", "acc_linked", date(2026, 3, 1), -9.99))
    db_session.add(_row("ebtx-0311", "acc_linked", date(2026, 3, 11), -31.40))
    db_session.add(_row("ebtx-0320", "acc_linked", date(2026, 3, 20), -3.10))
    # Older rows that did not come through the link: one typed by hand, one from each import
    # route. None of them may stretch the window.
    db_session.add(_row("manual_1a2b3c4d5e6f7a8b", "acc_linked", date(2026, 1, 5), -20.0))
    db_session.add(_row("imp_3f2a9c1b4d5e6f7a8b9c0d1e", "acc_linked", date(2026, 1, 10), -30.0))
    db_session.add(_row("imp_stmt_0a1b2c3d4e5f", "acc_linked", date(2026, 1, 15), -40.0))
    await db_session.commit()

    preflight = await _preflight(db_session, "acc_linked")

    assert (preflight.psd2_coverage_start, preflight.psd2_coverage_end) == (
        date(2026, 3, 1),
        date(2026, 3, 20),
    )
    assert [item.source.booking_date for item in preflight.transactions] == BOOKED
    assert [item.in_psd2_window for item in preflight.transactions] == [
        False,  # 21 March, the day after the last synced row
        True,  # 20 March, the last synced day
        True,  # 1 March, the first synced day
        False,  # 28 February, before the link delivered anything
    ]
