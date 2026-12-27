"""A balance nobody stated is an absence, not a zero — issue #412.

THE FABRICATION. When Enable Banking returns no balance for an account, `_upsert_accounts` has to
put SOMETHING in a `nullable=False` column, and it puts `0.0`. From that moment the figure is
indistinguishable from a bank that said "you hold nothing": net worth sums it, the buffer sums it,
the low-balance alert fires on it, and the ninety-day snapshot backfill walks backwards from it and
writes ninety days of history that read exactly like ninety measured ones.

The repair is not a nullable column — that was weighed and declined (`card_balance.py:28-32`), and
`AccountUpdate.balance = None` already means "leave alone". It is a provenance column plus the
withholding path #410 already built: the placeholder stays in the column as a NOT NULL placeholder,
`balance_source` says it was never measured, and `card_balance` refuses it at every fold.

Every test here starts at the WIRE, and the ones that matter assert BEHAVIOUR — a column assertion
alone would pass a fix that records the fact and changes nothing.
"""

from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.account_balance_snapshot import AccountBalanceSnapshot
from app.services import account_balances, buffer, exact_figures, net_worth
from tests.sync_harness import CHECKING, run_sync, wire_balance

pytestmark = pytest.mark.asyncio

_UID = CHECKING["uid"]


async def _account(db: AsyncSession, uid: str = _UID) -> Account:
    return (await db.execute(select(Account).where(Account.id == uid))).scalar_one()


def _page(amount: str) -> list[dict]:
    """One transaction page carrying a running balance, which is how an account whose /balances
    failed is still rescued (`sync_service.py:1321-1334`)."""
    return [
        {
            "entry_reference": "tx-1",
            "booking_date": "2026-08-18",
            "value_date": "2026-08-18",
            "transaction_amount": {"amount": "-10.00", "currency": "EUR"},
            "credit_debit_indicator": "DBIT",
            "balance_after_transaction": {"amount": amount, "currency": "EUR"},
        }
    ]


# ── what the wire said ────────────────────────────────────────────────────────────────────────


async def test_a_balances_payload_with_no_balance_is_recorded_as_absent(
    db_session: AsyncSession,
) -> None:
    """THE TEST THE ISSUE ASKED FOR, and none existed: no test in this repo starts from a payload
    with no balance in it at all. The behaviour assertion is the second half — net worth must
    REFUSE, not answer a number built on the placeholder."""
    await run_sync(db_session, [CHECKING], {})

    account = await _account(db_session)
    assert account.balance_source == "absent"

    total, _trace = await net_worth.compute_net_worth_traced(db_session)
    assert total is None, "a household total containing an unmeasured account is unanswerable"


async def test_a_zero_that_was_actually_measured_is_still_a_number(
    db_session: AsyncSession,
) -> None:
    """The other half, and the one a careless fix breaks: an account the bank says is empty is
    MEASURED. Zero must not come to mean unknown."""
    await run_sync(db_session, [CHECKING], {_UID: wire_balance("0.00")})

    account = await _account(db_session)
    assert account.balance == pytest.approx(0.0)
    assert account.balance_source == "provider"

    total, _trace = await net_worth.compute_net_worth_traced(db_session)
    assert total == pytest.approx(0.0), "a measured zero is an answer"


async def test_a_failed_balance_fetch_does_not_unmeasure_a_balance_we_already_had(
    db_session: AsyncSession,
) -> None:
    """STALE IS NOT ABSENT, and conflating them is the most likely way to ship a regression that
    reads as a feature: one flaky provider response would blank a correct balance. `absent` is
    written on CREATE only; an update with no balance leaves the previous measurement standing."""
    await run_sync(db_session, [CHECKING], {_UID: wire_balance("1234.56")})
    await run_sync(db_session, [CHECKING], {})

    account = await _account(db_session)
    assert account.balance == pytest.approx(1234.56)
    assert account.balance_source == "provider"


async def test_the_running_balance_rescues_the_account_and_makes_it_countable_again(
    db_session: AsyncSession,
) -> None:
    """The fifth balance writer, the one #412's issue body does not name: an account whose
    /balances failed but whose transaction feed carries a position. Without the stamp it holds a
    real figure still flagged absent and is withheld forever.

    This is also the #419 tripwire — that change relocates the block this asserts."""
    await run_sync(db_session, [CHECKING], {}, pages={_UID: [_page("880.25")]})

    account = await _account(db_session)
    assert account.balance == pytest.approx(880.25)
    assert account.balance_source == "transactions"

    total, _trace = await net_worth.compute_net_worth_traced(db_session)
    assert total == pytest.approx(880.25)


# ── what the readers do with it ───────────────────────────────────────────────────────────────


async def test_a_household_total_is_withheld_not_reduced(db_session: AsyncSession) -> None:
    """The distinction a lazy fix gets wrong. Excluding the row from a SUM is arithmetically
    identical to summing zero — the total must become unanswerable, and both halves with it, or the
    parity `savings + non_savings == total` stops meaning anything."""
    await run_sync(db_session, [CHECKING], {})

    balances = await account_balances.account_balances_in_base(
        db_session, *await exact_figures.conversion(db_session)
    )

    assert balances.total is None
    assert balances.non_savings is None, "the absence lands in its own half"


async def test_the_buffer_is_withheld_rather_than_lowered(db_session: AsyncSession) -> None:
    """A fabricated zero LOWERS the buffer, telling the reader they have less room than they do —
    the quietest possible direction for this defect to fail in."""
    await run_sync(db_session, [CHECKING], {})

    amount, _trace = await buffer.compute_buffer_in_base(db_session, *await exact_figures.conversion(db_session))

    assert amount is None


async def test_no_history_is_recorded_for_a_balance_nobody_stated(
    db_session: AsyncSession,
) -> None:
    """"One failed fetch becomes ninety measured-looking days." Neither today's observation nor the
    backwards walk may anchor on a placeholder."""
    await run_sync(db_session, [CHECKING], {})

    rows = (
        await db_session.execute(
            select(AccountBalanceSnapshot).where(AccountBalanceSnapshot.account_id == _UID)
        )
    ).scalars().all()

    assert rows == []


async def test_null_provenance_is_grandfathered(db_session: AsyncSession) -> None:
    """THE UPGRADE-SAFETY TEST. Every row on every install is NULL the moment the migration lands.
    NULL means "written before the column existed", not "unmeasured" — those rows keep counting."""
    db_session.add(
        Account(
            id="legacy", iban="NL01LEGACY000001", name="Oud", balance=500.0, currency="EUR",
            is_active=True, is_manual=False, is_own_account=True, balance_source=None,
        )
    )
    await db_session.flush()

    balances = await account_balances.account_balances_in_base(
        db_session, *await exact_figures.conversion(db_session)
    )

    assert balances.total is not None and balances.total.amount == 500


async def test_an_unknown_source_is_withheld(db_session: AsyncSession) -> None:
    """FAIL-CLOSED on a value this code has not been taught. A later 'stale' or 'estimated' is
    withheld the day it is first written, rather than silently summed until somebody notices."""
    db_session.add(
        Account(
            id="future", iban="NL01FUTURE000001", name="Later", balance=500.0, currency="EUR",
            is_active=True, is_manual=False, is_own_account=True, balance_source="estimated",
        )
    )
    await db_session.flush()

    balances = await account_balances.account_balances_in_base(
        db_session, *await exact_figures.conversion(db_session)
    )

    assert balances.total is None


# ── the way out ───────────────────────────────────────────────────────────────────────────────


async def test_typing_the_balance_by_hand_ends_the_refusal(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """THE DEAD END, and it is not hypothetical. An absent account's placeholder IS `0.0`, so a
    reader typing `0` — the correct action for a genuinely empty account the bank never reports —
    takes the `body.balance != account.balance` branch and changes nothing. The account stays
    withheld with no exit. The stamp must be split from the adjustment."""
    await run_sync(db_session, [CHECKING], {})

    resp = await client.patch(f"/api/v1/accounts/{_UID}", json={"balance": 0})
    assert resp.status_code == 200, resp.text

    account = await _account(db_session)
    assert account.balance_source == "user"

    total, _trace = await net_worth.compute_net_worth_traced(db_session)
    assert total == pytest.approx(0.0)


async def test_balance_source_is_not_settable_through_the_api(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """It records what happened, not what anyone chose — the same rule `account_kind_source`
    carries, enforced the same way: by absence from `AccountUpdate`."""
    await run_sync(db_session, [CHECKING], {})

    resp = await client.patch(f"/api/v1/accounts/{_UID}", json={"balance_source": "provider"})
    assert resp.status_code in (200, 422), resp.text

    account = await _account(db_session)
    assert account.balance_source == "absent"
