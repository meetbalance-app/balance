"""The American merchant list (#1798): seeded beside the Dutch one on an American installation, and
never on a Dutch one."""
from __future__ import annotations

from app.services import merchant_seed
from app.services.merchant_lookup import lookup_merchant
from tests.test_american_categories import american_country, fresh_install

#: `(counterparty, description, category)`: a chain of every kind the American list carries, as a
#: card or an ACH line writes it.
_CHAINS = (
    ("KROGER #123", "Debit card purchase", "cat_groceries"),
    ("WALGREENS #4511", None, "cat_health"),
    ("CHEVRON 0204718", None, "cat_transport"),
    ("Chick-fil-A", None, "cat_dining"),
    ("THE HOME DEPOT #6512", None, "cat_home"),
    ("Verizon Wireless", None, "cat_telecom"),
    ("CHASE CREDIT CRD AUTOPAY", None, "cat_card_payment"),
    ("Nelnet", "Loan payment", "cat_student_loan"),
    ("Toyota Financial Services", "Loan payment", "cat_car_payment"),
    ("VANGUARD BUY INVESTMENT", None, "cat_savings"),
    ("HealthEquity", "HSA contribution", "cat_hsa"),
    # Behind an American rail the party is searched as the name: a shop paid through Cash App.
    ("Cash App*Chipotle", None, "cat_dining"),
)


async def test_the_american_merchants_file_on_an_american_installation() -> None:
    """One seed, the way a start runs it: the country's categories first, then both lists."""
    with american_country():
        async with fresh_install() as install:
            await merchant_seed.seed_curated_merchants(install)
            await install.commit()
            answers = {
                name: await lookup_merchant(install, None, name, description) for name, description, _cat in _CHAINS
            }
            assert answers == {name: category for name, _description, category in _CHAINS}
            assert not await merchant_seed.curated_seed_needed(install), "a second start would seed again"


async def test_a_dutch_installation_seeds_the_dutch_list_alone() -> None:
    """The American list reaches no Dutch installation: the seed's entries are the Dutch file's
    alone, entry for entry, and an American chain is not a name the table knows."""
    dutch_only = merchant_seed._curated_entries()
    american = merchant_seed._curated_entries("US")
    assert len(american) > len(dutch_only)
    assert {e[2] for e in dutch_only} <= {e[2] for e in american}
    async with fresh_install() as install:
        await merchant_seed.seed_curated_merchants(install)
        await install.commit()
        assert await lookup_merchant(install, None, "KROGER #123", None) is None
        assert await lookup_merchant(install, None, "Albert Heijn 1234", None) == "cat_groceries"
