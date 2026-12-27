"""The internal-transfer matcher must IGNORE rows it is not allowed to touch. Each test seeds a
debit+credit pair that WOULD pair (a rank-0 setup), flips exactly one exclusion, and asserts the
pair is not linked — so removing the corresponding query filter (a surviving mutant) re-pairs the
excluded row and fails the test.

Intended behaviour (not "what the code does"):
- only unmatched rows are scanned — the matcher is idempotent
  (docs/rules/backend-architecture.md: "only unmatched transactions trigger updates"); a debit a
  run flagged one-sided is unmatched, and pairs with a credit a later run finds (#2826, APP-14);
- a user's manual override is authoritative and never overwritten by the matcher;
- a soft-merged hidden duplicate (``duplicate_of_id`` set) never participates (ADR-0013);
- only ACTIVE OWN accounts are considered (docs: classification depends on ``is_own_account``).
"""
from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.services.transfer_matcher import match_internal_transfers

pytestmark = pytest.mark.asyncio

_A_IBAN = "NL00EXCA000000000001"
_B_IBAN = "NL00EXCB000000000002"
_C_IBAN = "NL00EXCC000000000003"


async def _seed_pair(
    db: AsyncSession,
    *,
    debit_kw: dict | None = None,
    credit_kw: dict | None = None,
    acct_a_kw: dict | None = None,
) -> None:
    """Two own accounts A/B and a debit (A→B) + credit (B→A) that reference each other by IBAN on
    the same day, identical amount — a pair that pairs unless an override below suppresses it.
    A non-matching 'keeper' row (unique amount) exists so a duplicate override can point its
    self-referential ``duplicate_of_id`` at a real row."""
    acct_a = {"id": "excA", "iban": _A_IBAN, "name": "Exc A", "balance": 0.0, "currency": "EUR",
              "is_active": True, "is_manual": False, "is_own_account": True}
    acct_a.update(acct_a_kw or {})
    db.add_all(
        [
            Account(**acct_a),
            Account(id="excB", iban=_B_IBAN, name="Exc B", balance=0.0, currency="EUR",
                    is_active=True, is_manual=False, is_own_account=True),
        ]
    )
    await db.flush()
    d = date(2026, 3, 10)
    # Keeper: a survivor row for duplicate_of_id to reference; its unique amount never pairs.
    db.add(Transaction(id="excKeep", account_id="excA", booking_date=d, value_date=d, amount=-99.0,
                       currency="EUR", is_internal_transfer=False, is_manual_override=False))
    debit = {"id": "excD", "account_id": "excA", "booking_date": d, "value_date": d,
             "amount": -10.0, "currency": "EUR", "counterparty_iban": _B_IBAN,
             "counterparty_name": "Exc B", "is_internal_transfer": False,
             "is_manual_override": False}
    debit.update(debit_kw or {})
    credit = {"id": "excC", "account_id": "excB", "booking_date": d, "value_date": d,
              "amount": 10.0, "currency": "EUR", "counterparty_iban": _A_IBAN,
              "counterparty_name": "Exc A", "is_internal_transfer": False,
              "is_manual_override": False}
    credit.update(credit_kw or {})
    db.add_all([Transaction(**debit), Transaction(**credit)])
    await db.commit()


async def _debit_paired(db: AsyncSession) -> bool:
    debit = await db.get(Transaction, "excD")
    assert debit is not None
    return debit.matched_transfer_id is not None


async def test_baseline_pair_links(db_session: AsyncSession) -> None:
    """Setup sanity: with no exclusion the pair DOES link, so a below-test's 'not linked' is
    caused by the exclusion under test, not by a broken setup."""
    await _seed_pair(db_session)
    await match_internal_transfers(db_session, adjust_manual_balances=False)
    assert await _debit_paired(db_session) is True


async def test_manual_override_debit_is_ignored(db_session: AsyncSession) -> None:
    # Rule: a user's manual override is authoritative — the matcher never re-links it.
    await _seed_pair(db_session, debit_kw={"is_manual_override": True})
    await match_internal_transfers(db_session, adjust_manual_balances=False)
    assert await _debit_paired(db_session) is False


async def test_a_one_sided_debit_pairs_with_the_credit_a_later_run_finds(db_session: AsyncSession) -> None:
    # Rule (#2826, APP-14): a debit an earlier run flagged without its other leg is still unmatched,
    # so a run that finds the credit pairs it. Left alone, the credit counted as income.
    await _seed_pair(db_session, debit_kw={"is_internal_transfer": True})
    await match_internal_transfers(db_session, adjust_manual_balances=False)
    assert await _debit_paired(db_session) is True


async def test_hidden_duplicate_debit_is_ignored(db_session: AsyncSession) -> None:
    # Rule: a soft-merged hidden duplicate (ADR-0013) never participates in matching.
    await _seed_pair(db_session, debit_kw={"duplicate_of_id": "excKeep"})
    await match_internal_transfers(db_session, adjust_manual_balances=False)
    assert await _debit_paired(db_session) is False


async def test_hidden_duplicate_credit_is_unavailable(db_session: AsyncSession) -> None:
    # Rule: a hidden-duplicate credit is not a candidate, so the debit finds no match (ADR-0013).
    await _seed_pair(db_session, credit_kw={"duplicate_of_id": "excKeep"})
    await match_internal_transfers(db_session, adjust_manual_balances=False)
    assert await _debit_paired(db_session) is False


async def test_inactive_account_is_not_own(db_session: AsyncSession) -> None:
    # Rule: only ACTIVE own accounts are indexed, so a debit on an inactive account is not matched.
    await _seed_pair(db_session, acct_a_kw={"is_active": False})
    await match_internal_transfers(db_session, adjust_manual_balances=False)
    assert await _debit_paired(db_session) is False


async def test_non_own_account_is_excluded(db_session: AsyncSession) -> None:
    # Rule: classification depends on is_own_account — a non-own account is not part of the index.
    await _seed_pair(db_session, acct_a_kw={"is_own_account": False})
    await match_internal_transfers(db_session, adjust_manual_balances=False)
    assert await _debit_paired(db_session) is False


async def test_credit_pointing_at_another_own_account_does_not_link(
    db_session: AsyncSession,
) -> None:
    """Rule (the guard at transfer_matcher.py ~L327): a credit whose counterparty-IBAN names a
    DIFFERENT own account is not this debit's reverse leg, so it must not link even with a perfect
    amount+date match. K3 established that rank 3 is dead code, so this ``continue`` is the sole
    protection against a contradictory-IBAN false match — pin it directly."""
    db_session.add_all(
        [
            Account(id="excA", iban=_A_IBAN, name="Exc A", balance=0.0, currency="EUR",
                    is_active=True, is_manual=False, is_own_account=True),
            Account(id="excB", iban=_B_IBAN, name="Exc B", balance=0.0, currency="EUR",
                    is_active=True, is_manual=False, is_own_account=True),
            Account(id="excC", iban=_C_IBAN, name="Exc C", balance=0.0, currency="EUR",
                    is_active=True, is_manual=False, is_own_account=True),
        ]
    )
    await db_session.flush()
    d = date(2026, 3, 10)
    db_session.add(Transaction(id="excD", account_id="excA", booking_date=d, value_date=d,
                               amount=-10.0, currency="EUR", counterparty_iban=_B_IBAN,
                               counterparty_name="Exc B", is_internal_transfer=False,
                               is_manual_override=False))
    # Sits on B, same amount+date, but declares its counterparty is C — not the debit's account A.
    db_session.add(Transaction(id="excCtx", account_id="excB", booking_date=d, value_date=d,
                               amount=10.0, currency="EUR", counterparty_iban=_C_IBAN,
                               counterparty_name="Exc C", is_internal_transfer=False,
                               is_manual_override=False))
    await db_session.commit()
    await match_internal_transfers(db_session, adjust_manual_balances=False)
    debit = await db_session.get(Transaction, "excD")
    assert debit is not None and debit.matched_transfer_id is None
