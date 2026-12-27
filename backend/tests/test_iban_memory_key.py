"""#1302 (22 September 2026): the counterparty IBAN is a memory key beside the name —
and a chain's store numbers do not make its IBAN a shared account."""
from __future__ import annotations

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.category import Category
from app.models.category_memory import CategoryMemory
from app.models.transaction import Transaction
from app.services.category_memory import _is_shared_iban, lookup_category, remember_override
from app.services.merchant_lookup import merchant_identity

IBAN = "NL91ABNA0417164300"


def test_store_numbers_towns_and_legal_forms_are_not_other_merchants() -> None:
    assert merchant_identity("AH 5678 DORP") == merchant_identity("AH 1234 VOORBEELDSTAD") == "ah"
    assert merchant_identity("Fonq") == merchant_identity("FONQ B.V.") == "fonq"
    assert merchant_identity("NS GROEP IZ NS REIZIGERS") == merchant_identity("NS Groep") == "ns"
    assert merchant_identity("Bakkerij Bart 12 Voorbeeldstad") == merchant_identity("Bakkerij Bart 34 Dorp")
    assert merchant_identity("Picnic") != merchant_identity("Wehkamp")
    assert merchant_identity("AAB RETAIL INZ TIKKIE") == "<payment channel>"
    assert merchant_identity("5678") == ""


async def _rows(db: AsyncSession, names: list[str]) -> list[Transaction]:
    present = set((await db.execute(select(Category.id))).scalars().all())
    if "cat_groceries" not in present:
        db.add(Category(id="cat_groceries", name="cat_groceries", monthly_budget=0.0, is_system=True))
    db.add(Account(id="acc_r7", iban="NL00TEST0000000001", name="Rekening r7", balance=1000.0, currency="EUR", is_active=True))
    await db.flush()
    from datetime import date

    txns = [Transaction(id=f"r7_{i}", account_id="acc_r7", booking_date=date(2026, 9, 1 + i), amount=-20.0 - i, currency="EUR",
                        counterparty_name=n, counterparty_iban=IBAN, description="BEA") for i, n in enumerate(names)]
    db.add_all(txns)
    await db.flush()
    return txns


@pytest.mark.asyncio
async def test_a_chain_with_store_numbers_keeps_its_iban_key(db_session: AsyncSession) -> None:
    rows = await _rows(db_session, ["Bakkerij Bart 12 Voorbeeldstad", "Bakkerij Bart 34 Dorp", "BAKKERIJ BART 56"])
    assert not await _is_shared_iban(db_session, IBAN)
    await remember_override(db_session, rows[0], "cat_groceries")
    kinds = {m.key_kind for m in (await db_session.execute(select(CategoryMemory))).scalars().all()}
    assert kinds == {"iban", "name"}
    # the other store, a different name key, is answered through the IBAN
    assert await lookup_category(db_session, IBAN, "Bakkerij Bart 34 Dorp") == "cat_groceries"


@pytest.mark.asyncio
async def test_a_channel_on_an_iban_makes_it_a_collection_account(db_session: AsyncSession) -> None:
    await _rows(db_session, ["STG MOLLIE PAYMENTS"])
    assert await _is_shared_iban(db_session, IBAN)


@pytest.mark.asyncio
async def test_two_merchants_on_one_iban_still_make_it_shared(db_session: AsyncSession) -> None:
    rows = await _rows(db_session, ["Picnic", "Wehkamp"])
    assert await _is_shared_iban(db_session, IBAN)
    await remember_override(db_session, rows[0], "cat_groceries")
    kinds = {m.key_kind for m in (await db_session.execute(select(CategoryMemory))).scalars().all()}
    assert kinds == {"name"}
    assert await lookup_category(db_session, IBAN, "Wehkamp") is None
