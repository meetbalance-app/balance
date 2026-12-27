"""A name the reader taught answers before the dictionary's shipped rules for whole names (#2152).

The national names (#2131: "OTTO" is the mail-order shop in Germany) and the two-letter brands with a
store number ("AH 1234") answered before the alias table was read, so a correction learned on exactly
that name never won in the dictionary stage, though the help says the longer name wins and, where two
are equally long, the reader's beats curated. A shorter name the reader taught still loses to a
longer shipped one.
"""
from __future__ import annotations

import pytest

from app.services.merchant_lookup import MerchantMatch, learn_merchant_alias, lookup_merchant_match
from tests.test_american_categories import fresh_install
from tests.test_otto_is_the_german_shop import installed_in

pytestmark = pytest.mark.asyncio


async def test_otto_taught_as_clothing_is_clothing_on_a_german_installation() -> None:
    with installed_in("DE"):
        async with fresh_install() as db:
            await learn_merchant_alias(db, "OTTO", None, "cat_clothing")
            assert await lookup_merchant_match(db, None, "OTTO") == MerchantMatch("cat_clothing", "user", "name", 1)


async def test_a_shorter_taught_name_does_not_outrank_the_whole_national_name() -> None:
    """"Otto" taught on a person is shorter than the shop's whole name, which keeps answering."""
    with installed_in("DE"):
        async with fresh_install() as db:
            await learn_merchant_alias(db, "Otto", None, "cat_gifts")
            assert await lookup_merchant_match(db, None, "OTTO GMBH & CO KG") == MerchantMatch(
                "cat_shopping", "curated", "name", 5)


async def test_a_store_taught_by_its_whole_line_is_the_readers_and_the_brand_keeps_its_other_stores() -> None:
    async with fresh_install() as db:
        await learn_merchant_alias(db, "AH 1234 DORP", None, "cat_dining")
        assert await lookup_merchant_match(db, None, "AH 1234 DORP") == MerchantMatch("cat_dining", "user", "name", 3)
        assert await lookup_merchant_match(db, None, "AH 5678 DORP") == MerchantMatch("cat_groceries", "curated", "name", 1)
