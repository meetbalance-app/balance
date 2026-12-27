"""A pot says which transfers moved it since the stand the reader stated (#1196).

The one-sided pass adjusts a hand-kept balance and marks the row internal, and nothing recorded
WHICH account it moved: on 15 September 2026 fourteen transfers to six pots arrived after two
weeks without bank data and only a database query could name them. The pass now writes
`moved_manual_account_id`; `GET /accounts/{id}/movements` lists those rows since `balance_as_of`
(or the account's creation), newest first, in the pot's own terms — the amount it gained, and the
account it came from.
"""

from __future__ import annotations

from datetime import date, datetime

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from app.services.transfer_matcher import match_internal_transfers

pytestmark = pytest.mark.asyncio

IBAN_CHK = "NL00MOVEDCHK00000001"
IBAN_SAV = "NL00MOVEDSAV00000002"
_MADE = datetime(2026, 5, 1, 12, 0)


def _accounts(db: AsyncSession, *, as_of: date | None) -> None:
    db.add(Account(id="chk", iban=IBAN_CHK, name="Betaalrekening", balance=4000.0, currency="EUR",
                   is_active=True, is_manual=False, is_own_account=True, created_at=_MADE))
    db.add(Account(id="pot", iban=IBAN_SAV, name="Spaarrekening", balance=1000.0, currency="EUR",
                   is_active=True, is_manual=True, is_own_account=True, manual_account_kind="savings",
                   balance_source="user", balance_as_of=as_of, created_at=_MADE))


def _leg(db: AsyncSession, tid: str, booked: date, amount: float, description: str) -> None:
    db.add(Transaction(id=tid, account_id="chk", booking_date=booked, value_date=booked, amount=amount,
                       currency="EUR", counterparty_name="Spaarrekening", counterparty_iban=IBAN_SAV,
                       description=description, is_internal_transfer=False, is_manual_override=False))


async def test_the_pass_records_which_pot_it_moved(db_session: AsyncSession) -> None:
    _accounts(db_session, as_of=date(2026, 9, 1))
    _leg(db_session, "t-after", date(2026, 9, 10), -250.0, "Naar spaarpot")
    await db_session.flush()

    await match_internal_transfers(db_session)
    await db_session.flush()

    row = await db_session.get(Transaction, "t-after")
    assert row is not None and row.is_internal_transfer
    assert row.moved_manual_account_id == "pot"
    pot = await db_session.get(Account, "pot")
    assert pot is not None and pot.balance == pytest.approx(1250.0)


async def test_the_route_lists_what_moved_the_pot_since_the_stated_stand(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    _accounts(db_session, as_of=date(2026, 9, 1))
    _leg(db_session, "t-before", date(2026, 8, 20), -100.0, "Oud")
    _leg(db_session, "t-one", date(2026, 9, 5), -250.0, "Naar spaarpot")
    _leg(db_session, "t-two", date(2026, 9, 12), 40.0, "Terug van spaarpot")
    await db_session.flush()
    await match_internal_transfers(db_session)
    await db_session.commit()

    response = await client.get("/api/v1/accounts/pot/movements")

    assert response.status_code == 200, response.text
    rows = response.json()
    assert [r["transaction_id"] for r in rows] == ["t-two", "t-one"], "newest first, and only since the stated stand"
    assert rows[0]["amount"] == -40.0 and rows[1]["amount"] == 250.0, "the pot's own movement: the negation of the source leg"
    assert rows[1]["source_account_name"] == "Betaalrekening"
    assert rows[1]["description"] == "Naar spaarpot"
    assert rows[1]["date"] == "2026-09-05"


async def test_a_linked_account_has_no_movements_and_an_unknown_one_is_404(client: AsyncClient, db_session: AsyncSession) -> None:
    _accounts(db_session, as_of=None)
    await db_session.commit()

    assert (await client.get("/api/v1/accounts/chk/movements")).json() == []
    assert (await client.get("/api/v1/accounts/nope/movements")).status_code == 404


async def test_a_transfer_in_another_currency_is_listed_as_the_pot_saw_it(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """#1574: the pass moves a euro pot by a dollar transfer converted through EUR, so the list says
    what the pot gained in euros: 90, not the 100 dollars the source account booked."""
    _accounts(db_session, as_of=date(2026, 9, 1))
    db_session.add(Account(id="usd", iban="NL00MOVEDUSD00000003", name="Dollars", balance=500.0, currency="USD",
                           is_active=True, is_manual=False, is_own_account=True, created_at=_MADE))
    db_session.add(ExchangeRate(currency="USD", rate=1.0 / 1.1111111, quote="1.1111111", source="ecb"))
    booked = date(2026, 9, 5)
    db_session.add(Transaction(id="t-usd", account_id="usd", booking_date=booked, value_date=booked, amount=-100.0,
                               currency="USD", counterparty_name="Spaarrekening", counterparty_iban=IBAN_SAV,
                               description="Dollars to savings", is_internal_transfer=False,
                               is_manual_override=False))
    await db_session.flush()
    await match_internal_transfers(db_session)
    await db_session.commit()

    response = await client.get("/api/v1/accounts/pot/movements")

    assert response.status_code == 200, response.text
    rows = response.json()
    assert [r["transaction_id"] for r in rows] == ["t-usd"]
    assert rows[0]["amount"] == pytest.approx(90.0)
    assert rows[0]["currency"] == "EUR"
    pot = await db_session.get(Account, "pot")
    assert pot is not None and pot.balance == pytest.approx(1090.0)
