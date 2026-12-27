"""The duplicates screen asks the import's question (#1546): one rule for "probably the same booking".

WHAT THIS PINS. Since #1455 an import hides a row that is probably one the account already had from
another source (`same_booking.probable_match_similarity`: the amount to the cent in one currency, booking dates
at most two days apart, the same counterparty). The screen kept asking the older rule, which also
wants the two descriptions equal to the letter, so a statement line and the synced row of the same
payment, which never share a description, were a duplicate to the import and nothing to the screen.
The first line of the issue's "done when": such a pair is a group under "Possible duplicate".

HOW EACH FAILS WITHOUT THE CHANGE. The first test fails on the old endpoint: its pair scan was
`same_movement`, which refuses the pair on the descriptions, so the group is not in the answer
(measured on the base tree: absent). The unstamped-import test fails the same way. The tests of the
import's first rule would fail on a screen that asked `probable_match_similarity` of EVERY pair: two synced
coffees and two lines of one file would come back as a group. The last one holds "to the cent".
"""

from __future__ import annotations

from datetime import date, datetime

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import transactions as txn_endpoints
from app.models.account import Account
from app.models.import_run import ImportRun
from app.models.transaction import Transaction

pytestmark = pytest.mark.asyncio

ACCOUNT = "acc_one_rule"
DAY = date(2026, 5, 12)


@pytest.fixture(autouse=True)
def _cold_cache():
    """The endpoint caches its answer for ten minutes; every test here needs a fresh scan."""
    txn_endpoints._invalidate_duplicate_cache()
    yield
    txn_endpoints._invalidate_duplicate_cache()


def _row(tid: str, **kw: object) -> Transaction:
    fields: dict = {
        "account_id": ACCOUNT,
        "booking_date": DAY,
        "value_date": DAY,
        "amount": -23.45,
        "currency": "EUR",
        "counterparty_name": None,
        "counterparty_iban": None,
        "description": None,
        "is_internal_transfer": False,
        "is_manual_override": False,
    }
    fields.update(kw)
    return Transaction(id=tid, **fields)


async def _ledger(db: AsyncSession, *rows: Transaction) -> None:
    db.add(Account(id=ACCOUNT, iban="NL91ABNA0417164300", name="Betaal", balance=0.0, currency="EUR", is_active=True, is_manual=False))
    await db.flush()
    db.add(
        ImportRun(
            id="run_one_rule", created_at=datetime(2026, 9, 1, 9, 0), filename="statement.pdf",
            account_id=ACCOUNT, source_format="bank-statement", imported=2,
        )
    )
    await db.flush()
    db.add_all(rows)
    await db.commit()


async def _groups(client: AsyncClient) -> list[set[str]]:
    response = await client.get("/api/v1/transactions/duplicate-suspects")
    assert response.status_code == 200, response.text
    return [{t["id"] for t in group} for group in response.json()["groups"]]


async def test_a_statement_line_and_its_synced_twin_are_one_group(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Same amount, same day, same counterparty, two descriptions: the import's rule says one
    booking, and the screen now says it too."""
    await _ledger(
        db_session,
        _row(
            "imp_stmt_ah",
            counterparty_name="Albert Heijn 1234",
            description="BEA, Betaalpas Albert Heijn 1234,PAS123 12.05.26/14:22 AMSTERDAM",
            import_run_id="run_one_rule",
        ),
        _row("eb_ah", counterparty_name="ALBERT HEIJN 1234 AMSTERDAM NLD", description="Albert Heijn 1234"),
    )

    assert {"imp_stmt_ah", "eb_ah"} in await _groups(client)


async def test_a_statement_imported_before_runs_were_stamped_is_offered_against_a_sync(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """An import without a run is still another source than the bank's sync."""
    await _ledger(
        db_session,
        _row("imp_old_gym", amount=-15.0, counterparty_iban="NL11RABO0999999901", description="GYM BV incasso"),
        _row("eb_gym", amount=-15.0, booking_date=date(2026, 5, 13), counterparty_iban="NL11RABO0999999901", description="Gym"),
    )

    assert {"imp_old_gym", "eb_gym"} in await _groups(client)


async def test_two_synced_rows_alike_are_two_payments(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Two coffees of EUR 2.50 at one bakery on one day: the bank issued two ids, which is its own
    word that they are two bookings, and the import's rule never compares them."""
    await _ledger(
        db_session,
        _row("eb_coffee_1", amount=-2.5, counterparty_name="Bakker Jansen", description="Koffie 08:01"),
        _row("eb_coffee_2", amount=-2.5, counterparty_name="Bakker Jansen", description="Koffie 10:15"),
    )

    assert not any({"eb_coffee_1", "eb_coffee_2"} <= group for group in await _groups(client))


async def test_two_lines_of_one_file_are_two_payments(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """One statement listing a payment twice is the bank saying it happened twice: by the run, and
    for an import from before runs were stamped, by the moment the rows were written."""
    moment = datetime(2021, 3, 4, 10, 0, 0)
    await _ledger(
        db_session,
        _row("imp_stmt_k1", amount=-7.0, counterparty_name="Kiosk", description="Krant", import_run_id="run_one_rule"),
        _row("imp_stmt_k2", amount=-7.0, counterparty_name="Kiosk", description="Snoep", import_run_id="run_one_rule"),
        _row("imp_old_k1", amount=-8.0, counterparty_name="Kiosk", description="Krant", created_at=moment),
        _row("imp_old_k2", amount=-8.0, counterparty_name="Kiosk", description="Snoep", created_at=moment),
    )

    groups = await _groups(client)
    assert not any({"imp_stmt_k1", "imp_stmt_k2"} <= group for group in groups)
    assert not any({"imp_old_k1", "imp_old_k2"} <= group for group in groups)


async def test_a_cent_apart_across_sources_is_not_the_import_rule(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The import's rule is the amount to the cent. A pair a cent apart with two descriptions is
    neither rule's, and stays off the screen as it always was."""
    await _ledger(
        db_session,
        _row("imp_stmt_shop", amount=-11.0, counterparty_name="Shop", description="Pin", import_run_id="run_one_rule"),
        _row("eb_shop", amount=-11.01, counterparty_name="Shop", description="Card"),
    )

    assert not any({"imp_stmt_shop", "eb_shop"} <= group for group in await _groups(client))
