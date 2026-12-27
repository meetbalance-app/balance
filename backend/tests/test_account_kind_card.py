"""A card account is its own kind, and it is not money you can spend — issue #126.

THE TRAP THIS FILE EXISTS FOR. `manual_account_kind` was a two-value field in practice, and every
consumer that asks "is this spendable" wrote the question as `!= "savings"`. Adding a third value
therefore does not extend the model, it RECLASSIFIES: a card seeded as anything other than savings
silently joins the payment accounts, and its balance — money already spent, not yet settled — is
added to the buffer that backs Safe-to-spend.

The second trap is the read model. `AccountRead.manual_account_kind` was bound to
`Literal["savings", "checking"]`, and a bound on a read model is not validation — it is a promise
about what the database already holds. Seeding a value outside it makes serialising ANY account
raise, so the whole account list 500s rather than the one offending row. That is why the schema
widening and the seeder land in the same change, and why the test below asks for the LIST.
"""
from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.services import buffer, sync_service

pytestmark = pytest.mark.asyncio

# The two seeder checks below are pure and sync — the file-wide mark does not apply to them.


@pytest.mark.filterwarnings("ignore::pytest.PytestWarning")
def test_an_iso20022_card_account_is_typed_as_a_card() -> None:
    assert sync_service._seed_account_kind({"cash_account_type": "CARD"}, "ICS Visa") == "card"


def test_the_other_iso20022_codes_are_unchanged() -> None:
    """The regression guard on the branch that was there first: adding a code must not re-route
    savings or the catch-all."""
    assert sync_service._seed_account_kind({"cash_account_type": "SVGS"}, "Spaarrekening") == "savings"
    assert sync_service._seed_account_kind({"cash_account_type": "CACC"}, "Betaalrekening") == "checking"
    assert sync_service._seed_account_kind({"cash_account_type": ""}, "Betaalrekening") is None


async def test_a_card_balance_is_not_part_of_the_buffer(db_session: AsyncSession) -> None:
    """THE MONEY ASSERTION. Under the old `!= "savings"` filter this card joins the payment
    accounts and its balance lands in the buffer, so Safe-to-spend reports money the reader has
    already committed."""
    db_session.add_all(
        [
            Account(id="acc_card_chk", iban="NL01BANK0000000001", name="Betaalrekening",
                    balance=1000.0, currency="EUR", is_active=True, manual_account_kind="checking"),
            Account(id="acc_card_visa", iban="NL01BANK0000000002", name="ICS Visa",
                    balance=-250.0, currency="EUR", is_active=True, manual_account_kind="card"),
            Account(id="acc_card_sav", iban="NL01BANK0000000003", name="Spaarrekening",
                    balance=5000.0, currency="EUR", is_active=True, manual_account_kind="savings"),
        ]
    )
    await db_session.flush()

    from sqlalchemy import select

    rows = (
        await db_session.execute(
            select(Account.name).where(*buffer._buffer_conditions())
        )
    ).scalars().all()

    assert set(rows) == {"Betaalrekening"}, f"buffer includes {sorted(rows)}"


async def test_an_untyped_account_is_still_included(db_session: AsyncSession) -> None:
    """A NULL cannot be distinguished from a checking account, so it stays in — narrowing that by
    accident would quietly shrink everyone's buffer."""
    db_session.add(Account(id="acc_card_null", iban="NL01BANK0000000004", name="Onbekend",
                           balance=100.0, currency="EUR", is_active=True, manual_account_kind=None))
    await db_session.flush()

    from sqlalchemy import select

    rows = (
        await db_session.execute(
            select(Account.name).where(*buffer._buffer_conditions())
        )
    ).scalars().all()

    assert "Onbekend" in rows


async def test_the_account_list_survives_a_stored_card(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """THE POISON-CLASS GUARD. Asks for the LIST, not the row: a read-model bound that has not kept
    up with the writer fails on serialisation, so one card takes down every account with it. Before
    the `Literal` was widened this returns 500 with `request_id=n/a` — an unhandled exception, not a
    validation error."""
    db_session.add(Account(id="acc_card_list", iban="NL01BANK0000000005", name="ICS Visa",
                           balance=-250.0, currency="EUR", is_active=True, manual_account_kind="card"))
    await db_session.commit()

    response = await client.get("/api/v1/accounts")

    assert response.status_code == 200, response.text
    kinds = [a["manual_account_kind"] for a in response.json()]
    assert "card" in kinds


async def test_a_card_can_be_created_through_the_api(client: AsyncClient) -> None:
    """The manual half of #126: a card that has no PSD2 link is still enterable."""
    response = await client.post(
        "/api/v1/accounts",
        json={
            "name": "Amex",
            "iban": "NL01BANK0000000009",
            "balance": -120.0,
            "currency": "EUR",
            "account_kind": "card",
        },
    )

    assert response.status_code in (200, 201), response.text
    assert response.json()["manual_account_kind"] == "card"
