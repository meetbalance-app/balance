"""A row typed by hand and saved without a category is filed by the engine like any other (#1388).

WHAT THIS PINS. The form's empty choice read "— Automatic —", and the endpoint stored it as
`cat_uncategorized` with `is_manual_override` and `is_locked_by_user` set. The engine, every rule,
every sync and every re-sort skip a row with those flags, so "Automatic" meant "Uncategorized, for
good". The owner's answer of 24 September 2026: the engine files that row the way it files every
other one, and the empty choice is called "No category". A category the reader picked, and a
transfer, stay the reader's own and stay locked.

WHICH TESTS ARE THE CHANGE. The first three fail on the endpoint before it: the row came back
locked in Uncategorized, a rule written afterwards never reached it, and the bank leg of the same
move could not pair with it (the locked row blocked the transfer pass instead). The last two pass
before and after; they pin the half that must not move.

The write lives in `endpoints/transactions.py`, a STOP path.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.rule import Rule
from app.models.transaction import Transaction
from app.services.categorization import recategorize_all
from app.services.transfer_matcher import match_internal_transfers

pytestmark = pytest.mark.asyncio

IBAN_CHK = "NL00NOCATCHK00013881"
IBAN_SAV = "NL00NOCATSAV00013882"
_D = date(2026, 5, 10)
_CREATED = datetime(2026, 1, 1, 12, 0)
# A counterparty no stage but a rule can place: no merchant, no word of the business lexicon.
_NOBODY = "Qwyx Vlorp"


async def _accounts(db: AsyncSession) -> None:
    db.add_all(
        [
            Account(
                id="chk1388", iban=IBAN_CHK, name="Checking", balance=0.0, currency="EUR",
                is_active=True, is_manual=False, is_own_account=True, created_at=_CREATED,
            ),
            Account(
                id="sav1388", iban=IBAN_SAV, name="Savings", balance=1000.0, currency="EUR",
                is_active=True, is_manual=True, is_own_account=True, created_at=_CREATED,
            ),
        ]
    )
    await db.commit()


def _rule(pattern: str, category_id: str) -> Rule:
    return Rule(
        pattern=pattern, match_field="counterparty_name", category_id=category_id,
        priority=100, is_active=True,
    )


async def _typed(client: AsyncClient, **body: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "account_id": "sav1388", "booking_date": _D.isoformat(), "amount": 25.0,
        "kind": "expense", **body,
    }
    resp = await client.post("/api/v1/transactions/manual", json=payload)
    assert resp.status_code == 201, resp.text
    return dict(resp.json())


async def _balance(db: AsyncSession, account_id: str) -> float:
    account = await db.get(Account, account_id)
    assert account is not None
    await db.refresh(account)
    return account.balance


async def _stored(db: AsyncSession, txn_id: str) -> Transaction:
    row = await db.get(Transaction, txn_id)
    assert row is not None
    return row


async def test_a_rule_files_it_the_moment_it_is_saved(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _accounts(db_session)
    db_session.add(_rule("Vlorp", "cat_groceries"))
    await db_session.commit()

    row = await _typed(client, counterparty_name=_NOBODY)

    assert row["category_id"] == "cat_groceries", "the engine filed it, as it files a synced row"
    assert row["categorization_source"] == "rule"
    assert row["is_manual_override"] is False
    assert row["is_locked_by_user"] is False


async def test_a_row_nothing_places_waits_unlocked_and_a_later_rule_reaches_it(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _accounts(db_session)
    row = await _typed(client, counterparty_name=_NOBODY)
    assert row["category_id"] == "cat_uncategorized", "nothing placed it, so it waits"
    assert row["is_manual_override"] is False
    assert row["is_locked_by_user"] is False

    db_session.add(_rule("Vlorp", "cat_groceries"))
    await db_session.commit()
    await recategorize_all(db_session)
    await db_session.commit()

    stored = await _stored(db_session, row["id"])
    assert stored.category_id == "cat_groceries", (
        "a rule written afterwards files it; the old lock kept it in Uncategorized for good"
    )


async def test_its_bank_leg_pairs_with_it_and_the_balance_moves_once(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _accounts(db_session)
    row = await _typed(client, amount=100.0, kind="income")
    assert await _balance(db_session, "sav1388") == pytest.approx(1100.0)

    db_session.add(
        Transaction(
            id="d1388", account_id="chk1388", booking_date=_D, value_date=_D, amount=-100.0,
            currency="EUR", counterparty_iban=IBAN_SAV, counterparty_name="Savings",
        )
    )
    await db_session.commit()
    await match_internal_transfers(db_session, timeframe_days=2, adjust_manual_balances=True)
    await db_session.commit()

    bank = await _stored(db_session, "d1388")
    typed = await _stored(db_session, row["id"])
    assert bank.is_internal_transfer and bank.matched_transfer_id == typed.id, "one move, two legs"
    assert typed.is_internal_transfer and typed.matched_transfer_id == bank.id
    assert bank.moved_manual_account_id is None, "the pair moved nothing; the typed row already did"
    assert await _balance(db_session, "sav1388") == pytest.approx(1100.0), "counted once, not twice"


async def test_a_category_the_reader_picked_is_still_theirs(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _accounts(db_session)
    db_session.add(_rule("Vlorp", "cat_groceries"))
    await db_session.commit()

    row = await _typed(client, counterparty_name=_NOBODY, category_id="cat_dining")
    assert row["category_id"] == "cat_dining"
    assert row["is_manual_override"] is True
    assert row["is_locked_by_user"] is True

    await recategorize_all(db_session)
    await db_session.commit()
    stored = await _stored(db_session, row["id"])
    assert stored.category_id == "cat_dining", "a rule that disagrees does not move it"


async def test_a_transfer_is_still_the_readers_own_conclusion(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _accounts(db_session)
    row = await _typed(client, amount=-30.0, kind="transfer")
    assert row["category_id"] == "cat_internal"
    assert row["is_internal_transfer"] is True
    assert row["is_manual_override"] is True
    assert row["is_locked_by_user"] is True
