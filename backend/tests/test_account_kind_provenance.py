"""How the account kind was decided is recorded, because one of the three ways is a guess — #413.

THE ERROR IS NOT SYMMETRIC, and that is the whole reason this column exists. A card standing as a
payment account is counted as money the reader can spend — a wrong answer to the most important
question the app asks. A payment account standing as a card falls outside spendable and sorts last:
annoying, not untrue. One side costs money, the other costs a click.

So the reader has to be able to see when a kind was GUESSED from an account name rather than stated
by the bank, because the guessed ones are exactly the ones worth checking — and the reader whose
name was not recognised and whose bank sent no ISO code is precisely the reader whose balance is
counted wrongly. The designer's provenance line is the only place that is visible; this is the fact
it reads.

Three states, and a fourth that is deliberately silent:

    bank   the provider sent an ISO 20022 cash_account_type
    name   guessed from the account name
    user   chosen by hand
    NULL   unknown — typed before this was recorded, and NOT reconstructable

The last one matters as much as the others: the seeder only ever writes into a NULL kind, so once a
kind is stored there is no way to tell a hand-set one from a seeded one. Inventing a provenance for
those rows would put a confident sentence under a fact nobody has.
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.services import sync_service

pytestmark = pytest.mark.asyncio


# ── The rule, at the one place it is decided ──────────────────────────────────────────────────
@pytest.mark.filterwarnings("ignore::pytest.PytestWarning")
def test_an_iso_code_is_stated_by_the_bank() -> None:
    seed = sync_service._seed_account_kind_with_source

    assert seed({"cash_account_type": "SVGS"}, "Spaarrekening") == ("savings", "bank")
    assert seed({"cash_account_type": "CARD"}, "ICS Visa") == ("card", "bank")
    assert seed({"cash_account_type": "CACC"}, "Betaalrekening") == ("checking", "bank")


@pytest.mark.filterwarnings("ignore::pytest.PytestWarning")
def test_a_name_match_is_a_guess_and_says_so() -> None:
    """The state the whole feature exists for: no ISO code, so the kind came from the name."""
    seed = sync_service._seed_account_kind_with_source

    assert seed({}, "Creditcard Goud") == ("card", "name")
    assert seed({}, "ICS Visa") == ("card", "name"), "a brand match is still a guess"
    assert seed({}, "ING Spaarrekening") == ("savings", "name")


@pytest.mark.filterwarnings("ignore::pytest.PytestWarning")
def test_deciding_nothing_records_nothing() -> None:
    seed = sync_service._seed_account_kind_with_source

    assert seed({}, "Betaalrekening") == (None, None)
    assert seed({}, "") == (None, None)


@pytest.mark.filterwarnings("ignore::pytest.PytestWarning")
def test_the_kind_only_accessor_still_answers_the_same() -> None:
    """ONE IMPLEMENTATION, TWO READINGS. Deriving the source in a second function that mirrors the
    same branches is the drift this file guards: a hint added to one list and not the other, and
    the two disagree in silence."""
    for raw, name in (
        ({"cash_account_type": "SVGS"}, "x"),
        ({}, "Creditcard"),
        ({}, "Betaalrekening"),
        ({"cash_account_type": "CARD"}, "ICS Visa"),
    ):
        assert sync_service._seed_account_kind(raw, name) == (
            sync_service._seed_account_kind_with_source(raw, name)[0]
        )


# ── Through the sync, to the reader ───────────────────────────────────────────────────────────
async def test_the_sync_records_which_way_it_decided(db_session: AsyncSession) -> None:
    """Two accounts in one payload: one the bank typed, one we guessed from its name. The reader
    must be able to tell them apart, and only the second is worth checking."""
    sync_service._is_syncing = False
    sync_service._last_sync_at = None
    sync_service._accounts_synced = 0
    sync_service._expiry_date = None

    accounts = [
        {
            "uid": "acc-stated", "id": "acc-stated", "name": "Spaarrekening", "currency": "EUR",
            "cash_account_type": "SVGS", "account_id": {"iban": "NL01BANK0000000003"},
        },
        {
            # No cash_account_type at all: the kind can only come from the name.
            "uid": "acc-guessed", "id": "acc-guessed", "name": "Creditcard Goud",
            "currency": "EUR", "account_id": {"iban": "NL01BANK0000000002"},
        },
    ]
    client = AsyncMock()
    client.get_session = AsyncMock(return_value={"accounts": accounts})
    client.get_balances = AsyncMock(return_value=[])

    async def iter_transaction_pages(account_id, date_from, date_to, on_truncation=None):
        yield []

    client.iter_transaction_pages = iter_transaction_pages
    client.get_transactions = AsyncMock(return_value=[])
    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=client)
    cm.__aexit__ = AsyncMock(return_value=False)

    with (
        patch(
            "app.services.sync_service.load_sessions_db",
            AsyncMock(return_value=[{
                "session_id": "session-prov-001",
                "access": {"valid_until": "2099-11-15T00:00:00Z"},
                "accounts": accounts,
            }]),
        ),
        patch("app.services.sync_service.upsert_session_db", AsyncMock(return_value=None)),
        patch("app.services.sync_service.EnableBankingClient", return_value=cm),
    ):
        await sync_service.sync_all_accounts(db_session)

    rows = dict(
        (await db_session.execute(
            select(Account.id, Account.account_kind_source)
        )).all()
    )
    assert rows["acc-stated"] == "bank"
    assert rows["acc-guessed"] == "name"


async def test_typing_an_account_by_hand_is_not_a_guess(
    db_session: AsyncSession, client: AsyncClient
) -> None:
    """A reader who chose the kind must not be told the app guessed it — and the correction has to
    overwrite the guess, because correcting one is the main reason the line is shown at all."""
    db_session.add(
        Account(
            id="acc_guessed", iban="NL01BANK0000000002", name="Creditcard Goud", balance=0.0,
            currency="EUR", is_active=True, is_manual=False, is_own_account=True,
            manual_account_kind="card", account_kind_source="name",
        )
    )
    await db_session.commit()

    response = await client.patch(
        "/api/v1/accounts/acc_guessed", json={"manual_account_kind": "checking"}
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["manual_account_kind"] == "checking"
    assert body["account_kind_source"] == "user"


async def test_a_hand_made_account_is_the_readers_own(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/accounts",
        json={"name": "Amex", "iban": "NL01BANK0000000009", "balance": -120.0,
              "currency": "EUR", "account_kind": "card"},
    )

    assert response.status_code in (200, 201), response.text
    assert response.json()["account_kind_source"] == "user"


async def test_an_account_typed_before_this_existed_claims_nothing(
    db_session: AsyncSession, client: AsyncClient
) -> None:
    """THE HONEST HOLE, pinned so nobody closes it with a default. The seeder only writes into a
    NULL kind, so for a row that already has one there is no way to tell a hand-set kind from a
    seeded one. Backfilling a value here would put a confident sentence under a fact nobody has —
    the reader is shown no provenance line instead."""
    db_session.add(
        Account(
            id="acc_legacy", iban="NL01BANK0000000001", name="Betaalrekening", balance=100.0,
            currency="EUR", is_active=True, is_manual=False, is_own_account=True,
            manual_account_kind="checking",
        )
    )
    await db_session.commit()

    body = (await client.get("/api/v1/accounts")).json()
    legacy = next(a for a in body if a["id"] == "acc_legacy")

    assert legacy["account_kind_source"] is None


async def test_the_provenance_cannot_be_set_through_the_api(
    db_session: AsyncSession, client: AsyncClient
) -> None:
    """It records what happened, not what anyone chose. Accepting it as input would let a guessed
    kind be dressed as a stated one, which is the single thing the line exists to prevent."""
    db_session.add(
        Account(
            id="acc_spoof", iban="NL01BANK0000000004", name="Creditcard", balance=0.0,
            currency="EUR", is_active=True, is_manual=False, is_own_account=True,
            manual_account_kind="card", account_kind_source="name",
        )
    )
    await db_session.commit()

    response = await client.patch(
        "/api/v1/accounts/acc_spoof", json={"account_kind_source": "bank"}
    )

    assert response.status_code in (200, 422), response.text
    account = await db_session.get(Account, "acc_spoof")
    await db_session.refresh(account)
    assert account.account_kind_source == "name", "a guess may not be dressed as a bank statement"
