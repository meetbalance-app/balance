"""The reader recognises a payment, not an IBAN — issue #413.

The fact a card settlement needs is the issuer's collection IBAN, and it is the one fact nobody can
guess: it belongs to the issuer rather than to the card, so Enable Banking never sends it, and
matching on the amount alone was measured to marry a card refund to an unrelated payment.

So it is chosen, not typed. A reader recognises "ICS Visa · 2 aug · € 312,40"; they do not
recognise `NL99ICSB0000000099`, which means they cannot see a typo in one. Choosing from their own
transactions is self-checking — and a wrong IBAN fails silently, by simply never matching anything
ever again.

An EMPTY list is a real answer, not a failure: a card that has never been paid from this app has
nothing to recognise, and the caller shows the typed field instead of an empty list.
"""

from datetime import timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from app.models.transaction import Transaction

pytestmark = pytest.mark.asyncio

_CHECKING_IBAN = "NL01BANK0000000001"
_ISSUER_IBAN = "NL99ICSB0000000099"


async def _accounts(db: AsyncSession) -> None:
    db.add_all(
        [
            Account(
                id="chk", iban=_CHECKING_IBAN, name="Betaalrekening", balance=1000.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True,
                manual_account_kind="checking",
            ),
            Account(
                id="card", iban="1c1c1c1c-1111-2222-3333-444444444444", name="ICS Visa",
                balance=-250.0, currency="EUR", is_active=True, is_manual=False,
                is_own_account=True, manual_account_kind="card",
            ),
        ]
    )
    await db.flush()


async def _txn(db: AsyncSession, *, id: str, account_id: str, amount: float, days_ago: int,
               name: str, iban: str | None, internal: bool = False) -> None:
    day = today_local() - timedelta(days=days_ago)
    db.add(
        Transaction(
            id=id, account_id=account_id, booking_date=day, value_date=day, amount=amount,
            currency="EUR", counterparty_name=name, counterparty_iban=iban,
            is_internal_transfer=internal,
        )
    )
    await db.flush()


async def test_the_habit_sorts_first(db_session: AsyncSession, client: AsyncClient) -> None:
    """A settlement is a monthly habit, and the habit is the signal. A one-off payment of a similar
    size must not outrank seven months of the same counterparty."""
    await _accounts(db_session)
    for i in range(7):
        await _txn(db_session, id=f"ics_{i}", account_id="chk", amount=-312.40, days_ago=30 * i + 2,
                   name="INTERNATIONAL CARD SERVICES", iban=_ISSUER_IBAN)
    await _txn(db_session, id="sofa", account_id="chk", amount=-980.0, days_ago=5,
               name="Meubelzaak", iban="NL22MEUB0000000022")
    await db_session.commit()

    response = await client.get("/api/v1/accounts/card/settlement-candidates")

    assert response.status_code == 200, response.text
    rows = response.json()
    assert rows[0]["counterparty_iban"] == _ISSUER_IBAN
    assert rows[0]["occurrences"] == 7
    assert rows[0]["counterparty_name"] == "INTERNATIONAL CARD SERVICES"
    assert rows[0]["last_amount"] == pytest.approx(-312.40)


async def test_a_card_with_no_payment_yet_gets_an_empty_answer(
    db_session: AsyncSession, client: AsyncClient
) -> None:
    """THE EMPTY-LIST DOOR. A new card has never been paid, so there is nothing to recognise — and
    the honest response is an empty list, not an error and not a filler row."""
    await _accounts(db_session)
    await db_session.commit()

    response = await client.get("/api/v1/accounts/card/settlement-candidates")

    assert response.status_code == 200, response.text
    assert response.json() == []


async def test_the_card_never_offers_its_own_purchases(
    db_session: AsyncSession, client: AsyncClient
) -> None:
    """A settlement LEAVES a payment account. Spending on the card itself is the thing being
    settled, so offering it would invite the reader to point the card at its own groceries."""
    await _accounts(db_session)
    await _txn(db_session, id="buy", account_id="card", amount=-150.0, days_ago=10,
               name="Albert Heijn", iban="NL33AHLD0000000033")
    await db_session.commit()

    rows = (await client.get("/api/v1/accounts/card/settlement-candidates")).json()

    assert [r["counterparty_iban"] for r in rows] == []


async def test_an_own_account_is_not_a_candidate(
    db_session: AsyncSession, client: AsyncClient
) -> None:
    """A transfer between two accounts the household holds is already handled without any of this,
    and an issuer is by definition not one of them."""
    await _accounts(db_session)
    await _txn(db_session, id="to_self", account_id="chk", amount=-500.0, days_ago=3,
               name="Eigen spaarrekening", iban="1c1c1c1c-1111-2222-3333-444444444444")
    await db_session.commit()

    rows = (await client.get("/api/v1/accounts/card/settlement-candidates")).json()

    assert rows == []


async def test_an_already_recognised_settlement_stops_offering_itself(
    db_session: AsyncSession, client: AsyncClient
) -> None:
    """Once a payment is a known internal transfer it is answered, and re-offering it would invite
    the reader to solve a problem they have already solved."""
    await _accounts(db_session)
    await _txn(db_session, id="settled", account_id="chk", amount=-312.40, days_ago=4,
               name="INTERNATIONAL CARD SERVICES", iban=_ISSUER_IBAN, internal=True)
    await db_session.commit()

    rows = (await client.get("/api/v1/accounts/card/settlement-candidates")).json()

    assert rows == []


async def test_income_is_never_a_settlement(
    db_session: AsyncSession, client: AsyncClient
) -> None:
    """Money coming IN cannot settle a card. Without the sign clause a salary would head the list,
    because it is the most repeated counterparty most people have."""
    await _accounts(db_session)
    for i in range(9):
        await _txn(db_session, id=f"pay_{i}", account_id="chk", amount=3000.0, days_ago=30 * i + 1,
                   name="Werkgever", iban="NL77WERK0000000077")
    await db_session.commit()

    rows = (await client.get("/api/v1/accounts/card/settlement-candidates")).json()

    assert rows == []


async def test_an_unknown_account_is_a_404(client: AsyncClient) -> None:
    response = await client.get("/api/v1/accounts/nope/settlement-candidates")

    assert response.status_code == 404
