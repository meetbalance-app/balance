"""Pin the matcher's date window (T2), counterparty resolution (R1/R2) and candidate ranking
(K2) — the owner-confirmed cluster specs from the #170 Step-2 mutation triage.

Intended behaviour (owner-confirmed, 2026-07-24):
- T2: the booking-date window is INCLUSIVE and SYMMETRIC — a credit exactly ``window`` days
  after OR before the debit still matches; one day beyond does not. Default window = 2 days.
- R1: the name fallback fires only when EXACTLY ONE own account carries the counterparty name;
  with two same-named accounts the matcher skips (a silent wrong match is worse than a visible
  missed match).
- R2: resolution precedence is strict — counterparty IBAN → account name → free text.
- K2: among same-rank candidates the CLOSEST booking date wins (absolute distance, so a credit
  1 day after beats one 2 days before); on a full tie the lowest id keeps it deterministic.
"""
from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.account import Account
from app.models.transaction import Transaction
from app.services.transfer_matcher import match_internal_transfers

pytestmark = pytest.mark.asyncio

_A_IBAN = "NL00RRA0000000000001"
_B_IBAN = "NL00RRB0000000000002"
_C_IBAN = "NL00RRC0000000000003"
_D = date(2026, 3, 10)


async def _seed_accounts(db: AsyncSession, *, c_name: str = "Rr C") -> None:
    db.add_all(
        [
            Account(id="rrA", iban=_A_IBAN, name="Rr A", balance=0.0, currency="EUR",
                    is_active=True, is_manual=False, is_own_account=True),
            Account(id="rrB", iban=_B_IBAN, name="Rr B", balance=0.0, currency="EUR",
                    is_active=True, is_manual=False, is_own_account=True),
            Account(id="rrC", iban=_C_IBAN, name=c_name, balance=0.0, currency="EUR",
                    is_active=True, is_manual=False, is_own_account=True),
        ]
    )
    await db.flush()


def _debit(tid: str = "rrD", **kw) -> Transaction:
    base = {"id": tid, "account_id": "rrA", "booking_date": _D, "value_date": _D, "amount": -10.0,
                "currency": "EUR", "counterparty_iban": _B_IBAN, "counterparty_name": "Rr B",
                "is_internal_transfer": False, "is_manual_override": False}
    base.update(kw)
    return Transaction(**base)


def _credit(tid: str, account_id: str = "rrB", offset_days: int = 0, **kw) -> Transaction:
    day = _D + timedelta(days=offset_days)
    base = {"id": tid, "account_id": account_id, "booking_date": day, "value_date": day, "amount": 10.0,
                "currency": "EUR", "counterparty_iban": _A_IBAN, "counterparty_name": "Rr A",
                "is_internal_transfer": False, "is_manual_override": False}
    base.update(kw)
    return Transaction(**base)


async def _matched_to(db: AsyncSession, debit_id: str = "rrD") -> str | None:
    debit = await db.get(Transaction, debit_id)
    assert debit is not None
    return debit.matched_transfer_id


# ── T2: date window is inclusive and symmetric ────────────────────────────────


async def test_window_edge_after_is_inclusive(db_session: AsyncSession) -> None:
    await _seed_accounts(db_session)
    db_session.add_all([_debit(), _credit("rrC2", offset_days=2)])
    await db_session.commit()
    await match_internal_transfers(db_session, timeframe_days=2, adjust_manual_balances=False)
    assert await _matched_to(db_session) == "rrC2"


async def test_window_edge_before_is_inclusive_and_symmetric(db_session: AsyncSession) -> None:
    """A credit BOOKED BEFORE the debit (bank posts the receiving leg first) matches too."""
    await _seed_accounts(db_session)
    db_session.add_all([_debit(), _credit("rrCm2", offset_days=-2)])
    await db_session.commit()
    await match_internal_transfers(db_session, timeframe_days=2, adjust_manual_balances=False)
    assert await _matched_to(db_session) == "rrCm2"


async def test_outside_window_does_not_match(db_session: AsyncSession) -> None:
    await _seed_accounts(db_session)
    db_session.add_all([_debit(), _credit("rrC3", offset_days=3)])
    await db_session.commit()
    await match_internal_transfers(db_session, timeframe_days=2, adjust_manual_balances=False)
    assert await _matched_to(db_session) is None


async def test_default_window_is_two_days(db_session: AsyncSession) -> None:
    """No ``timeframe_days`` argument → the configured default applies, inclusively.

    Pins the default VALUE as well: matching at the edge only proves the argument-less call uses
    *some* window >= the offset, so without this the setting could drift from 2 to 3 with every
    test still green.
    """
    assert get_settings().TRANSFER_MATCH_WINDOW_DAYS == 2
    await _seed_accounts(db_session)
    db_session.add_all([_debit(), _credit("rrCd2", offset_days=2), _credit("rrCd3", offset_days=3)])
    await db_session.commit()
    await match_internal_transfers(db_session, adjust_manual_balances=False)
    # The 2-day leg matches; the 3-day leg is outside the default window entirely.
    assert await _matched_to(db_session) == "rrCd2"


# ── R1: name fallback requires exactly one same-named own account ─────────────


async def test_name_fallback_matches_when_name_is_unique(db_session: AsyncSession) -> None:
    await _seed_accounts(db_session)
    # No counterparty IBAN on the debit; the credit carries no back-reference either, so only
    # the name resolution (unique "Rr B") can produce the target account.
    db_session.add_all(
        [
            _debit(counterparty_iban=None),
            _credit("rrCn", counterparty_iban=None),
        ]
    )
    await db_session.commit()
    await match_internal_transfers(db_session, adjust_manual_balances=False)
    assert await _matched_to(db_session) == "rrCn"


async def test_name_fallback_skips_on_ambiguity(db_session: AsyncSession) -> None:
    """Two own accounts named "Rr B" → the fallback must SKIP (guessing risks linking a real
    outgoing payment to the wrong account and hiding it as internal)."""
    await _seed_accounts(db_session, c_name="Rr B")
    db_session.add_all(
        [
            _debit(counterparty_iban=None),
            _credit("rrCn2", counterparty_iban=None),
        ]
    )
    await db_session.commit()
    await match_internal_transfers(db_session, adjust_manual_balances=False)
    assert await _matched_to(db_session) is None


# ── R2: strict resolution precedence IBAN → name → free text ──────────────────


async def test_counterparty_iban_beats_conflicting_name(db_session: AsyncSession) -> None:
    """Debit says IBAN=B but name="Rr C": the IBAN wins, so the credit on B is linked even
    though an equally good credit sits on C.

    The ids are chosen so the EXPECTED winner sorts LAST: if precedence broke and both credits
    became candidates, the rank/date tie would fall through to the id tie-break and pick the
    C-side credit — so this fails for the right reason rather than passing on alphabetical luck.
    """
    await _seed_accounts(db_session)
    db_session.add_all(
        [
            _debit(counterparty_iban=_B_IBAN, counterparty_name="Rr C"),
            _credit("rrZ_onB", account_id="rrB"),
            _credit("rrA_onC", account_id="rrC"),
        ]
    )
    await db_session.commit()
    await match_internal_transfers(db_session, adjust_manual_balances=False)
    assert await _matched_to(db_session) == "rrZ_onB"


async def test_name_beats_free_text(db_session: AsyncSession) -> None:
    """No IBAN; name resolves uniquely to B while the free text mentions C's IBAN — the name
    step runs first and wins."""
    await _seed_accounts(db_session)
    db_session.add_all(
        [
            _debit(counterparty_iban=None, counterparty_name="Rr B",
                   description=f"overboeking {_C_IBAN}"),
            # Expected winner sorts LAST, so a broken precedence loses on the id tie-break.
            _credit("rrZ_ftB", account_id="rrB", counterparty_iban=None),
            _credit("rrA_ftC", account_id="rrC", counterparty_iban=None),
        ]
    )
    await db_session.commit()
    await match_internal_transfers(db_session, adjust_manual_balances=False)
    assert await _matched_to(db_session) == "rrZ_ftB"


# ── K2: closest booking date wins; id breaks a full tie ───────────────────────


async def test_closest_date_wins_regardless_of_direction(db_session: AsyncSession) -> None:
    """Distance is ABSOLUTE: a credit 1 day AFTER beats a credit 2 days BEFORE. (Without the
    abs(), the before-credit's negative distance would sort first and win wrongly.)"""
    await _seed_accounts(db_session)
    db_session.add_all(
        [
            _debit(),
            _credit("rrFar", offset_days=-2),
            _credit("rrNear", offset_days=1),
        ]
    )
    await db_session.commit()
    await match_internal_transfers(db_session, timeframe_days=2, adjust_manual_balances=False)
    assert await _matched_to(db_session) == "rrNear"


async def test_full_tie_breaks_on_lowest_id(db_session: AsyncSession) -> None:
    """Same rank, same distance → deterministic pick by id (no coin-flip between runs)."""
    await _seed_accounts(db_session)
    db_session.add_all(
        [
            _debit(),
            _credit("rrTieB", offset_days=1),
            _credit("rrTieA", offset_days=1),
        ]
    )
    await db_session.commit()
    await match_internal_transfers(db_session, timeframe_days=2, adjust_manual_balances=False)
    assert await _matched_to(db_session) == "rrTieA"
