"""The day a hand-kept balance is true for, and what the transfer pass may do with it (#626).

Restating a balance is how a hand-kept account is kept. Before `balance_as_of` the transfer pass
anchored on `created_at`, which does not move when the number does, so a transfer booked between
the two was subtracted from a figure that already contained it — once, silently, on the one
figure the reader is the authority on.

Every test here books the transfer through the same one-sided path production uses and asserts
the exact resulting balance, never a negation. The arithmetic is the point: a wrong anchor does
not raise, it answers.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from app.models.transaction import Transaction
from app.services.sync_service import _upsert_accounts
from app.services.transfer_matcher import match_internal_transfers

pytestmark = pytest.mark.asyncio

IBAN_CHK = "NL00ANCHORCHK00000001"
IBAN_SAV = "NL00ANCHORSAV00000002"

# Comfortably before anything these tests book. Naive UTC, like every timestamp column in the app.
_MADE = datetime(2026, 5, 1, 12, 0)


def _bank(db: AsyncSession) -> Account:
    """The synced current account the transfers leave from."""
    acct = Account(
        id="chk_sync", iban=IBAN_CHK, name="Betaalrekening", balance=4000.0, currency="EUR",
        is_active=True, is_manual=False, is_own_account=True, created_at=_MADE,
    )
    db.add(acct)
    return acct


def _hand_kept(db: AsyncSession, *, balance: float, as_of: date | None) -> Account:
    """A hand-kept savings account whose anchor is STATED rather than inherited from the clock."""
    acct = Account(
        id="sav_hand", iban=IBAN_SAV, name="Spaarrekening", balance=balance, currency="EUR",
        is_active=True, is_manual=True, is_own_account=True, manual_account_kind="savings",
        balance_source="user", balance_as_of=as_of, created_at=_MADE,
    )
    db.add(acct)
    return acct


def _transfer(db: AsyncSession, tid: str, booked: date, amount: float = -500.0) -> None:
    """A leg leaving the synced account towards the hand-kept one, not yet flagged."""
    db.add(
        Transaction(
            id=tid, account_id="chk_sync", booking_date=booked, value_date=booked,
            amount=amount, currency="EUR", counterparty_name="Spaarrekening",
            counterparty_iban=IBAN_SAV, is_internal_transfer=False, is_manual_override=False,
        )
    )


async def test_a_restated_balance_does_not_swallow_the_transfer_it_already_contains(
    db_session: AsyncSession,
) -> None:
    """THE BUG. Balance stated day 10, transfer booked day 15, balance restated day 20.

    The reader read 5.500 off the bank statement, so the 500 is already inside it. The transfer is
    still unflagged, and the next sync reaches it. Before this column the pass subtracted the 500
    a second time and the account read 6.000.
    """
    _bank(db_session)
    _hand_kept(db_session, balance=5500.0, as_of=date(2026, 6, 20))
    _transfer(db_session, "eb_mid", date(2026, 6, 15))
    await db_session.flush()

    await match_internal_transfers(db_session)
    await db_session.flush()

    savings = await db_session.get(Account, "sav_hand")
    assert savings is not None
    assert savings.balance == pytest.approx(5500.0), "the restatement already contained it"


async def test_a_transfer_booked_after_the_restatement_still_moves_the_balance(
    db_session: AsyncSession,
) -> None:
    """The other half, so the fix cannot be a blanket refusal.

    A transfer booked AFTER the balance was stated is money the reader has not seen yet, and it
    must still land. Without this the repair would read as correct while doing nothing at all.
    """
    _bank(db_session)
    _hand_kept(db_session, balance=5500.0, as_of=date(2026, 6, 20))
    _transfer(db_session, "eb_late", date(2026, 6, 22))
    await db_session.flush()

    await match_internal_transfers(db_session)
    await db_session.flush()

    savings = await db_session.get(Account, "sav_hand")
    assert savings is not None
    assert savings.balance == pytest.approx(6000.0), "booked after the statement, so it lands"


async def test_the_boundary_day_itself_counts(db_session: AsyncSession) -> None:
    """`>=`, not `>`: a transfer booked on the stated day is on the near side of the bound.

    Pinned because flipping the comparison is invisible in any test whose dates sit a week apart.
    """
    _bank(db_session)
    _hand_kept(db_session, balance=5500.0, as_of=date(2026, 6, 20))
    _transfer(db_session, "eb_same", date(2026, 6, 20))
    await db_session.flush()

    await match_internal_transfers(db_session)
    await db_session.flush()

    savings = await db_session.get(Account, "sav_hand")
    assert savings is not None
    assert savings.balance == pytest.approx(6000.0)


async def test_an_account_that_predates_the_column_behaves_exactly_as_before(
    db_session: AsyncSession,
) -> None:
    """NULL falls back to `created_at`, so an upgrade changes nothing for an existing install.

    Two transfers, one on each side of the creation day, and only the later one counts — the
    behaviour `test_transfer_matcher_oneside` has pinned since #441.
    """
    _bank(db_session)
    _hand_kept(db_session, balance=1000.0, as_of=None)
    _transfer(db_session, "eb_before", _MADE.date() - timedelta(days=30))
    _transfer(db_session, "eb_after", _MADE.date() + timedelta(days=30))
    await db_session.flush()

    await match_internal_transfers(db_session)
    await db_session.flush()

    savings = await db_session.get(Account, "sav_hand")
    assert savings is not None
    assert savings.balance == pytest.approx(1500.0), "only the leg booked after it existed"


async def test_the_pass_does_not_stamp_its_own_anchor(db_session: AsyncSession) -> None:
    """Two transfers on one day both land.

    If the pass stamped `balance_as_of` when it moved the balance, the first leg would push the
    bound to today and the second — booked the same day, reached moments later in the same loop —
    would be refused. The anchor records what a PERSON or a PROVIDER stated; the pass states
    nothing.
    """
    _bank(db_session)
    _hand_kept(db_session, balance=5500.0, as_of=date(2026, 6, 20))
    _transfer(db_session, "eb_one", date(2026, 6, 22))
    _transfer(db_session, "eb_two", date(2026, 6, 22))
    await db_session.flush()

    await match_internal_transfers(db_session)
    await db_session.flush()

    savings = await db_session.get(Account, "sav_hand")
    assert savings is not None
    assert savings.balance == pytest.approx(6500.0), "both legs, and the anchor did not move"
    assert savings.balance_as_of == date(2026, 6, 20), "the pass states nothing"


async def test_confirming_an_unchanged_balance_re_anchors(
    db_session: AsyncSession, client: AsyncClient
) -> None:
    """The case that ruled out anchoring on the audit log.

    `PATCH /accounts/{id}` writes an `AccountBalanceAdjustment` only when the number CHANGES, so a
    reader who checks the bank app and types the same figure back leaves no row behind. That is
    the commonest thing a reader does with a hand-kept account, and it is a statement about today
    just as much as a correction is.
    """
    _bank(db_session)
    _hand_kept(db_session, balance=5500.0, as_of=date(2026, 6, 20))
    await db_session.commit()

    resp = await client.patch("/api/v1/accounts/sav_hand", json={"balance": 5500.0})
    assert resp.status_code == 200, resp.text

    db_session.expire_all()
    savings = await db_session.get(Account, "sav_hand")
    assert savings is not None
    assert savings.balance == pytest.approx(5500.0), "the number did not move"
    assert savings.balance_as_of == today_local(), "and the anchor did"


async def test_restating_a_balance_through_the_api_moves_the_anchor(
    db_session: AsyncSession, client: AsyncClient
) -> None:
    """The ordinary restatement, end to end, through the endpoint the screen calls."""
    _bank(db_session)
    _hand_kept(db_session, balance=5000.0, as_of=date(2026, 6, 10))
    await db_session.commit()

    resp = await client.patch("/api/v1/accounts/sav_hand", json={"balance": 5500.0})
    assert resp.status_code == 200, resp.text

    db_session.expire_all()
    savings = await db_session.get(Account, "sav_hand")
    assert savings is not None
    assert savings.balance_as_of == today_local()


async def test_the_force_recreate_door_moves_the_anchor_too(
    db_session: AsyncSession, client: AsyncClient
) -> None:
    """The second entrance: `POST /accounts?force=true` restates a balance and writes no audit row.

    It is reachable from the statement-import dialog, so it is not a theoretical door. Whether it
    should be able to zero a deactivated account at all is a separate question; that it must move
    the anchor when it restates the balance is this one.
    """
    _hand_kept(db_session, balance=5000.0, as_of=date(2026, 6, 10))
    await db_session.commit()

    resp = await client.post(
        "/api/v1/accounts?force=true",
        json={
            "iban": IBAN_SAV, "name": "Spaarrekening", "balance": 7000.0,
            "account_kind": "savings", "is_own_account": True, "currency": "EUR",
        },
    )
    assert resp.status_code == 200, resp.text

    db_session.expire_all()
    savings = await db_session.get(Account, "sav_hand")
    assert savings is not None
    assert savings.balance == pytest.approx(7000.0)
    assert savings.balance_as_of == today_local()


async def test_a_newly_created_manual_account_is_anchored_on_the_day_it_was_stated(
    db_session: AsyncSession, client: AsyncClient
) -> None:
    """Creation states a balance, so it stamps — the column is never NULL on a new row."""
    resp = await client.post(
        "/api/v1/accounts",
        json={
            "iban": IBAN_SAV, "name": "Spaarrekening", "balance": 5000.0,
            "account_kind": "savings", "is_own_account": True, "currency": "EUR",
        },
    )
    assert resp.status_code in (200, 201), resp.text

    account_id = resp.json()["id"]
    db_session.expire_all()
    savings = await db_session.get(Account, account_id)
    assert savings is not None
    assert savings.balance_as_of == today_local()


async def test_a_sync_that_states_a_balance_sets_the_day_it_is_true_for(
    db_session: AsyncSession,
) -> None:
    """THE SECOND CLAIM, and it repairs something that was already broken.

    `_find_canonical_by_iban` does not filter on `is_manual`, and nothing in the app ever sets
    that flag to False, so a hand-kept account whose IBAN the bank later reports is overwritten
    with the provider's figure and STAYS in the matcher's manual set. The provider states the
    balance in full, as of now — and the pass was still folding an older transfer into it on top.

    Stamping the anchor at every sync write is what stops that. This test drives the real upsert
    with a provider payload, then runs the real pass.
    """
    _bank(db_session)
    _hand_kept(db_session, balance=5000.0, as_of=None)
    # Booked BEFORE the bank states the balance today: the "older transfer" of the docstring. It
    # used to be a literal 15 June 2026, which sits on or after today's anchor on every day up to
    # and including that one — the pass then folded it in and the balance read 6 000 (#770).
    _transfer(db_session, "eb_old", today_local() - timedelta(days=30))
    await db_session.flush()

    await _upsert_accounts(
        db_session,
        [{
            "uid": "eb_provider_1",
            "identification": {"iban": IBAN_SAV},
            "name": "Spaarrekening",
            "currency": "EUR",
            "balance": 5500.0,
        }],
    )
    await db_session.flush()

    savings = await db_session.get(Account, "sav_hand")
    assert savings is not None
    assert savings.balance == pytest.approx(5500.0), "the bank stated it"
    assert savings.balance_source == "provider"
    assert savings.is_manual is True, "the row stays in the matcher's manual set — that is the point"
    assert savings.balance_as_of == today_local(), "and the day it is true for is today"

    await match_internal_transfers(db_session)
    await db_session.flush()

    db_session.expire(savings)
    savings = await db_session.get(Account, "sav_hand")
    assert savings is not None
    assert savings.balance == pytest.approx(5500.0), (
        "the provider's figure already contained the earlier transfer; the pass must not add it again"
    )


# ── The reader states the day, not just the number (#634) ─────────────────────────────────────
# Her ruling: always a date field, defaulting to today. The case that motivates it is a statement
# dated the twentieth that reaches you on the twenty-third — the figure is true for the twentieth,
# and a transfer booked on the twenty-first belongs OUTSIDE it rather than inside.


@pytest.mark.asyncio
async def test_a_balance_stated_for_an_earlier_day_leaves_the_days_after_it_to_count(
    db_session: AsyncSession, client: AsyncClient
) -> None:
    """THE ACCEPTANCE for the date field, through the endpoint the form calls.

    The statement is dated the 20th and typed on the 23rd. A transfer booked the 21st was NOT on
    that statement, so it must still move the balance — which is exactly what stamping today would
    have destroyed, silently, in the direction of losing money rather than double-counting it.
    """
    _bank(db_session)
    _hand_kept(db_session, balance=5000.0, as_of=date(2026, 6, 1))
    _transfer(db_session, "eb_21st", date(2026, 6, 21))
    await db_session.commit()

    response = await client.patch(
        "/api/v1/accounts/sav_hand",
        json={"balance": 5500.0, "balance_as_of": "2026-06-20"},
    )
    assert response.status_code == 200, response.text

    db_session.expire_all()
    savings = await db_session.get(Account, "sav_hand")
    assert savings is not None
    assert savings.balance_as_of == date(2026, 6, 20), "the day the reader stated, not today"

    await match_internal_transfers(db_session)
    await db_session.flush()

    db_session.expire_all()
    savings = await db_session.get(Account, "sav_hand")
    assert savings is not None
    assert savings.balance == pytest.approx(6000.0), "the 21st was not on the 20th's statement"


@pytest.mark.asyncio
async def test_omitting_the_day_still_records_today(
    db_session: AsyncSession, client: AsyncClient
) -> None:
    """The default has to survive the field being added, or every existing caller changes meaning."""
    _hand_kept(db_session, balance=5000.0, as_of=date(2026, 6, 1))
    await db_session.commit()

    response = await client.patch("/api/v1/accounts/sav_hand", json={"balance": 5500.0})
    assert response.status_code == 200, response.text

    db_session.expire_all()
    savings = await db_session.get(Account, "sav_hand")
    assert savings is not None
    assert savings.balance_as_of == today_local()


@pytest.mark.asyncio
async def test_a_stated_day_on_creation_is_kept(db_session: AsyncSession, client: AsyncClient) -> None:
    """The form fills today in, but it posts the field — so creation must honour what it is sent."""
    response = await client.post(
        "/api/v1/accounts",
        json={
            "iban": IBAN_SAV, "name": "Spaarrekening", "balance": 5000.0,
            "account_kind": "savings", "is_own_account": True, "currency": "EUR",
            "balance_as_of": "2026-06-20",
        },
    )
    assert response.status_code in (200, 201), response.text

    db_session.expire_all()
    savings = await db_session.get(Account, response.json()["id"])
    assert savings is not None
    assert savings.balance_as_of == date(2026, 6, 20)


@pytest.mark.asyncio
async def test_the_day_is_only_read_beside_a_balance(
    db_session: AsyncSession, client: AsyncClient
) -> None:
    """A rename must not silently re-anchor. The field lives on the balance branch, deliberately."""
    _hand_kept(db_session, balance=5000.0, as_of=date(2026, 6, 1))
    await db_session.commit()

    response = await client.patch(
        "/api/v1/accounts/sav_hand", json={"name": "Spaarpot", "balance_as_of": "2026-06-20"}
    )
    assert response.status_code == 200, response.text

    db_session.expire_all()
    savings = await db_session.get(Account, "sav_hand")
    assert savings is not None
    assert savings.name == "Spaarpot"
    assert savings.balance_as_of == date(2026, 6, 1), "no balance stated, so nothing re-anchored"
