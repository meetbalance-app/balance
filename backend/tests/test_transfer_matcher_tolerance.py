"""§4.1-M3: the internal-transfer matcher pairs two legs when their amounts agree to the cent —
while amounts a *full* cent apart (€10.00 vs €10.01) are NOT paired. Guards the rule against both
over- and under-matching.

SINCE #1849 (ADR-0045) "to the cent" is the same whole number of minor units: each leg's
`amount_minor` twin, which #1847's triggers write as the amount to the cent, a half away from zero.
Until then it was within ``MONEY_EPSILON`` (half a cent) on floats, read from three cent buckets.
An amount off the grid therefore pairs by its twin: 10.004 is 10.00 and pairs with it, and two
amounts on either side of a half cent (10.004 and 10.006) are two cents, where the float paired them
0.002 apart. Every stored amount is on the grid (#1811), so the second case cannot arise there;
`test_transfer_matcher_parity.py` counts it on a table."""
from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import MONEY_EPSILON
from app.models.account import Account
from app.models.transaction import Transaction
from app.services.transfer_matcher import match_internal_transfers

pytestmark = pytest.mark.asyncio

_A_IBAN = "NL00TOLA000000000001"
_B_IBAN = "NL00TOLB000000000002"


async def _seed_leg_pair(db: AsyncSession, debit_amount: float, credit_amount: float) -> None:
    """Two own accounts with one debit (account A) and one credit (account B) that
    reference each other by IBAN, same booking date — the ideal (rank-0) pairing setup."""
    db.add_all(
        [
            Account(id="tolA", iban=_A_IBAN, name="Tol A", balance=0.0, currency="EUR",
                    is_active=True, is_manual=False, is_own_account=True),
            Account(id="tolB", iban=_B_IBAN, name="Tol B", balance=0.0, currency="EUR",
                    is_active=True, is_manual=False, is_own_account=True),
        ]
    )
    await db.flush()
    d = date(2026, 1, 15)
    db.add(Transaction(id="tolD", account_id="tolA", booking_date=d, value_date=d,
                       amount=debit_amount, currency="EUR", counterparty_iban=_B_IBAN,
                       counterparty_name="Tol B", is_internal_transfer=False,
                       is_manual_override=False))
    db.add(Transaction(id="tolC", account_id="tolB", booking_date=d, value_date=d,
                       amount=credit_amount, currency="EUR", counterparty_iban=_A_IBAN,
                       counterparty_name="Tol A", is_internal_transfer=False,
                       is_manual_override=False))
    await db.commit()


async def _pair_links(db: AsyncSession) -> tuple[str | None, str | None]:
    """The two-way pair link is what the amount tolerance governs. (A leg may still be
    classified one-sided-internal because its counterparty is an own account — that is a
    separate, amount-independent path — so we assert specifically on ``matched_transfer_id``.)"""
    debit = await db.get(Transaction, "tolD")
    credit = await db.get(Transaction, "tolC")
    assert debit is not None and credit is not None
    return debit.matched_transfer_id, credit.matched_transfer_id


async def test_exact_pair_still_links(db_session: AsyncSession) -> None:
    """Baseline: identical amounts pair (unchanged behaviour)."""
    await _seed_leg_pair(db_session, debit_amount=-10.00, credit_amount=10.00)
    await match_internal_transfers(db_session, adjust_manual_balances=False)
    await db_session.commit()
    assert await _pair_links(db_session) == ("tolC", "tolD")


async def test_subcent_drift_within_epsilon_pairs(db_session: AsyncSession) -> None:
    """Legs €0.004 apart (< MONEY_EPSILON) still pair: 10.004 is stored as 10.00 (#1849)."""
    assert MONEY_EPSILON > 0.004  # documents the band this test lives in
    await _seed_leg_pair(db_session, debit_amount=-10.00, credit_amount=10.004)
    await match_internal_transfers(db_session, adjust_manual_balances=False)
    await db_session.commit()
    assert await _pair_links(db_session) == ("tolC", "tolD")


async def test_subcent_drift_across_a_half_cent_is_two_amounts(db_session: AsyncSession) -> None:
    """Off the grid on either side of a half cent (10.006 vs 10.004, €0.002 apart): the twins are
    10.01 and 10.00, two amounts, and the legs do not pair (#1849). The float paired them through
    the adjacent cent bucket."""
    await _seed_leg_pair(db_session, debit_amount=-10.006, credit_amount=10.004)
    await match_internal_transfers(db_session, adjust_manual_balances=False)
    await db_session.commit()
    assert await _pair_links(db_session) == (None, None)


async def test_full_cent_apart_does_not_pair(db_session: AsyncSession) -> None:
    """The owner's condition: €10.00 vs €10.01 (a full cent, > MONEY_EPSILON) must NOT pair,
    even though 10.01 lands in an adjacent rounding bucket that the lookup now scans. Neither
    leg gets a pair link back to the other."""
    assert MONEY_EPSILON < 0.01
    await _seed_leg_pair(db_session, debit_amount=-10.00, credit_amount=10.01)
    await match_internal_transfers(db_session, adjust_manual_balances=False)
    await db_session.commit()
    assert await _pair_links(db_session) == (None, None)


async def test_a_credit_whose_twin_is_a_cent_below_does_not_pair(db_session: AsyncSession) -> None:
    """10.008 is 10.01 and 10.004 is 10.00 (#1849): a cent apart as stored, no pair. The float
    paired them through the cent bucket below (round(10.004, 2) against round(10.008, 2))."""
    await _seed_leg_pair(db_session, -10.008, 10.004)
    await match_internal_transfers(db_session, adjust_manual_balances=False)
    assert await _pair_links(db_session) == (None, None)


async def test_two_amounts_off_the_grid_with_one_twin_pair(db_session: AsyncSession) -> None:
    """10.006 and 10.009 are both 10.01 as stored: the same twin, a pair, whatever the fraction."""
    await _seed_leg_pair(db_session, -10.006, 10.009)
    await match_internal_transfers(db_session, adjust_manual_balances=False)
    debit_match, credit_match = await _pair_links(db_session)
    assert debit_match == "tolC" and credit_match == "tolD"


async def test_a_credit_whose_twin_is_a_cent_above_does_not_pair(db_session: AsyncSession) -> None:
    """Mirror case: 10.002 is 10.00 and 10.006 is 10.01 (#1849), a cent apart as stored. The float
    paired them through the cent bucket above."""
    await _seed_leg_pair(db_session, -10.002, 10.006)
    await match_internal_transfers(db_session, adjust_manual_balances=False)
    assert await _pair_links(db_session) == (None, None)
