"""Sync seeds a synced account's savings/checking type — but never overwrites a user's choice.

Pins the sticky-override invariant: once ``manual_account_kind`` is set (by a user, or by an earlier
seed), a later sync leaves it untouched. Seeding precedence: Enable Banking ``cash_account_type`` ->
account-name heuristic -> ``None``.
"""
import pytest
from sqlalchemy import select

from app.models.account import Account
from app.services.sync_service import _seed_account_kind, _upsert_accounts


def test_seed_precedence():
    # cash_account_type wins over the name.
    assert _seed_account_kind({"cash_account_type": "SVGS"}, "Betaalrekening") == "savings"
    assert _seed_account_kind({"cash_account_type": "CACC"}, "Spaarrekening") == "checking"
    # name heuristic only when the type is absent.
    assert _seed_account_kind({}, "ING Spaarrekening") == "savings"
    assert _seed_account_kind({}, "Épargne Livret A") == "savings"
    assert _seed_account_kind({}, "Betaalrekening") is None
    assert _seed_account_kind({}, "") is None


@pytest.mark.asyncio
async def test_sync_seeds_untyped_synced_account(db_session):
    raw = [
        {
            "uid": "eb_seed_1",
            "identification": {"iban": "NL91ABNA0417164300"},
            "name": "Spaar Plus",
            "currency": "EUR",
            "balance": 1000.0,
            "cash_account_type": "SVGS",
        }
    ]
    await _upsert_accounts(db_session, raw)
    await db_session.commit()

    acc = (await db_session.execute(select(Account).where(Account.id == "eb_seed_1"))).scalar_one()
    assert acc.manual_account_kind == "savings"  # seeded from SVGS
    assert acc.is_manual is False  # still a synced account


@pytest.mark.asyncio
async def test_sync_never_overwrites_user_set_kind(db_session):
    # A synced account the user has explicitly typed "savings".
    db_session.add(
        Account(
            id="eb_user_1",
            iban="NL44RABO0123456789",
            name="My Savings",
            balance=500.0,
            currency="EUR",
            is_active=True,
            is_manual=False,
            is_own_account=True,
            manual_account_kind="savings",
        )
    )
    await db_session.commit()

    # A later sync whose cash_account_type would otherwise seed "checking".
    raw = [
        {
            "uid": "eb_user_1",
            "identification": {"iban": "NL44RABO0123456789"},
            "name": "My Savings",
            "currency": "EUR",
            "balance": 600.0,
            "cash_account_type": "CACC",
        }
    ]
    await _upsert_accounts(db_session, raw)
    await db_session.commit()

    acc = await db_session.get(Account, "eb_user_1")
    await db_session.refresh(acc)
    assert acc.manual_account_kind == "savings"  # STICKY: the user's choice is untouched
    assert acc.balance == 600.0  # balance is still refreshed by the sync
