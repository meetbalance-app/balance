"""The internal-transfer matcher must not issue a credit-lookup SELECT per
debit. Its SELECT count stays a small constant regardless of how many transfers exist —
a regression guard against the O(debits) N+1 the audit found."""
from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.services.transfer_matcher import match_internal_transfers
from tests.conftest import test_engine

pytestmark = pytest.mark.asyncio


async def _seed_pairs(db: AsyncSession, n_pairs: int) -> None:
    accounts = [
        Account(id=f"pacc{i}", iban=f"NL00PERF{i:012d}", name=f"Perf {i}", balance=0.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True)
        for i in range(4)
    ]
    db.add_all(accounts)
    await db.flush()
    ibans = {a.id: a.iban for a in accounts}
    base = date(2026, 1, 1)
    for p in range(n_pairs):
        a, b = f"pacc{p % 4}", f"pacc{(p + 1) % 4}"
        amt = round(10.0 + p * 0.13, 2)
        d = base + timedelta(days=p % 20)
        db.add(Transaction(id=f"pd{p}", account_id=a, booking_date=d, value_date=d, amount=-amt,
                           currency="EUR", counterparty_iban=ibans[b],
                           counterparty_name=f"Perf {(p + 1) % 4}", is_internal_transfer=False,
                           is_manual_override=False))
        db.add(Transaction(id=f"pc{p}", account_id=b, booking_date=d, value_date=d, amount=amt,
                           currency="EUR", counterparty_iban=ibans[a],
                           counterparty_name=f"Perf {p % 4}", is_internal_transfer=False,
                           is_manual_override=False))
    await db.commit()


@pytest.mark.parametrize("n_pairs", [8, 64])
async def test_matcher_select_count_is_constant(db_session: AsyncSession, n_pairs: int) -> None:
    await _seed_pairs(db_session, n_pairs)

    selects = {"n": 0}

    def _on_exec(conn, cursor, statement, params, context, executemany):  # noqa: ANN001
        if statement.lstrip().upper().startswith("SELECT"):
            selects["n"] += 1

    event.listen(test_engine.sync_engine, "before_cursor_execute", _on_exec)
    try:
        matched = await match_internal_transfers(db_session, adjust_manual_balances=False)
    finally:
        event.remove(test_engine.sync_engine, "before_cursor_execute", _on_exec)
    await db_session.commit()

    assert matched == n_pairs  # every pair links, at both sizes
    # Constant handful (accounts + debits + credit-pool + manual-block + one-sided + the second-link
    # check of #2859, one grouped read whatever the size), NOT ~n_pairs.
    # The old code issued one credit SELECT per debit (and one override SELECT per one-sided txn).
    assert selects["n"] <= 9, f"{selects['n']} SELECTs for {n_pairs} pairs — matcher N+1 regressed"
