"""Behavioural coverage for internal-transfer matcher paths that mutation testing found
under-asserted: the reverse-cross-reference fallback branch, the candidate-IBAN guard in the
primary pairing path, and the inclusive booking-date window boundary.

Every test asserts the *correct* linking outcome (pair / no-pair) for a realistic scenario — it
encodes what a bank transfer should do, not the current implementation's internals. As in
``test_transfer_matcher_tolerance``, the two-way pair is asserted via ``matched_transfer_id``
(one-sided internal classification is a separate, amount-independent path).
"""
from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.services.transfer_matcher import match_internal_transfers

pytestmark = pytest.mark.asyncio

IBAN_A = "NL00GAPA000000000001"
IBAN_B = "NL00GAPB000000000002"
IBAN_C = "NL00GAPC000000000003"
IBAN_EXTERNAL = "NL99EXTERNAL0000000099"  # not an own account
_WINDOW = 2  # passed explicitly so the window is deterministic, not settings-dependent


async def _seed_accounts(db: AsyncSession, *specs: tuple[str, str, str]) -> None:
    """specs: (account_id, iban, name). All are active, own, non-manual EUR accounts."""
    db.add_all([
        Account(id=aid, iban=iban, name=name, balance=0.0, currency="EUR",
                is_active=True, is_manual=False, is_own_account=True)
        for aid, iban, name in specs
    ])
    await db.flush()


def _txn(
    db: AsyncSession,
    tid: str,
    account_id: str,
    amount: float,
    booking: date,
    *,
    counterparty_iban: str | None = None,
    counterparty_name: str | None = None,
    description: str | None = None,
) -> None:
    db.add(Transaction(
        id=tid, account_id=account_id, booking_date=booking, value_date=booking,
        amount=amount, currency="EUR", counterparty_iban=counterparty_iban,
        counterparty_name=counterparty_name, description=description,
        is_internal_transfer=False, is_manual_override=False,
    ))


async def _run(db: AsyncSession) -> None:
    await match_internal_transfers(db, timeframe_days=_WINDOW, adjust_manual_balances=False)
    await db.commit()


async def _link(db: AsyncSession, tid: str) -> str | None:
    txn = await db.get(Transaction, tid)
    assert txn is not None
    return txn.matched_transfer_id


# ── Reverse-cross-reference fallback branch ───────────────────────────────────
# Fired when the debit's own counterparty does not resolve to an own account, but a credit on
# another own account names the debit's account by IBAN. That IS a real internal transfer and
# must be linked — subject to the same amount, window and IBAN constraints as the primary path.

async def test_reverse_cross_reference_fallback_pairs(db_session: AsyncSession) -> None:
    """A debit whose counterparty is external, plus a credit on another own account whose
    counterparty_iban is the debit's account, is a genuine transfer and must pair."""
    await _seed_accounts(db_session, ("accA", IBAN_A, "Alpha"), ("accB", IBAN_B, "Beta"))
    d = date(2026, 5, 10)
    _txn(db_session, "d1", "accA", -321.00, d,
         counterparty_iban=IBAN_EXTERNAL, counterparty_name="External Shop")
    _txn(db_session, "c1", "accB", 321.00, d, counterparty_iban=IBAN_A, counterparty_name="Alpha")
    await db_session.commit()
    await _run(db_session)
    assert await _link(db_session, "d1") == "c1"
    assert await _link(db_session, "c1") == "d1"


async def test_reverse_cross_reference_fallback_respects_window(db_session: AsyncSession) -> None:
    """A reverse-cross-reference credit booked well outside the window is NOT the counterpart
    of the debit and must not pair."""
    await _seed_accounts(db_session, ("accA", IBAN_A, "Alpha"), ("accB", IBAN_B, "Beta"))
    d = date(2026, 5, 10)
    _txn(db_session, "d1", "accA", -321.00, d,
         counterparty_iban=IBAN_EXTERNAL, counterparty_name="External Shop")
    _txn(db_session, "c1", "accB", 321.00, d + timedelta(days=_WINDOW + 3),
         counterparty_iban=IBAN_A, counterparty_name="Alpha")
    await db_session.commit()
    await _run(db_session)
    assert await _link(db_session, "d1") is None


async def test_reverse_cross_reference_requires_matching_back_iban(
    db_session: AsyncSession,
) -> None:
    """In the fallback, a same-amount credit on another own account whose counterparty_iban is
    NOT the debit's account is unrelated and must not pair."""
    await _seed_accounts(
        db_session, ("accA", IBAN_A, "Alpha"), ("accB", IBAN_B, "Beta"), ("accC", IBAN_C, "Gamma")
    )
    d = date(2026, 5, 10)
    _txn(db_session, "d1", "accA", -321.00, d,
         counterparty_iban=IBAN_EXTERNAL, counterparty_name="External Shop")
    # Credit references C, not A -> not the debit's counterpart.
    _txn(db_session, "c1", "accB", 321.00, d, counterparty_iban=IBAN_C, counterparty_name="Gamma")
    await db_session.commit()
    await _run(db_session)
    assert await _link(db_session, "d1") is None


async def test_reverse_cross_reference_ignores_wrong_amount_back_reference(
    db_session: AsyncSession,
) -> None:
    """In the fallback, a credit that DOES cross-reference the debit's account by IBAN but whose
    amount is a full cent off (beyond MONEY_EPSILON) is not the counterpart and must not pair — a
    back-reference does not override the amount match. (Guards the fallback amount filter: a crafted
    counterparty that echoes the debit's IBAN cannot force a link at the wrong amount.)"""
    await _seed_accounts(db_session, ("accA", IBAN_A, "Alpha"), ("accB", IBAN_B, "Beta"))
    d = date(2026, 5, 10)
    _txn(db_session, "d1", "accA", -321.00, d,
         counterparty_iban=IBAN_EXTERNAL, counterparty_name="External Shop")
    # Back-references A, but +321.01 is a full cent above 321.00 (> MONEY_EPSILON).
    _txn(db_session, "c1", "accB", 321.01, d, counterparty_iban=IBAN_A, counterparty_name="Alpha")
    await db_session.commit()
    await _run(db_session)
    assert await _link(db_session, "d1") is None
    assert await _link(db_session, "c1") is None


async def test_reverse_cross_reference_requires_a_back_reference_not_just_amount(
    db_session: AsyncSession,
) -> None:
    """In the fallback, a same-amount, in-window credit on another own account that does NOT
    cross-reference the debit's account (no back-reference IBAN, non-resolving name) is not the
    counterpart and must not pair — a matching amount alone is never enough. (Guards against a real
    external payment being hidden as an internal transfer purely on an amount coincidence.)"""
    await _seed_accounts(db_session, ("accA", IBAN_A, "Alpha"), ("accB", IBAN_B, "Beta"))
    d = date(2026, 5, 10)
    _txn(db_session, "d1", "accA", -321.00, d,
         counterparty_iban=IBAN_EXTERNAL, counterparty_name="External Shop")
    # Same amount + window, on another own account, but no back-reference IBAN and a non-own name.
    _txn(db_session, "c1", "accB", 321.00, d, counterparty_iban=None, counterparty_name="Payroll")
    await db_session.commit()
    await _run(db_session)
    assert await _link(db_session, "d1") is None
    assert await _link(db_session, "c1") is None


# ── Primary-path candidate IBAN guard ─────────────────────────────────────────

async def test_candidate_with_conflicting_counterparty_iban_is_rejected(
    db_session: AsyncSession,
) -> None:
    """On the resolved counterparty account, a credit whose provider-supplied counterparty_iban
    points to a DIFFERENT account is not this debit's counterpart and must not be paired to it."""
    await _seed_accounts(
        db_session, ("accA", IBAN_A, "Alpha"), ("accB", IBAN_B, "Beta"), ("accC", IBAN_C, "Gamma")
    )
    d = date(2026, 5, 10)
    # Debit on A resolves its counterparty to B (primary path).
    _txn(db_session, "d1", "accA", -100.00, d, counterparty_iban=IBAN_B, counterparty_name="Beta")
    # Credit on B, same amount/window, but its explicit counterparty_iban is C (not A).
    _txn(db_session, "c1", "accB", 100.00, d, counterparty_iban=IBAN_C, counterparty_name="Gamma")
    await db_session.commit()
    await _run(db_session)
    assert await _link(db_session, "d1") is None


async def test_candidate_matching_back_iban_pairs(db_session: AsyncSession) -> None:
    """Control for the guard above: when the credit's counterparty_iban is the debit's account,
    the pair links (the guard must not reject a correct counterpart)."""
    await _seed_accounts(db_session, ("accA", IBAN_A, "Alpha"), ("accB", IBAN_B, "Beta"))
    d = date(2026, 5, 10)
    _txn(db_session, "d1", "accA", -100.00, d, counterparty_iban=IBAN_B, counterparty_name="Beta")
    _txn(db_session, "c1", "accB", 100.00, d, counterparty_iban=IBAN_A, counterparty_name="Alpha")
    await db_session.commit()
    await _run(db_session)
    assert await _link(db_session, "d1") == "c1"
    assert await _link(db_session, "c1") == "d1"


# ── Inclusive booking-date window boundary ────────────────────────────────────

async def test_credit_exactly_window_days_earlier_pairs(db_session: AsyncSession) -> None:
    """A credit booked exactly ``window`` days BEFORE the debit sits on the inclusive earliest
    edge of the window and must still pair (reverse-ordered legs are common)."""
    await _seed_accounts(db_session, ("accA", IBAN_A, "Alpha"), ("accB", IBAN_B, "Beta"))
    d = date(2026, 5, 12)
    _txn(db_session, "d1", "accA", -500.00, d, counterparty_iban=IBAN_B, counterparty_name="Beta")
    _txn(db_session, "c1", "accB", 500.00, d - timedelta(days=_WINDOW),
         counterparty_iban=IBAN_A, counterparty_name="Alpha")
    await db_session.commit()
    await _run(db_session)
    assert await _link(db_session, "d1") == "c1"


async def test_credit_exactly_window_days_later_pairs(db_session: AsyncSession) -> None:
    """A credit booked exactly ``window`` days AFTER the debit sits on the inclusive latest edge
    and must still pair."""
    await _seed_accounts(db_session, ("accA", IBAN_A, "Alpha"), ("accB", IBAN_B, "Beta"))
    d = date(2026, 5, 12)
    _txn(db_session, "d1", "accA", -500.00, d, counterparty_iban=IBAN_B, counterparty_name="Beta")
    _txn(db_session, "c1", "accB", 500.00, d + timedelta(days=_WINDOW),
         counterparty_iban=IBAN_A, counterparty_name="Alpha")
    await db_session.commit()
    await _run(db_session)
    assert await _link(db_session, "d1") == "c1"


async def test_credit_just_outside_window_does_not_pair(db_session: AsyncSession) -> None:
    """One day beyond the window is out of scope and must not pair (pins the boundary from the
    outside so the window can't silently widen)."""
    await _seed_accounts(db_session, ("accA", IBAN_A, "Alpha"), ("accB", IBAN_B, "Beta"))
    d = date(2026, 5, 12)
    _txn(db_session, "d1", "accA", -500.00, d, counterparty_iban=IBAN_B, counterparty_name="Beta")
    _txn(db_session, "c1", "accB", 500.00, d + timedelta(days=_WINDOW + 1),
         counterparty_iban=IBAN_A, counterparty_name="Alpha")
    await db_session.commit()
    await _run(db_session)
    assert await _link(db_session, "d1") is None


async def test_reverse_cross_reference_fallback_pairs_at_earliest_window_edge(
    db_session: AsyncSession,
) -> None:
    """The fallback window is inclusive: a reverse-cross-reference credit booked exactly
    ``window`` days BEFORE the debit still pairs."""
    await _seed_accounts(db_session, ("accA", IBAN_A, "Alpha"), ("accB", IBAN_B, "Beta"))
    d = date(2026, 5, 12)
    _txn(db_session, "d1", "accA", -321.00, d,
         counterparty_iban=IBAN_EXTERNAL, counterparty_name="External Shop")
    _txn(db_session, "c1", "accB", 321.00, d - timedelta(days=_WINDOW),
         counterparty_iban=IBAN_A, counterparty_name="Alpha")
    await db_session.commit()
    await _run(db_session)
    assert await _link(db_session, "d1") == "c1"


async def test_reverse_cross_reference_fallback_pairs_at_latest_window_edge(
    db_session: AsyncSession,
) -> None:
    """The fallback window is inclusive: a reverse-cross-reference credit booked exactly
    ``window`` days AFTER the debit still pairs."""
    await _seed_accounts(db_session, ("accA", IBAN_A, "Alpha"), ("accB", IBAN_B, "Beta"))
    d = date(2026, 5, 12)
    _txn(db_session, "d1", "accA", -321.00, d,
         counterparty_iban=IBAN_EXTERNAL, counterparty_name="External Shop")
    _txn(db_session, "c1", "accB", 321.00, d + timedelta(days=_WINDOW),
         counterparty_iban=IBAN_A, counterparty_name="Alpha")
    await db_session.commit()
    await _run(db_session)
    assert await _link(db_session, "d1") == "c1"


# ── Name-based target resolution (no counterparty IBAN) ───────────────────────

async def test_debit_resolves_counterparty_by_name_when_no_iban(
    db_session: AsyncSession,
) -> None:
    """When the debit has no counterparty IBAN but a counterparty NAME that uniquely matches one
    own account, that account is resolved as the target and the pair links. (The credit here
    carries no back-reference IBAN, so only the name path can resolve it — isolating that path.)"""
    await _seed_accounts(db_session, ("accA", IBAN_A, "Alpha"), ("accB", IBAN_B, "Beta"))
    d = date(2026, 5, 10)
    _txn(db_session, "d1", "accA", -250.00, d, counterparty_iban=None, counterparty_name="Beta")
    _txn(db_session, "c1", "accB", 250.00, d, counterparty_iban=None, counterparty_name="Alpha")
    await db_session.commit()
    await _run(db_session)
    assert await _link(db_session, "d1") == "c1"
    assert await _link(db_session, "c1") == "d1"


async def test_ambiguous_counterparty_name_does_not_resolve(db_session: AsyncSession) -> None:
    """A counterparty name matching MORE THAN ONE own account is ambiguous and must not resolve
    a target (only a unique name match is trusted)."""
    await _seed_accounts(
        db_session,
        ("accA", IBAN_A, "Alpha"),
        ("accB", IBAN_B, "Shared Name"),
        ("accC", IBAN_C, "Shared Name"),
    )
    d = date(2026, 5, 10)
    _txn(db_session, "d1", "accA", -250.00, d,
         counterparty_iban=None, counterparty_name="Shared Name")
    _txn(db_session, "c1", "accB", 250.00, d, counterparty_iban=None, counterparty_name="Alpha")
    await db_session.commit()
    await _run(db_session)
    assert await _link(db_session, "d1") is None


# ── Debits are matched independently ──────────────────────────────────────────

async def test_unmatchable_debit_does_not_block_other_pairs(db_session: AsyncSession) -> None:
    """Each debit is matched on its own merits: an earlier debit that finds no counterpart must
    not stop a later, genuinely-matchable pair from linking."""
    await _seed_accounts(db_session, ("accA", IBAN_A, "Alpha"), ("accB", IBAN_B, "Beta"))
    d = date(2026, 5, 10)
    # Unmatchable debit (external counterparty, unique amount -> no credit) — inserted first.
    _txn(db_session, "d_bad", "accA", -777.00, d,
         counterparty_iban=IBAN_EXTERNAL, counterparty_name="External Shop")
    # A genuinely-matchable A -> B pair.
    _txn(db_session, "d_ok", "accA", -100.00, d, counterparty_iban=IBAN_B, counterparty_name="Beta")
    _txn(db_session, "c_ok", "accB", 100.00, d, counterparty_iban=IBAN_A, counterparty_name="Alpha")
    await db_session.commit()
    await _run(db_session)
    assert await _link(db_session, "d_ok") == "c_ok"
    assert await _link(db_session, "c_ok") == "d_ok"


# ── Only active own accounts participate ──────────────────────────────────────

async def test_inactive_own_account_is_not_matched(db_session: AsyncSession) -> None:
    """Transactions on an INACTIVE own account are excluded from matching entirely."""
    db_session.add_all([
        Account(id="accA", iban=IBAN_A, name="Alpha", balance=0.0, currency="EUR",
                is_active=True, is_manual=False, is_own_account=True),
        Account(id="accB", iban=IBAN_B, name="Beta", balance=0.0, currency="EUR",
                is_active=False, is_manual=False, is_own_account=True),  # inactive
    ])
    await db_session.flush()
    d = date(2026, 5, 10)
    _txn(db_session, "d1", "accA", -100.00, d, counterparty_iban=IBAN_B, counterparty_name="Beta")
    _txn(db_session, "c1", "accB", 100.00, d, counterparty_iban=IBAN_A, counterparty_name="Alpha")
    await db_session.commit()
    await _run(db_session)
    assert await _link(db_session, "d1") is None


# ── Each debit is matched independently (non-own / IBAN-less legs don't halt the scan) ──

async def test_debit_on_non_own_account_does_not_halt_pairing(db_session: AsyncSession) -> None:
    """A debit on a non-own account (no resolvable own IBAN) is skipped, not a full stop: a later
    genuine A->B pair still links."""
    await _seed_accounts(db_session, ("accA", IBAN_A, "Alpha"), ("accB", IBAN_B, "Beta"))
    db_session.add(Account(
        id="ext", iban=IBAN_EXTERNAL, name="Foreign", balance=0.0, currency="EUR",
        is_active=True, is_manual=False, is_own_account=False,
    ))
    await db_session.flush()
    d = date(2026, 5, 10)
    _txn(db_session, "d_foreign", "ext", -100.0, d, counterparty_iban=IBAN_A, counterparty_name="Alpha")
    _txn(db_session, "d1", "accA", -50.0, d, counterparty_iban=IBAN_B, counterparty_name="Beta")
    _txn(db_session, "c1", "accB", 50.0, d, counterparty_iban=IBAN_A, counterparty_name="Alpha")
    await db_session.commit()
    await _run(db_session)
    assert await _link(db_session, "d1") == "c1"


# ── Candidate ranking: the strongest match wins ───────────────────────────────

async def test_pairing_prefers_the_strongest_candidate(db_session: AsyncSession) -> None:
    """When several same-amount credits sit on the resolved counterparty account, the debit links
    to the strongest match — the credit whose counterparty IBAN cross-references the debit's
    account — not a weaker (name-only or bare) candidate."""
    await _seed_accounts(db_session, ("accA", IBAN_A, "Alpha"), ("accB", IBAN_B, "Beta"))
    d = date(2026, 5, 10)
    _txn(db_session, "d1", "accA", -100.0, d, counterparty_iban=IBAN_B, counterparty_name="Beta")
    _txn(db_session, "c_iban", "accB", 100.0, d, counterparty_iban=IBAN_A, counterparty_name="Alpha")
    _txn(db_session, "c_name", "accB", 100.0, d, counterparty_iban=None, counterparty_name="Alpha")
    _txn(db_session, "c_weak", "accB", 100.0, d, counterparty_iban=None, counterparty_name="Nobody")
    await db_session.commit()
    await _run(db_session)
    assert await _link(db_session, "d1") == "c_iban"


# ── The same amount is the same cent as stored (#1849) ─────────────────────────

async def test_pairing_reads_the_stored_cent_not_the_fraction(db_session: AsyncSession) -> None:
    """Two legs 0.004 apart off the grid pair by their twins, the amounts as stored (#1849):
    100.502 and 100.506 are 100.50 and 100.51, a cent apart, no pair; 100.506 and 100.509 are both
    100.51, a pair. Until #1849 the float scanned the LOWER neighbour cent bucket and paired the
    first two within MONEY_EPSILON."""
    await _seed_accounts(db_session, ("accA", IBAN_A, "Alpha"), ("accB", IBAN_B, "Beta"))
    d = date(2026, 5, 10)
    _txn(db_session, "d1", "accA", -100.506, d, counterparty_iban=IBAN_B, counterparty_name="Beta")
    _txn(db_session, "c1", "accB", 100.502, d, counterparty_iban=IBAN_A, counterparty_name="Alpha")
    later = d + timedelta(days=10)
    _txn(db_session, "d2", "accA", -100.506, later, counterparty_iban=IBAN_B,
         counterparty_name="Beta")
    _txn(db_session, "c2", "accB", 100.509, later, counterparty_iban=IBAN_A,
         counterparty_name="Alpha")
    await db_session.commit()
    await _run(db_session)
    assert await _link(db_session, "d1") is None
    assert await _link(db_session, "d2") == "c2"


# ── Self-transfer guard + reserved-candidate skip ─────────────────────────────

async def test_debit_does_not_self_match_on_its_own_account(db_session: AsyncSession) -> None:
    """A debit whose counterparty resolves to its OWN account must not be linked to a credit on
    that same account — a within-account movement is not a transfer between two accounts."""
    await _seed_accounts(db_session, ("accA", IBAN_A, "Alpha"))
    d = date(2026, 5, 10)
    _txn(db_session, "d1", "accA", -50.0, d, counterparty_iban=IBAN_A, counterparty_name="Alpha")
    _txn(db_session, "c1", "accA", 50.0, d, counterparty_iban=IBAN_A, counterparty_name="Alpha")
    await db_session.commit()
    await _run(db_session)
    assert await _link(db_session, "d1") is None


async def test_reserved_candidate_does_not_prevent_matching_another(
    db_session: AsyncSession,
) -> None:
    """When a debit's first-ranked credit is already reserved by an earlier debit, the matcher
    skips it and links the next valid candidate — it does not abandon the debit. Two same-amount
    A->B transfers must each get their own counterpart."""
    await _seed_accounts(db_session, ("accA", IBAN_A, "Alpha"), ("accB", IBAN_B, "Beta"))
    d = date(2026, 5, 10)
    _txn(db_session, "d1", "accA", -100.0, d, counterparty_iban=IBAN_B, counterparty_name="Beta")
    _txn(db_session, "d2", "accA", -100.0, d, counterparty_iban=IBAN_B, counterparty_name="Beta")
    _txn(db_session, "c1", "accB", 100.0, d, counterparty_iban=IBAN_A, counterparty_name="Alpha")
    _txn(db_session, "c2", "accB", 100.0, d, counterparty_iban=IBAN_A, counterparty_name="Alpha")
    await db_session.commit()
    await _run(db_session)
    links = {await _link(db_session, "d1"), await _link(db_session, "d2")}
    assert links == {"c1", "c2"}
