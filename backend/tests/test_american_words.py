"""The American words (#1798): the type-of-business words an American statement carries, read
beside the Dutch ones on an American installation, and never on a Dutch one."""
from __future__ import annotations

import pytest

from app.services import business_lexicon
from tests.test_american_categories import american_country


@pytest.mark.parametrize(
    ("name", "description", "amount", "category"),
    [
        ("Rewards Visa", "INTEREST CHARGE ON PURCHASES", -18.42, "cat_card_fees"),
        ("Rewards Visa", "ANNUAL MEMBERSHIP FEE", -95.00, "cat_card_fees"),
        ("Payment - Thank You", None, 1240.18, "cat_card_payment"),
        ("ACME CORP", "401K CONTRIBUTION", -400.00, "cat_retirement"),
        ("Mecklenburg County", "PROPERTY TAX", -1830.00, "cat_property_tax"),
        ("John", "tip for the move", -40.00, "cat_tips"),
        ("City of Charlotte", "UTILITIES", -96.10, "cat_energy"),
        ("Venmo", "VENMO CASHOUT", 220.00, "cat_transfers"),
    ],
)
def test_the_american_words(name: str, description: str, amount: float, category: str) -> None:
    with american_country():
        hit = business_lexicon.lookup(name, description, amount)
    assert hit is not None and hit.category_id == category


def test_a_dutch_installation_reads_the_dutch_words_alone() -> None:
    assert business_lexicon.lookup("Rewards Visa", "INTEREST CHARGE ON PURCHASES", -18.42) is None
    assert business_lexicon.lookup("Mecklenburg County", "PROPERTY TAX", -1830.00) is None
    hit = business_lexicon.lookup("Bakkerij De Vries", None, -4.50)
    assert hit is not None and hit.category_id == "cat_groceries"
