"""The one-sided-internal guard respects a manual 'NOT internal' block on the opposite
side even when that block's amount drifts by sub-cent FX/fee rounding — mirroring the
pairing path's MONEY_EPSILON tolerance (delta audit money finding). An exact float `==`
would miss the drift and wrongly re-flag a leg the user explicitly marked not-internal,
while a leg a full cent apart must NOT block."""
from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import MONEY_EPSILON
from app.models.account import Account
from app.models.transaction import Transaction
from app.services.transfer_matcher import match_internal_transfers

pytestmark = pytest.mark.asyncio

_A_IBAN = "NL00BLKA000000000001"
_B_IBAN = "NL00BLKB000000000002"


async def _seed(db: AsyncSession, block_amount: float | None) -> None:
    """A debit on own account A whose counterparty is own account B (so it would be flagged
    one-sided internal). With no matching credit leg, the only thing that can stop the flag
    is a manual override on B explicitly marked NOT internal."""
    db.add_all(
        [
            Account(id="blkA", iban=_A_IBAN, name="Blk A", balance=0.0, currency="EUR",
                    is_active=True, is_manual=False, is_own_account=True),
            Account(id="blkB", iban=_B_IBAN, name="Blk B", balance=0.0, currency="EUR",
                    is_active=True, is_manual=False, is_own_account=True),
        ]
    )
    await db.flush()
    d = date(2026, 1, 15)
    db.add(Transaction(id="blkD", account_id="blkA", booking_date=d, value_date=d,
                       amount=-100.00, currency="EUR", counterparty_iban=_B_IBAN,
                       counterparty_name="Blk B", is_internal_transfer=False,
                       is_manual_override=False))
    if block_amount is not None:
        # Manual override on B, explicitly NOT internal (the user's decision to respect).
        db.add(Transaction(id="blkBlock", account_id="blkB", booking_date=d, value_date=d,
                           amount=block_amount, currency="EUR", counterparty_iban=_A_IBAN,
                           counterparty_name="Blk A", is_internal_transfer=False,
                           is_manual_override=True))
    await db.commit()


async def _debit_flagged_internal(db: AsyncSession) -> bool:
    await match_internal_transfers(db, adjust_manual_balances=False)
    await db.commit()
    debit = await db.get(Transaction, "blkD")
    assert debit is not None
    return debit.is_internal_transfer


async def test_no_block_flags_one_sided_internal(db_session: AsyncSession) -> None:
    """Sanity: with no opposing block, the one-sided debit is flagged internal."""
    await _seed(db_session, block_amount=None)
    assert await _debit_flagged_internal(db_session) is True


async def test_exact_block_prevents_flag(db_session: AsyncSession) -> None:
    """Baseline: an exact-amount manual 'not internal' block prevents the flag."""
    await _seed(db_session, block_amount=100.00)
    assert await _debit_flagged_internal(db_session) is False


async def test_subcent_drift_block_still_prevents_flag(db_session: AsyncSession) -> None:
    """The fix: a block €0.004 apart (< MONEY_EPSILON) still blocks — exact == would miss it."""
    assert MONEY_EPSILON > 0.004
    await _seed(db_session, block_amount=100.004)
    assert await _debit_flagged_internal(db_session) is False


async def test_full_cent_apart_block_does_not_prevent_flag(db_session: AsyncSession) -> None:
    """A block a full cent apart (> MONEY_EPSILON) must NOT over-block — the debit is flagged."""
    assert MONEY_EPSILON < 0.01
    await _seed(db_session, block_amount=100.01)
    assert await _debit_flagged_internal(db_session) is True
