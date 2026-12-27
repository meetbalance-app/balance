"""The two import ids are frozen values, not just deterministic ones (#216).

Both functions turn an imported row into an id by hashing a joined string, and both are the reason
re-importing the same statement is idempotent: the id is how the second import recognises a row the
first one already stored.

DETERMINISTIC IS NOT THE PROPERTY THAT MATTERS. A test that calls either function twice and compares
the two results passes for any implementation, including one that hashes a different tuple than it
did yesterday. What breaks a user is a change in WHAT is hashed: add a field, drop the `.lower()`,
switch `%.2f` for `str(amount)`, and every id shifts. Re-importing a statement then matches nothing,
and every row lands again — silent duplicates on the one path where a duplicate is hardest to see,
because the reader believes both imports were of different files.

So the values below are literals. They were computed from the implementations as they stood on
2026-08-22 and pasted in. If a change to either function is intended, the literal changes with it in
the same commit, and the diff then says out loud that every stored id from before that commit no
longer matches — which is the conversation this test exists to force.

`grep -rn "_import_txn_id\\|make_import_entry_reference" backend/tests` returned nothing before this
file: neither function was touched by any test.
"""

from datetime import date
from decimal import Decimal

from app.api.v1.endpoints.transactions import _import_txn_id
from app.services.bank_importers import BankStatementTransaction
from app.services.bank_statement_import import make_import_entry_reference

# One fixed row, with the two shapes that the hashing actually normalises: mixed case, and padding
# around the description. A golden input with neither would not notice a dropped `.strip().lower()`.
ACCOUNT_ID = "acc_golden"
BOOKING_DATE = date(2026, 3, 14)
AMOUNT = Decimal("-42.50")


def test_import_txn_id_is_the_same_string_it_was() -> None:
    assert (
        _import_txn_id(
            account_id=ACCOUNT_ID,
            booking_date=BOOKING_DATE,
            amount=AMOUNT,
            counterparty_iban="NL91ABNA0417164300",
            counterparty_name="Albert Heijn 1234",
            description="  BEA   Albert Heijn  ",
        )
        == "imp_66606f3f879dcf098a5af1ef"
    ), (
        "the CSV import id changed. Every id stored before this change now fails to match, so the "
        "next re-import of an already-imported statement will store every row a second time. "
        "Update this literal only together with a deliberate change to _import_txn_id."
    )


def test_statement_entry_reference_is_the_same_string_it_was() -> None:
    transaction = BankStatementTransaction(
        line_number=7,
        booking_date=BOOKING_DATE,
        description_raw="  BEA   Albert Heijn 1234  ",
        merchant_clean="Albert Heijn",
        amount=AMOUNT,
    )
    assert (
        make_import_entry_reference(ACCOUNT_ID, transaction) == "imp_stmt_964468e61e990d81824ac659"
    ), (
        "the statement-import reference changed. Same consequence as above: a re-imported statement "
        "no longer recognises the rows it stored the first time."
    )


def test_the_two_id_spaces_do_not_collide() -> None:
    """Different prefixes, so a CSV id and a statement id can never be mistaken for each other."""
    csv_id = _import_txn_id(
        account_id=ACCOUNT_ID,
        booking_date=BOOKING_DATE,
        amount=AMOUNT,
        counterparty_iban=None,
        counterparty_name=None,
        description=None,
    )
    statement_id = make_import_entry_reference(
        ACCOUNT_ID,
        BankStatementTransaction(
            line_number=1,
            booking_date=BOOKING_DATE,
            description_raw="",
            merchant_clean="",
            amount=AMOUNT,
        ),
    )
    assert csv_id.startswith("imp_") and not csv_id.startswith("imp_stmt_")
    assert statement_id.startswith("imp_stmt_")
