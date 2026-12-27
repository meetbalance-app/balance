"""#1302 (22 September 2026): an alias must mean something, and a payment
channel is never learned as a shop.

The case that ties the two together is the one measured on the owner's ledger: "C&A" seeded the
alias "c a", PayPal's legal form normalises to "paypal europe s a r l et cie s c a", the channel
test missed the "c", and 107 PayPal payments were filed as Kleding.
"""
from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.category import Category
from app.models.merchant import MerchantAlias
from app.models.transaction import Transaction
from app.services.categorization import _evaluate_ml_fallback
from app.services.categorization_ml import CategorySuggestion, _featurize
from app.services.category_memory import derive_keys
from app.services.merchant_fixture import fixture_entries
from app.services.merchant_lookup import (
    alias_is_hygienic,
    alias_search_strings,
    bulk_upsert_aliases,
    channel_party,
    is_payment_channel,
    learn_merchant_alias,
    lookup_merchant,
    normalize_name,
    prune_unhygienic_aliases,
)
from app.services.merchant_seed import _curated_entries, is_mortgage_lender, seed_curated_merchants

PAYPAL = "PayPal (Europe) S.a r.l. et Cie, S.C.A."


async def _seed(db: AsyncSession, *ids: str) -> None:
    present = set((await db.execute(select(Category.id))).scalars().all())
    for cid in ids:
        if cid not in present:
            db.add(Category(id=cid, name=cid, monthly_budget=0.0, is_system=True))
    await db.flush()


def test_an_ampersand_reads_as_a_word() -> None:
    assert normalize_name("C&A Nederland") == "c en a nederland"
    assert normalize_name("H&M 123 Amsterdam") == "h en m 123 amsterdam"
    assert normalize_name("Ben & Jerry's") == "ben en jerrys"


def test_an_ampersand_name_is_seeded_under_both_its_readings() -> None:
    # "Gall & Gall" arrives as "GALL & GALL" at one bank and as "Gall Gall" at another (production
    # sample, 22 September 2026); the seeders carry both, and hygiene still refuses "c a".
    assert alias_search_strings("Gall & Gall") == ["gall en gall", "gall gall"]
    assert alias_search_strings("C&A") == ["c en a", "c a"]
    assert alias_search_strings("Jumbo") == ["jumbo"]
    recs = [{"clean_name": "Gall & Gall", "category_id": "cat_groceries", "country_code": "NL"},
            {"clean_name": "C&A", "category_id": "cat_clothing", "country_code": "NL"}]
    assert [e["search_string"] for e in fixture_entries(recs)] == ["gall en gall", "gall gall", "c en a"]
    curated = {ns for _n, cat, ns, _t in _curated_entries() if cat == "cat_groceries"}
    assert {"gall en gall", "gall gall"} <= curated


async def _lender_payment_in(db: AsyncSession, *categories: str) -> Transaction:
    """FLORIUS paying 6,500 in, a line that says only "SEPA Overboeking", run through the engine."""
    from app.services.categorization import apply_categorization

    await _seed(db, "cat_housing", "cat_income_other", "cat_uncategorized", *categories)
    await seed_curated_merchants(db)
    await db.commit()
    txn = Transaction(id="bouwdepot_payout", account_id=None, booking_date=date(2026, 5, 1), amount=6500.0,
                      currency="EUR", counterparty_name="FLORIUS", description="SEPA Overboeking",
                      is_internal_transfer=False, is_manual_override=False)
    db.add(txn)
    await db.flush()
    await apply_categorization(db, [txn])
    await db.flush()
    return txn


@pytest.mark.asyncio
async def test_a_tree_without_bouwdepot_asks_with_wonen_as_the_answer(db_session: AsyncSession) -> None:
    """The owner, 22 September 2026: until #1301 makes Bouwdepot standard, an install that lacks the
    leaf keeps Wonen — the money did come from the mortgage, and the parent beats the income bucket.
    #1984: a fallback is asked, not filed in silence. The row waits, and the question offers Wonen,
    the engine's answer, kept in its decision."""
    from app.services.categorization_governance import latest_decisions

    txn = await _lender_payment_in(db_session)

    assert txn.category_id == "cat_uncategorized"
    from app.services.automatic_filing import HELD_FALLBACK

    decision = (await latest_decisions(db_session, [txn.id]))[txn.id]
    assert decision.chosen_category_id == "cat_housing"
    assert (decision.explanation_json or {}).get("held") == HELD_FALLBACK


@pytest.mark.asyncio
async def test_a_tree_with_bouwdepot_files_the_payout_there(db_session: AsyncSession) -> None:
    """The control: with the leaf there is nothing to fall back from, and no question."""
    txn = await _lender_payment_in(db_session, "cat_construction_deposit")

    assert txn.category_id == "cat_construction_deposit"


def test_the_mortgage_lenders_are_named_apart_from_the_landlords() -> None:
    assert is_mortgage_lender("FLORIUS")
    assert is_mortgage_lender("ABN AMRO Hypotheken Groep B.V.")
    assert not is_mortgage_lender("Vesteda")
    assert not is_mortgage_lender("Floriusstraat 12")   # a phrase, not a substring
    assert not is_mortgage_lender(None)


def test_paypals_legal_form_is_a_payment_channel() -> None:
    assert is_payment_channel(PAYPAL)
    assert is_payment_channel("PAYPAL EUROPE S.A.R.L. ET CIE S.C.A")


@pytest.mark.parametrize(("alias", "source", "ok"), [
    ("c a", "curated", False), ("h m", "curated", False), ("q 8", "curated", False), ("v d", "places", False),
    ("c en a", "curated", True), ("ah to go", "curated", True),
    ("kfc", "curated", True), ("vgz", "curated", True),
    ("bus", "places", False), ("pro", "places", False), ("ups", "places", False), ("kfc", "user", False),
    ("jumbo", "places", True), ("albert heijn", "user", True), ("", "curated", False),
])
def test_alias_hygiene(alias: str, source: str, ok: bool) -> None:
    assert alias_is_hygienic(alias, source) is ok


def test_the_shipped_lists_carry_no_letter_soup() -> None:
    assert all(alias_is_hygienic(ns, "curated") for _n, _c, ns, _t in _curated_entries())
    recs = [{"clean_name": "C&A", "category_id": "cat_clothing", "country_code": "NL", "aliases": ["C A"]},
            {"clean_name": "Bus", "category_id": "cat_transport", "country_code": "NL"},
            {"clean_name": "Jumbo", "category_id": "cat_groceries", "country_code": "NL"}]
    assert [e["search_string"] for e in fixture_entries(recs)] == ["c en a", "jumbo"]


def test_the_party_behind_a_channel_comes_from_the_description_or_nowhere() -> None:
    assert channel_party("AAB RETAIL INZ TIKKIE", "SEPA iDEAL") is None
    assert channel_party("Tikkie", "SEPA Overboeking") is None
    assert channel_party("Tikkie", None) is None
    assert channel_party("STG MOLLIE PAYMENTS", "Thuisbezorgd.nl bestelling 4412") == "Thuisbezorgd.nl bestelling 4412"
    assert channel_party("Tikkie", "SEPA Overboeking | IBAN: NL00 | Naam: AAB INZ TIKKIE | Omschrijving: Tikkie ID 1") is None
    # a shop is not a channel, so there is no party to extract — the caller keeps the name
    assert channel_party("Albert Heijn 8500", "whatever") is None


def test_a_channel_has_no_memory_key_of_its_own() -> None:
    assert derive_keys("NL00ABNA0000000001", "AAB RETAIL INZ TIKKIE", "SEPA iDEAL") == []
    assert derive_keys("NL00ABNA0000000001", "STG MOLLIE PAYMENTS", "Thuisbezorgd.nl bestelling") == [("name", "thuisbezorgdnlbestelling")]
    # a shop keeps both keys exactly as before
    assert derive_keys("NL00ABNA0000000001", "Albert Heijn", "BEA") == [("iban", "NL00ABNA0000000001"), ("name", "albertheijn")]


def test_the_model_never_sees_the_rail() -> None:
    assert "tikkie" not in _featurize("AAB RETAIL INZ TIKKIE", "SEPA iDEAL")
    assert _featurize("STG MOLLIE PAYMENTS", "Thuisbezorgd.nl bestelling").startswith("thuisbezorgd.nl bestelling")
    assert _featurize("Albert Heijn 1234", "BEA").startswith("albert heijn albert heijn")


def test_a_channel_without_a_party_is_a_question_not_a_guess(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services import categorization

    monkeypatch.setattr(categorization, "suggest_from_text",
                        lambda *a, **k: [CategorySuggestion("cat_dining", 0.99)])
    tikkie = Transaction(id="t1", account_id=None, booking_date=None, amount=-12.0, currency="EUR",
                         counterparty_name="AAB RETAIL INZ TIKKIE", description="SEPA iDEAL")
    ev = _evaluate_ml_fallback(tikkie, ml_enabled=True, ml_confidence_threshold=0.65)
    assert not ev.matched and ev.detail == {"reason": "payment_channel_without_party"}
    shop = Transaction(id="t2", account_id=None, booking_date=None, amount=-12.0, currency="EUR",
                       counterparty_name="Snackbar De Hoek", description="BEA")
    assert _evaluate_ml_fallback(shop, ml_enabled=True, ml_confidence_threshold=0.65).matched


@pytest.mark.asyncio
async def test_c_en_a_no_longer_catches_paypal(db_session: AsyncSession) -> None:
    await _seed(db_session, "cat_clothing")
    await bulk_upsert_aliases(db_session, [("C&A", "cat_clothing", normalize_name("C&A"), "name")], source="curated")
    await db_session.flush()
    assert (await lookup_merchant(db_session, None, PAYPAL, "SEPA iDEAL")) is None
    assert (await lookup_merchant(db_session, None, "C&A 101 VOORBEELDSTAD")) == "cat_clothing"


@pytest.mark.asyncio
async def test_a_correction_on_a_channel_learns_the_party_or_nothing(db_session: AsyncSession) -> None:
    await _seed(db_session, "cat_dining")
    await learn_merchant_alias(db_session, "AAB RETAIL INZ TIKKIE", "NL00ABNA0000000001", "cat_dining", description="SEPA iDEAL")
    assert (await db_session.execute(select(MerchantAlias).where(MerchantAlias.source == "user"))).scalars().all() == []
    await learn_merchant_alias(db_session, "STG MOLLIE PAYMENTS", "NL00ABNA0000000001", "cat_dining",
                               description="Thuisbezorgd.nl bestelling 4412")
    learned = {a.search_string for a in (await db_session.execute(select(MerchantAlias).where(MerchantAlias.source == "user"))).scalars().all()}
    assert "thuisbezorgd nl bestelling 4412" in learned or "thuisbezorgd nl" in learned
    assert not any("mollie" in s for s in learned)
    assert "NL00ABNA0000000001" not in learned


@pytest.mark.asyncio
async def test_the_prune_removes_seeded_soup_and_keeps_the_readers_own(db_session: AsyncSession) -> None:
    await _seed(db_session, "cat_clothing", "cat_transport")
    await bulk_upsert_aliases(db_session, [("C&A", "cat_clothing", "c a", "name"), ("KFC", "cat_clothing", "kfc", "name")],
                              source="curated")
    await bulk_upsert_aliases(db_session, [("Pro", "cat_transport", "pro", "name"), ("Bus", "cat_transport", "bus", "name")],
                              source="places")
    await bulk_upsert_aliases(db_session, [("H M", "cat_clothing", "h m", "name")], source="user")
    await db_session.flush()
    assert await prune_unhygienic_aliases(db_session) == 3
    left = {a.search_string for a in (await db_session.execute(select(MerchantAlias))).scalars().all()}
    assert left == {"kfc", "h m"}
    assert await prune_unhygienic_aliases(db_session) == 0
