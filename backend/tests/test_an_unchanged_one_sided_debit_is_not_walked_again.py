"""A one-sided debit is walked again only when what its walk reads changed (#2924, APP-14).

Since #2826 every run walked every debit an earlier run flagged one-sided, so its other leg pairs
when it syncs later; nearly all of them found nothing again. A walk that finds no credit now leaves
its key on the row (`one_sided_walk_key`): a digest of the row's own fields, the candidate credits of
its amount, the own accounts, the windows and the matcher's code. The next run walks the row only
when that key differs, so each change that can give it a credit walks it again, and the skip gives
the ledger every run without it gives.
"""
from __future__ import annotations

import random
import uuid
from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.services import transfer_matcher

pytestmark = pytest.mark.asyncio

IBAN_CHK = "NL00WALK0000000001"
IBAN_SAV = "NL00WALK0000000002"
IBAN_JOINT = "NL00WALK0000000003"
IBAN_SHOP = "NL98SHOP0000002924"
_D = date(2026, 7, 1)


def _account(aid: str, iban: str | None, *, manual: bool = False) -> Account:
    return Account(
        id=aid, iban=iban, name=f"{aid} account", balance=0.0, currency="EUR", is_active=True,
        is_manual=manual, is_own_account=True, manual_account_kind="savings" if manual else "checking",
        created_at=datetime(2026, 1, 1),
    )


def _txn(tid: str, account_id: str, amount: float, day: date = _D, **kw: Any) -> Transaction:
    return Transaction(
        id=tid, account_id=account_id, booking_date=day, value_date=day, amount=amount, currency="EUR",
        is_internal_transfer=kw.pop("internal", False), is_manual_override=False, **kw,
    )


@pytest.fixture
def walked(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The ids of every row a run's walks loaded."""
    seen: list[str] = []
    rows = transfer_matcher._rows

    async def recording(session: AsyncSession, ids: Any) -> Any:
        seen.extend(ids)
        async for row in rows(session, ids):
            yield row

    monkeypatch.setattr(transfer_matcher, "_rows", recording)
    return seen


async def _run(db: AsyncSession, days: int = 2) -> None:
    await db.commit()
    await transfer_matcher.match_internal_transfers(db, timeframe_days=days, adjust_manual_balances=False)
    await db.commit()


async def _stored(db: AsyncSession, tid: str) -> tuple[bool, str | None, str | None]:
    row = (
        await db.execute(
            select(Transaction.is_internal_transfer, Transaction.matched_transfer_id, Transaction.one_sided_walk_key)
            .where(Transaction.id == tid)
        )
    ).one()
    return row[0], row[1], row[2]


async def _settled(db: AsyncSession, walked: list[str]) -> None:
    """chk and sav, and a one-sided debit of 300 to savings whose credit never came: walked once to
    its key, then no longer."""
    db.add_all([_account("chk", IBAN_CHK), _account("sav", IBAN_SAV)])
    await db.flush()
    db.add(_txn("a_out", "chk", -300.0, counterparty_iban=IBAN_SAV, description="To savings"))
    await _run(db)
    assert (await _stored(db, "a_out"))[:2] == (True, None)
    walked.clear()
    await _run(db)
    assert "a_out" in walked
    assert (await _stored(db, "a_out"))[2] is not None
    walked.clear()


async def test_a_one_sided_debit_nothing_changed_for_is_not_walked_again(
    db_session: AsyncSession, walked: list[str]
) -> None:
    await _settled(db_session, walked)
    stamped_at = (await db_session.execute(text("SELECT updated_at FROM transactions WHERE id = 'a_out'"))).scalar()
    db_session.add(_txn("other", "sav", 299.99, day=_D + timedelta(days=1), description="Interest"))
    await _run(db_session)
    assert "a_out" not in walked
    assert (await _stored(db_session, "a_out"))[:2] == (True, None)
    # The key is the matcher's bookkeeping, not a change of the row: nothing re-sorts it.
    assert (await db_session.execute(text("SELECT updated_at FROM transactions WHERE id = 'a_out'"))).scalar() == (
        stamped_at
    )


async def _credit_of_its_amount(db: AsyncSession) -> None:
    db.add(_txn("b_in", "sav", 300.0, day=_D + timedelta(days=1), description="Deposit"))


async def _credit_out_of_the_window(db: AsyncSession) -> None:
    db.add(_txn("b_far", "sav", 300.0, day=_D + timedelta(days=40), description="Deposit"))


async def _credit_freed(db: AsyncSession) -> None:
    """A credit of 300 another debit held, let go: a candidate again."""
    db.add(_txn("p_out", "chk", -300.0, day=_D + timedelta(days=60), internal=True, counterparty_iban=IBAN_SAV))
    db.add(_txn("p_in", "sav", 300.0, day=_D + timedelta(days=60), internal=True, matched_transfer_id="p_out"))
    await db.flush()
    await db.execute(update(Transaction).where(Transaction.id == "p_out").values(matched_transfer_id="p_in"))
    await _run(db)
    await db.execute(
        update(Transaction).where(Transaction.id.in_(["p_out", "p_in"])).values(
            is_internal_transfer=False, matched_transfer_id=None
        )
    )


async def _new_own_account(db: AsyncSession) -> None:
    db.add(_account("joint", IBAN_JOINT))


async def _its_own_text(db: AsyncSession) -> None:
    await db.execute(update(Transaction).where(Transaction.id == "a_out").values(description="Saving, July"))


async def _the_code(db: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(transfer_matcher, "_WALK_CODE", b"another version")


CHANGES: dict[str, Callable[..., Any]] = {
    "a-credit-of-its-amount": _credit_of_its_amount,
    "a-credit-of-its-amount-out-of-the-window": _credit_out_of_the_window,
    "a-credit-of-its-amount-let-go": _credit_freed,
    "a-new-own-account": _new_own_account,
    "its-own-description": _its_own_text,
    "the-matchers-code": _the_code,
    "the-window": lambda db: None,
}


@pytest.mark.parametrize("change", list(CHANGES))
async def test_every_change_its_walk_reads_walks_it_again(
    db_session: AsyncSession, walked: list[str], monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    await _settled(db_session, walked)
    step = CHANGES[change]
    done = step(db_session, monkeypatch) if change == "the-matchers-code" else step(db_session)
    if done is not None:
        await done
    await db_session.flush()
    walked.clear()
    await _run(db_session, days=3 if change == "the-window" else 2)
    assert "a_out" in walked
    expected = "b_in" if change == "a-credit-of-its-amount" else None
    assert (await _stored(db_session, "a_out"))[:2] == (True, expected)


async def test_a_debit_whose_credit_another_debit_took_this_run_keeps_no_key(db_session: AsyncSession) -> None:
    """The credit it would have taken went to an unflagged debit walked first: the walk found a credit
    this run's own pair took, so the next run walks it again."""
    db_session.add_all([_account("chk", IBAN_CHK), _account("sav", IBAN_SAV)])
    await db_session.flush()
    db_session.add_all([
        _txn("a_one_sided", "chk", -300.0, internal=True, counterparty_iban=IBAN_SAV),
        _txn("u_out", "chk", -300.0, counterparty_iban=IBAN_SAV),
        _txn("b_in", "sav", 300.0, day=_D + timedelta(days=1)),
    ])
    await _run(db_session)
    assert await _stored(db_session, "u_out") == (True, "b_in", None)
    assert await _stored(db_session, "a_one_sided") == (True, None, None)


async def test_a_debit_whose_amount_a_pair_of_this_run_took_keeps_no_key(db_session: AsyncSession) -> None:
    """A one-sided debit to savings takes the credit of 300; a one-sided debit to a stranger of 300
    walked after it reads that credit as flagged now, and no longer as a candidate. It keeps no key:
    should the pair come down and the credit be as it was, the next run walks it again."""
    db_session.add_all([_account("chk", IBAN_CHK), _account("sav", IBAN_SAV)])
    await db_session.flush()
    db_session.add_all([
        _txn("a_one_sided", "chk", -300.0, internal=True, counterparty_iban=IBAN_SAV),
        _txn("s_one_sided", "chk", -300.0, internal=True, counterparty_iban=IBAN_SHOP),
        _txn("b_in", "sav", 300.0, day=_D + timedelta(days=1), counterparty_iban=IBAN_CHK),
    ])
    await _run(db_session)
    assert await _stored(db_session, "a_one_sided") == (True, "b_in", None)
    assert await _stored(db_session, "s_one_sided") == (True, None, None)


async def test_a_debit_to_a_hand_kept_pot_keeps_no_key(db_session: AsyncSession) -> None:
    """It waits for the pot's leg typed by hand (APP-10), which reads more than the key holds."""
    db_session.add_all([_account("chk", IBAN_CHK), _account("pot", IBAN_SAV, manual=True)])
    await db_session.flush()
    db_session.add(_txn("a_out", "chk", -300.0, internal=True, counterparty_iban=IBAN_SAV))
    await _run(db_session)
    await _run(db_session)
    assert await _stored(db_session, "a_out") == (True, None, None)


async def _ledger_after_rounds(db: AsyncSession, seed: int) -> dict[str, tuple[bool, str | None]]:
    """Four rounds of invented rows with a run after each, and a run with nothing new: legs of 100 to
    600 between three own accounts and a shop, naming an account, a stranger or nothing, days apart."""
    rng = random.Random(seed)
    db.add_all([_account("chk", IBAN_CHK), _account("sav", IBAN_SAV), _account("joint", IBAN_JOINT)])
    await db.flush()
    ibans = {"chk": IBAN_CHK, "sav": IBAN_SAV, "joint": IBAN_JOINT}
    n = 0
    for _round in range(4):
        for _ in range(rng.randint(3, 7)):
            n += 1
            account = rng.choice(list(ibans))
            names = rng.choice([*(i for a, i in ibans.items() if a != account), IBAN_SHOP, None])
            amount = rng.choice([100.0, 200.0, 300.0, 400.0, 500.0, 600.0]) * rng.choice([-1, 1])
            db.add(_txn(f"r{n:03d}", account, amount, _D + timedelta(days=rng.randint(0, 5)), counterparty_iban=names))
        if n > 3 and rng.random() < 0.5:
            await db.execute(
                update(Transaction).where(Transaction.id == f"r{rng.randint(1, n):03d}").values(description="Edited")
            )
        await _run(db)
    await _run(db)
    rows = (await db.execute(select(Transaction.id, Transaction.is_internal_transfer, Transaction.matched_transfer_id))).all()
    return {row[0]: (row[1], row[2]) for row in rows}


@pytest.mark.parametrize("seed", range(5))
async def test_the_skip_gives_the_ledger_a_walk_of_every_one_sided_debit_gives(
    db_session: AsyncSession, walked: list[str], monkeypatch: pytest.MonkeyPatch, seed: int
) -> None:
    with_keys = await _ledger_after_rounds(db_session, seed)
    walks_with_keys = len(walked)
    walked.clear()
    await db_session.execute(text("DELETE FROM transactions"))
    await db_session.execute(text("DELETE FROM accounts"))
    await db_session.commit()
    # A key no run repeats: every one-sided debit is walked every run, as before #2924.
    monkeypatch.setattr(transfer_matcher, "_walk_key", lambda *_: uuid.uuid4().hex)
    walking_all = await _ledger_after_rounds(db_session, seed)
    assert with_keys == walking_all
    assert walks_with_keys < len(walked), "the ledger skipped no walk, so it proves nothing"


async def test_each_field_a_walk_reads_is_in_its_key() -> None:
    row = _txn("d", "chk", -300.0, counterparty_iban=IBAN_SAV, counterparty_name="Savings", description="x")
    row.amount_minor = -30000
    credit = _txn("c", "sav", 300.0, counterparty_iban=IBAN_CHK, counterparty_name="Current")
    base_bucket = transfer_matcher._bucket_digest([credit])
    base = transfer_matcher._walk_key(b"context", base_bucket, row)
    assert transfer_matcher._walk_key(b"context", base_bucket, row) == base
    assert transfer_matcher._walk_key(b"other", base_bucket, row) != base
    for column in transfer_matcher._WALK_KEY_COLUMNS:
        changed = _txn("d", "chk", -300.0, counterparty_iban=IBAN_SAV, counterparty_name="Savings", description="x")
        changed.amount_minor = -30000
        setattr(changed, column.key, date(2020, 1, 1) if column.key == "booking_date" else "changed")
        assert transfer_matcher._walk_key(b"context", base_bucket, changed) != base, column.key
    for field in transfer_matcher._CREDIT_KEY_FIELDS:
        other = _txn("c", "sav", 300.0, counterparty_iban=IBAN_CHK, counterparty_name="Current")
        setattr(other, field, date(2020, 1, 1) if field == "booking_date" else not getattr(other, field)
                if isinstance(getattr(other, field), bool) else "changed")
        assert transfer_matcher._bucket_digest([other]) != base_bucket, field
