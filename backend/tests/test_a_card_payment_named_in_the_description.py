"""A card payment whose issuer's line is in the description, beside a cleaned name (#1872).

An American bank often cleans the payee to the issuer's name ("Capital One") and keeps its own line
("CAPITAL ONE MOBILE PMT") in the description. The lists know the line, not the bare name: the
bank's name alone is a card, a car loan or a savings account. The dictionary read the description
only when there was no name, so the payment stayed a question. It now also reads a description
that names the same party more fully, and takes a hit there only when the hit holds the whole name.
"""
from __future__ import annotations

from app.core.timezone import today_local
from app.services import merchant_seed
from app.services.merchant_lookup import lookup_merchant
from scripts.measure_us_ledger import Ledger, Row, score_ledger
from tests.test_american_categories import american_country, fresh_install

_CHECKING = {
    "id": "us-checking", "iban": "us-checking-uid", "name": "Everyday Checking", "balance": 0.0, "currency": "USD",
    "is_manual": False, "is_own_account": True, "manual_account_kind": None, "account_kind_source": None,
    "settlement_iban": None,
}


async def test_the_payment_line_in_the_description_makes_the_row_a_transfer_to_the_card() -> None:
    """The issue's acceptance: through the sync's order on a fresh American installation (matcher,
    then engine), the row is filed as the card's payment, a transfer out of cash flow."""
    row = Row(
        id="capital-one", account_id=_CHECKING["id"], booking_date=today_local().isoformat(), amount=-240.0,
        counterparty_name="Capital One", counterparty_iban=None, description="CAPITAL ONE MOBILE PMT",
        truth="transfer", case="card payment",
    )
    score = await score_ledger(Ledger(accounts=[_CHECKING], rows=[row]), country="US")
    assert score.outcomes == {"capital-one": "cat_card_payment"}


#: `(description, category)` beside the cleaned name "Capital One".
_LINES = (
    # The issuer's own lines, as the lists carry them.
    ("CAPITAL ONE MOBILE PMT", "cat_card_payment"),
    ("CAPITAL ONE CRCARDPMT 240123 WEB", "cat_card_payment"),
    # The same bank's car loan: the line says which of its products was paid.
    ("CAPITAL ONE AUTO PMT", "cat_car_payment"),
    # The name alone stays a question: the bank's name is a card, a loan or an account.
    (None, None),
    ("CAPITAL ONE", None),
    # A description that names another party does not speak for this one, beside the name or not.
    ("KROGER #123", None),
    ("Payment for KROGER #123", None),
    ("CAPITAL ONE CARD PURCHASE KROGER #123", None),
)


async def test_the_dictionary_reads_a_description_that_names_the_party_more_fully() -> None:
    with american_country():
        async with fresh_install() as install:
            await merchant_seed.seed_curated_merchants(install)
            await install.commit()
            answers = {text: await lookup_merchant(install, None, "Capital One", text) for text, _cat in _LINES}
            # The name decides first, as before: a description is read only when the name found nothing.
            known = await lookup_merchant(install, None, "KROGER #123", "KROGER #123 CAPITAL ONE MOBILE PMT")
    assert answers == dict(_LINES)
    assert known == "cat_groceries"
