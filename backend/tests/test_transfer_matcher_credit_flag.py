"""Pin the credit-side candidate rule and the one-sided manual-block guard (#170 Step-2 triage).

Intended behaviour (owner-confirmed spec, 2026-07-24):
- a credit is a match candidate when it is EITHER normal/unprocessed
  (``is_internal_transfer=False & is_manual_override=False``) OR user-confirmed internal
  (``is_internal_transfer=True & is_manual_override=True``). A debit may link to a confirmed
  credit, but the matcher never rewrites the user's flags on it;
- the other two flag combinations are NOT candidates: internal-without-override with a link
  already belongs to a matched pair, and override-marked-NOT-internal is the user saying "not a
  transfer". Internal-without-override with no link, no pot it moved and nothing linking to it is a
  leg an earlier run flagged one-sided, and a candidate again since #2924;
- the one-sided pass must NOT flag a candidate when a manual-block row exists on the target
  account (override, NOT-internal, the same amount in whole minor units as stored, #1849, and the
  date window) — a block leg off the grid blocks by its twin, not by its fraction;
- ``adjust_manual_balances`` defaults to True: a one-sided match into a manual own account
  adjusts that account's balance unless the caller opts out.
"""
from __future__ import annotations

from datetime import date, datetime

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.services.transfer_matcher import match_internal_transfers

pytestmark = pytest.mark.asyncio

_A_IBAN = "NL00CFA0000000000001"
_B_IBAN = "NL00CFB0000000000002"
_D = date(2026, 3, 10)
_CREATED_BEFORE = datetime(2026, 1, 1, 12, 0)


async def _seed_accounts(db: AsyncSession, *, b_manual: bool = False) -> None:
    """Both accounts exist BEFORE the fixtures they carry.

    `created_at` is stated rather than left to the server default, which would stamp them with
    the moment the test runs — after the March-2026 transactions below. The manual-balance
    adjustment only acts on transfers booked from the account's creation day onward, so an
    inherited stamp would quietly stop the one test in this file that asserts it fires.
    """
    db.add_all(
        [
            Account(id="cfA", iban=_A_IBAN, name="Cf A", balance=0.0, currency="EUR",
                    is_active=True, is_manual=False, is_own_account=True,
                    created_at=_CREATED_BEFORE),
            Account(id="cfB", iban=_B_IBAN, name="Cf B", balance=0.0, currency="EUR",
                    is_active=True, is_manual=b_manual, is_own_account=True,
                    created_at=_CREATED_BEFORE),
        ]
    )
    await db.flush()


def _debit(tid: str = "cfD", amount: float = -10.0, **kw) -> Transaction:
    base = {"id": tid, "account_id": "cfA", "booking_date": _D, "value_date": _D, "amount": amount,
                "currency": "EUR", "counterparty_iban": _B_IBAN, "counterparty_name": "Cf B",
                "is_internal_transfer": False, "is_manual_override": False}
    base.update(kw)
    return Transaction(**base)


def _credit(tid: str = "cfC", amount: float = 10.0, **kw) -> Transaction:
    base = {"id": tid, "account_id": "cfB", "booking_date": _D, "value_date": _D, "amount": amount,
                "currency": "EUR", "counterparty_iban": _A_IBAN, "counterparty_name": "Cf A",
                "is_internal_transfer": False, "is_manual_override": False}
    base.update(kw)
    return Transaction(**base)


async def test_user_confirmed_internal_credit_is_linkable(db_session: AsyncSession) -> None:
    """Spec: internal + manual-override on the credit means the user CONFIRMED it is internal —
    the debit links to it, and the credit's own flags are left exactly as the user set them."""
    await _seed_accounts(db_session)
    db_session.add_all([_debit(), _credit(is_internal_transfer=True, is_manual_override=True)])
    await db_session.commit()

    await match_internal_transfers(db_session, adjust_manual_balances=False)

    debit = await db_session.get(Transaction, "cfD")
    credit = await db_session.get(Transaction, "cfC")
    assert debit is not None and credit is not None
    assert debit.is_internal_transfer is True
    assert debit.matched_transfer_id == "cfC"
    # The confirmed credit is linked back because its slot was still empty.
    assert credit.matched_transfer_id == "cfD"


async def test_confirmed_credit_keeps_its_existing_link(db_session: AsyncSession) -> None:
    """The manual-override protection itself: a user-confirmed credit that is ALREADY linked to
    another transaction must keep that link — the matcher fills an empty slot, it never re-points
    one the user's own classification produced.

    This is the observable half of the rule. Asserting the credit's flags after a match cannot
    fail (the matcher never writes ``is_manual_override``, and only ever writes
    ``is_internal_transfer = True``, which a confirmed-internal credit already carries), so a
    flags-only assertion passes even with the whole ``if not credit.is_manual_override`` guard
    deleted. The pre-existing ``matched_transfer_id`` is what actually differs between the
    protected and the unconditional path.
    """
    await _seed_accounts(db_session)
    db_session.add_all(
        [
            _debit(),
            _credit(is_internal_transfer=True, is_manual_override=True,
                    matched_transfer_id="cfPrior"),
            # The counterpart the user's own link points at (own account, so it is indexed).
            Transaction(id="cfPrior", account_id="cfA", booking_date=_D, value_date=_D,
                        amount=-77.0, currency="EUR", is_internal_transfer=True,
                        is_manual_override=True, matched_transfer_id="cfC"),
        ]
    )
    await db_session.commit()

    await match_internal_transfers(db_session, adjust_manual_balances=False)

    credit = await db_session.get(Transaction, "cfC")
    assert credit is not None
    assert credit.matched_transfer_id == "cfPrior", (
        "the matcher re-pointed a user-confirmed link — the manual-override guard is gone"
    )


async def test_override_not_internal_credit_is_not_a_candidate(db_session: AsyncSession) -> None:
    """Spec: override + NOT-internal is the user's 'this is not a transfer' — never linkable."""
    await _seed_accounts(db_session)
    db_session.add_all([_debit(), _credit(is_internal_transfer=False, is_manual_override=True)])
    await db_session.commit()

    await match_internal_transfers(db_session, adjust_manual_balances=False)

    debit = await db_session.get(Transaction, "cfD")
    assert debit is not None and debit.matched_transfer_id is None


async def test_already_internal_credit_without_override_is_not_a_candidate(
    db_session: AsyncSession,
) -> None:
    """Spec: internal-without-override with a link already belongs to a matched pair — not a fresh
    candidate (one with no link is a one-sided leg, `test_a_one_sided_credit_pairs_again.py`)."""
    await _seed_accounts(db_session)
    db_session.add_all([
        _debit(),
        _debit(tid="cfPaired", is_internal_transfer=True),
        _credit(is_internal_transfer=True, is_manual_override=False, matched_transfer_id="cfPaired"),
    ])
    await db_session.commit()

    await match_internal_transfers(db_session, adjust_manual_balances=False)

    debit = await db_session.get(Transaction, "cfD")
    assert debit is not None and debit.matched_transfer_id is None


async def test_one_sided_to_own_account_is_flagged(db_session: AsyncSession) -> None:
    """Baseline for the block tests below: no credit leg at all → the one-sided pass flags the
    debit internal (own counterparty account) without a matched counterpart."""
    await _seed_accounts(db_session)
    db_session.add(_debit(tid="cfOs"))
    await db_session.commit()

    await match_internal_transfers(db_session, adjust_manual_balances=False)

    txn = await db_session.get(Transaction, "cfOs")
    assert txn is not None
    assert txn.is_internal_transfer is True
    assert txn.matched_transfer_id is None


async def test_manual_block_row_prevents_one_sided_flag(db_session: AsyncSession) -> None:
    """Spec: a manual-block row (override, NOT-internal, matching amount+window on the target
    account) is the user saying the counterpart is NOT internal — the one-sided pass must skip."""
    await _seed_accounts(db_session)
    db_session.add_all(
        [
            _debit(tid="cfOsB"),
            # The block: user explicitly marked the would-be counterpart as NOT internal.
            _credit(tid="cfBlock", is_internal_transfer=False, is_manual_override=True),
        ]
    )
    await db_session.commit()

    await match_internal_transfers(db_session, adjust_manual_balances=False)

    txn = await db_session.get(Transaction, "cfOsB")
    assert txn is not None and txn.is_internal_transfer is False


async def test_manual_block_a_cent_apart_as_stored_does_not_hold(db_session: AsyncSession) -> None:
    """A block of 10.004 is 10.00 as stored and the debit of 10.008 is 10.01 (#1849): a cent apart,
    so the block does not hold and the debit is flagged. The float looked in the NEIGHBOURING cent
    bucket (round(10.004, 2) against round(10.008, 2)) and held it back."""
    await _seed_accounts(db_session)
    db_session.add_all(
        [
            _debit(tid="cfOsN", amount=-10.008),
            _credit(tid="cfBlockN", amount=10.004,
                    is_internal_transfer=False, is_manual_override=True),
        ]
    )
    await db_session.commit()

    await match_internal_transfers(db_session, adjust_manual_balances=False)

    txn = await db_session.get(Transaction, "cfOsN")
    assert txn is not None and txn.is_internal_transfer is True


async def test_adjust_manual_balances_defaults_to_true(db_session: AsyncSession) -> None:
    """Calling WITHOUT the keyword must adjust the manual target account's balance — the opt-out
    is explicit, not the default (sync flows rely on this)."""
    await _seed_accounts(db_session, b_manual=True)
    db_session.add(_debit(tid="cfDflt", amount=-25.0))
    await db_session.commit()

    await match_internal_transfers(db_session)

    txn = await db_session.get(Transaction, "cfDflt")
    account = await db_session.get(Account, "cfB")
    assert txn is not None and txn.is_internal_transfer is True
    assert account is not None
    assert account.balance == pytest.approx(25.0)  # 0.0 - (-25.0)


async def test_sub_euro_pair_still_links(db_session: AsyncSession) -> None:
    """The credit pool includes ANY positive amount — a €0.50 transfer is as internal as a €500
    one. (Deterministically kills the `amount > 0` → `> 1` boundary mutant that only a lucky
    Hypothesis example used to reach.)"""
    await _seed_accounts(db_session)
    db_session.add_all([_debit(tid="cfSub", amount=-0.5), _credit(tid="cfSubC", amount=0.5)])
    await db_session.commit()

    await match_internal_transfers(db_session, adjust_manual_balances=False)

    debit = await db_session.get(Transaction, "cfSub")
    assert debit is not None and debit.matched_transfer_id == "cfSubC"


async def test_manual_block_holds_on_one_twin_off_the_grid(
    db_session: AsyncSession,
) -> None:
    """Two amounts off the grid with one twin: the block of 10.006 and the debit of 10.008 are
    both 10.01 as stored (#1849), so the block holds. Until #1849 this test pinned the +0.01
    neighbour bucket of the float lookup (10.002 against 10.006), which is gone with the buckets.

    A leg the user explicitly marked NOT internal must keep blocking, or the one-sided pass hides
    a real transaction as a transfer.
    """
    await _seed_accounts(db_session)
    db_session.add_all(
        [
            _debit(tid="cfOsU", amount=-10.008),
            _credit(tid="cfBlockU", amount=10.006,
                    is_internal_transfer=False, is_manual_override=True),
        ]
    )
    await db_session.commit()

    await match_internal_transfers(db_session, adjust_manual_balances=False)

    txn = await db_session.get(Transaction, "cfOsU")
    assert txn is not None and txn.is_internal_transfer is False
