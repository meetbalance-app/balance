"""A bank that sends no ISO code still has its card recognised — issue #410, block 4.

`_SAVINGS_NAME_HINTS` covers 22 languages. There was no card equivalent, so an account named
"Creditcard" or "ICS Visa" whose bank omits `cash_account_type` seeded NULL — and NULL is folded
into spendable money by `buffer._buffer_conditions`. The buffer fix from #126 arrived through the
front door and left through the back, for exactly the providers that send nothing to key on.

THE ASYMMETRY IS THE DESIGN, and it runs the other way from the savings list. A miss leaves an
account where it already was. A false positive types a CURRENT account as a card, which now drops
it from the buffer, files it as a liability on the statement, and — because a current account's
balance is positive — makes the sign rule withhold net worth entirely. So the list is
credit-qualified throughout, no bare word for "card" is in it, and a brand name only decides when
nothing in the name says debit.
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.services import buffer, exact_figures, sync_service

pytestmark = pytest.mark.asyncio


@pytest.mark.filterwarnings("ignore::pytest.PytestWarning")
def test_the_names_a_card_is_actually_called() -> None:
    """One per locale the app ships, because a hint list that covers a language nobody uses and
    misses one they do is a list that looks complete."""
    seed = sync_service._seed_account_kind
    for name in (
        "Creditcard",                 # en · nl
        "Kredietkaart",               # nl
        "Kreditkarte",                # de
        "Kredītkarte",                # lv
        "Kreditní karta",             # cs
        "Kreditná karta",             # sk
        "Kreditna kartica",           # sl
        "Kreditkort",                 # sv · da
        "Kredittkort",                # nb
        "Carte de crédit",            # fr
        "Tarjeta de crédito",         # es
        "Carta di credito",           # it
        "Cartão de crédito",          # pt
        "Card de credit",             # ro
        "Luottokortti",               # fi
        "Krediitkaart",               # et
        "Kredito kortelė",            # lt
        "Karta kredytowa",            # pl
        "Hitelkártya",                # hu
        "Πιστωτική κάρτα",            # el
        "Кредитна карта",             # bg
    ):
        assert seed({}, name) == "card", f"{name} is a credit card in some reader's language"


@pytest.mark.filterwarnings("ignore::pytest.PytestWarning")
def test_a_brand_decides_only_when_nothing_says_debit() -> None:
    """"ICS Visa" is the name in the issue, and it says nothing about credit except through the
    brand. The same brand on a debit product is a current account, and typing that as a card takes
    a reader's own money out of their buffer."""
    seed = sync_service._seed_account_kind

    assert seed({}, "ICS Visa") == "card"
    assert seed({}, "Amex Platinum") == "card"
    assert seed({}, "Visa Debit") is None
    assert seed({}, "Mastercard Debit") is None
    assert seed({}, "Bankkaart Visa") is None


@pytest.mark.filterwarnings("ignore::pytest.PytestWarning")
def test_nothing_that_was_already_typed_changes_meaning() -> None:
    """THE REGRESSION GUARD. Every existing account in every existing install runs through this
    function, and none of them may come out different."""
    seed = sync_service._seed_account_kind

    assert seed({}, "Betaalrekening") is None
    assert seed({}, "Spaarrekening") == "savings"
    assert seed({}, "Compte courant") is None
    assert seed({"cash_account_type": "CACC"}, "Creditcard") == "checking", "the ISO code wins"
    assert seed({"cash_account_type": "SVGS"}, "Creditcard") == "savings"


async def test_a_card_named_but_not_coded_stays_out_of_the_buffer(
    db_session: AsyncSession,
) -> None:
    """THE WHOLE THREAD, from a provider payload that carries no `cash_account_type` at all through
    to the figure the reader spends against. Untyped, this card's balance joins the buffer and
    Safe-to-spend reports € 250 the reader has already committed."""
    sync_service._is_syncing = False
    sync_service._last_sync_at = None
    sync_service._accounts_synced = 0
    sync_service._expiry_date = None

    accounts = [
        {
            "uid": "acc-chk", "id": "acc-chk", "name": "Betaalrekening", "currency": "EUR",
            "account_id": {"iban": "NL01BANK0000000001"},
        },
        {
            # No `cash_account_type` key at all — the provider says nothing.
            "uid": "acc-card", "id": "acc-card", "name": "Creditcard Goud", "currency": "EUR",
            "account_id": {"iban": "NL01BANK0000000002"},
        },
    ]
    balances = {
        "acc-chk": [{"balance_type": "CLBD",
                     "balance_amount": {"amount": "1000.00", "currency": "EUR"}}],
        "acc-card": [{"balance_type": "CLBD",
                      "balance_amount": {"amount": "-250.00", "currency": "EUR"}}],
    }

    client = AsyncMock()
    client.get_session = AsyncMock(return_value={"accounts": accounts})

    async def get_balances(account_uid: str) -> list[dict]:
        return balances.get(account_uid, [])

    client.get_balances = get_balances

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
                "session_id": "session-hints-001",
                "access": {"valid_until": "2099-11-15T00:00:00Z"},
                "accounts": accounts,
            }]),
        ),
        patch("app.services.sync_service.upsert_session_db", AsyncMock(return_value=None)),
        patch("app.services.sync_service.EnableBankingClient", return_value=cm),
    ):
        await sync_service.sync_all_accounts(db_session)

    card = (
        await db_session.execute(select(Account).where(Account.id == "acc-card"))
    ).scalar_one()
    assert card.manual_account_kind == "card"

    value, _trace = await buffer.compute_buffer_in_base(db_session, *await exact_figures.conversion(db_session))
    assert value is not None and value.amount == 1000, "the card's balance is not money to spend"
