"""The transfer pass walks its rows a batch at a time and links, flags and moves exactly what it did
when it held them all.

The pair pass and the one-sided pass used to load every unmatched row into a list. They now walk
the same statement a batch at a time (`transfer_matcher._walk`), so a large rematch no longer keeps
every row in memory. The order still decides the outcome: two equal debits compete for one credit,
and a loan kept by hand takes only the repayments that fit, row after row. So the walk must keep the
statement's order, which is not the order of the ids: the ledger is written against it, and the
winners are named. And the same ledger, run with a batch of one, two, three and one larger than the
ledger, must end in the same rows and the same balances to the last column.
Every figure here is made up.

One mutant of `_walk` changes nothing a test can read, so none here reads it (#2692):
`yield_per=None` for `yield_per=_WALK_BATCH` on the statement that reads the ids. The same ids come
back in the same order either way; `yield_per` only bounds how many rows the driver fetches and the
ORM builds at a time, which is the memory the walk saves, not a result.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.services import transfer_matcher
from app.services.transfer_matcher import match_internal_transfers
from tests.conftest import _reset_database

pytestmark = pytest.mark.asyncio

_CREATED = datetime(2026, 1, 1, 12, 0)
_IBANS = {f"own{i}": f"NL00WALK{i:010d}" for i in range(3)}
_POT_IBAN = "NL00WALKPOT0000000009"
_LOAN_IBAN = "NL00WALKLOAN000000008"
#: The audit columns (`TimestampMixin`): set from the clock, so two runs differ in them by nature.
_WALL_CLOCK = {"created_at", "updated_at"}


async def _seed(db: AsyncSession) -> None:
    db.add_all([
        Account(id=acc, iban=iban, name=f"Own {acc}", balance=0.0, currency="EUR", is_active=True,
                is_manual=False, is_own_account=True, created_at=_CREATED)
        for acc, iban in _IBANS.items()
    ])
    db.add(Account(id="pot", iban=_POT_IBAN, name="Pot", balance=1000.0, currency="EUR",
                   is_active=True, is_manual=True, is_own_account=True, created_at=_CREATED))
    # A loan kept by hand, 100 owed: a repayment may lower it to nothing, never past it.
    db.add(Account(id="loan", iban=_LOAN_IBAN, name="Loan", balance=-100.0, currency="EUR",
                   is_active=True, is_manual=True, is_own_account=True, manual_account_kind="debt",
                   created_at=_CREATED))
    await db.flush()

    rows: list[Transaction] = []

    def row(tid: str, acc: str, day: date, amount: float, iban: str | None, name: str,
            description: str | None = None) -> None:
        rows.append(Transaction(
            id=tid, account_id=acc, booking_date=day, value_date=day, amount=amount, currency="EUR",
            counterparty_iban=iban, counterparty_name=name, description=description,
            is_internal_transfer=False, is_manual_override=False))

    base = date(2026, 3, 1)
    # Ordinary pairs between own accounts, a mix of days and amounts.
    for p in range(12):
        a, b = f"own{p % 3}", f"own{(p + 1) % 3}"
        day = base + timedelta(days=p % 5)
        amount = round(25.0 + p * 1.5, 2)
        row(f"pd{p:02d}", a, day, -amount, _IBANS[b], f"Own {b}")
        row(f"pc{p:02d}", b, day, amount, _IBANS[a], f"Own {a}")
    # Ties: two equal debits on the same day compete for one credit; whichever the walk meets
    # first takes it. Twice, on different accounts: in the first the `b` debit is written first,
    # against the order of the ids, in the second the `a` debit, with it. So a walk in either id
    # order (rather than the statement's) picks the wrong winner in one of them.
    for t, (a, b) in enumerate((("own0", "own1"), ("own2", "own0"))):
        day = base + timedelta(days=10 + t)
        first, second = (f"tie{t}b", f"tie{t}a") if t == 0 else (f"tie{t}a", f"tie{t}b")
        row(first, a, day, -77.0, _IBANS[b], f"Own {b}")
        row(second, a, day, -77.0, _IBANS[b], f"Own {b}")
        row(f"tie{t}c", b, day, 77.0, _IBANS[a], f"Own {a}")
    # Two repayments of the loan, of which only one fits under what is owed: the first walked
    # lowers it. `loan9` is written first, against the order of the ids.
    row("loan9", "own0", base + timedelta(days=20), -80.0, _LOAN_IBAN, "Loan")
    row("loan1", "own1", base + timedelta(days=20), -50.0, _LOAN_IBAN, "Loan")
    # Spending and income that are no transfer at all.
    for s in range(6):
        day = base + timedelta(days=s)
        row(f"shop{s}", f"own{s % 3}", day, -round(9.99 + s, 2), "NL00SHOP0000000000" + str(s), "Shop")
        row(f"pay{s}", f"own{s % 3}", day, round(1000.0 + s, 2), "NL00WORK000000000" + str(s), "Work")
    # Moves into and out of the hand-kept pot, one after the other: its balance runs row by row.
    # Written last, so a walk that drops its last row leaves a move undone.
    for m, amount in enumerate((-200.0, -150.0, 300.0, -50.0)):
        row(f"pot{m}", f"own{m % 3}", base + timedelta(days=15 + m), amount, _POT_IBAN, "Pot")
    db.add_all(rows)
    await db.commit()


async def _ledger(db: AsyncSession) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    transactions = (await db.execute(text("SELECT * FROM transactions ORDER BY id"))).mappings().all()
    accounts = (await db.execute(text("SELECT * FROM accounts ORDER BY id"))).mappings().all()
    return [dict(r) for r in transactions], [dict(r) for r in accounts]


async def test_every_batch_size_gives_the_same_ledger(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    outcomes = []
    for batch in (10_000, 1, 2, 3):
        # Raises if `_WALK_BATCH` is renamed, so the batch sizes never quietly stop applying.
        monkeypatch.setattr(transfer_matcher, "_WALK_BATCH", batch)
        await _reset_database(db_session)
        await db_session.execute(text("DELETE FROM transactions"))
        await db_session.execute(text("DELETE FROM accounts"))
        await db_session.commit()
        await _seed(db_session)
        matched = await match_internal_transfers(db_session)
        await db_session.commit()
        db_session.expunge_all()
        outcomes.append((batch, matched, await _ledger(db_session)))

    whole_batch, whole_matched, (whole_rows, whole_accounts) = outcomes[0]
    # The pass did real work on this ledger, in the statement's order: every ordinary pair, the
    # first-written debit of each tie, the pot moves and the first loan repayment.
    flagged = {r["id"] for r in whole_rows if r["is_internal_transfer"]}
    assert {f"pd{p:02d}" for p in range(12)} | {f"pc{p:02d}" for p in range(12)} <= flagged
    by_id = {r["id"]: r for r in whole_rows}
    # The debit written first, which the statement returns first, takes the credit.
    for t, winner, loser in ((0, "b", "a"), (1, "a", "b")):
        assert by_id[f"tie{t}{winner}"]["matched_transfer_id"] == f"tie{t}c"
        assert by_id[f"tie{t}c"]["matched_transfer_id"] == f"tie{t}{winner}"
        assert by_id[f"tie{t}{loser}"]["matched_transfer_id"] is None
    assert {f"pot{m}" for m in range(4)} <= flagged
    # The repayment walked first lowers the loan from 100 owed to 20; the second no longer fits.
    assert by_id["loan9"]["moved_manual_account_id"] == "loan"
    assert by_id["loan1"]["moved_manual_account_id"] is None
    assert next(a for a in whole_accounts if a["id"] == "loan")["balance"] == -20.0
    assert not {f"shop{s}" for s in range(6)} & flagged
    assert not {f"pay{s}" for s in range(6)} & flagged
    pot = next(a for a in whole_accounts if a["id"] == "pot")
    assert pot["balance"] != 1000.0
    assert whole_matched > 0

    for batch, matched, (rows, accounts) in outcomes[1:]:
        assert matched == whole_matched, f"batch {batch}"
        assert _differences(rows, whole_rows) == [], f"batch {batch}: transactions differ from batch {whole_batch}"
        assert _differences(accounts, whole_accounts) == [], f"batch {batch}: accounts differ from batch {whole_batch}"


def _differences(left: list[dict[str, Any]], right: list[dict[str, Any]]) -> list[tuple[Any, str, Any, Any]]:
    """(row id, column, this run, the reference run) for every cell that differs, but for the audit
    columns, which hold the wall clock of each run."""
    assert [r["id"] for r in left] == [r["id"] for r in right]
    return [
        (a["id"], key, a[key], b[key])
        for a, b in zip(left, right, strict=True)
        for key in a
        if key not in _WALL_CLOCK and a[key] != b[key]
    ]
