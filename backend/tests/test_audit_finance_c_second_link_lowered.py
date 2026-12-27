"""A second link the matcher wrote to one credit comes down on the next run (#2859, item 2).

Before APP-9 (#2826) a credit the reader confirmed as internal stayed a candidate after its first
debit was linked to it, and the next run linked a second debit of the same amount to it as well: a
rent paid to a stranger left spending as an internal transfer. APP-9 stops new ones; a ledger that
holds one already kept it. Every run now lowers each such second link: the debit the credit links
back to keeps its pair, and the other is free again, to pair with a credit of its own or to count
as what it is.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import CAT_INTERNAL
from app.models.account import Account
from app.models.transaction import Transaction
from app.services.transfer_matcher import match_internal_transfers

pytestmark = pytest.mark.asyncio

IBAN_CHK = "NL00AUDL0000000001"
IBAN_SAV = "NL00AUDL0000000002"
IBAN_POT = "NL00AUDL0000000003"
IBAN_LANDLORD = "NL99LAND0000000077"
_D = date(2026, 5, 1)
_CREATED = datetime(2026, 1, 1, 12, 0)


async def _accounts(db: AsyncSession) -> None:
    for aid, iban, name, kind, manual in (
        ("chk", IBAN_CHK, "Current account", "checking", False),
        ("sav", IBAN_SAV, "Savings account", "savings", False),
        ("pot", IBAN_POT, "Holiday jar", "savings", True),
    ):
        db.add(Account(
            id=aid, iban=iban, name=name, balance=1000.0, currency="EUR", is_active=True,
            is_manual=manual, is_own_account=True, manual_account_kind=kind, created_at=_CREATED,
            balance_as_of=date(2026, 1, 1) if manual else None,
        ))
    await db.flush()


async def _row(
    db: AsyncSession, tid: str, account_id: str, amount: float, *, day: date = _D,
    cp_iban: str | None = None, cp_name: str | None = None, internal: bool = False,
    override: bool = False, linked: str | None = None, category: str | None = None,
    duplicate_of: str | None = None, moved: str | None = None,
) -> None:
    db.add(Transaction(
        id=tid, account_id=account_id, booking_date=day, value_date=day, amount=amount,
        currency="EUR", counterparty_iban=cp_iban, counterparty_name=cp_name,
        is_internal_transfer=internal, is_manual_override=override, is_locked_by_user=override,
        category_id=category, duplicate_of_id=duplicate_of,
        moved_manual_account_id=moved, moved_manual_minor_units=50000 if moved else None,
    ))
    await db.flush()
    if linked is not None:
        # Written once every row is in: a link names a row the foreign key wants there first.
        db.info.setdefault("links", []).append((tid, linked))


async def _run(db: AsyncSession) -> int:
    for tid, linked in db.info.pop("links", []):
        await db.execute(update(Transaction).where(Transaction.id == tid).values(matched_transfer_id=linked))
    await db.commit()
    count = await match_internal_transfers(db, timeframe_days=2, adjust_manual_balances=True)
    await db.commit()
    return count


async def _state(db: AsyncSession, tid: str) -> tuple[bool, str | None]:
    row = await db.get(Transaction, tid)
    assert row is not None
    await db.refresh(row)
    return row.is_internal_transfer, row.matched_transfer_id


async def _as_main_wrote_it(db: AsyncSession, *, back_link: str | None = "a_move") -> None:
    """A transfer to savings, the savings credit the reader confirmed, and a rent of the same
    amount a day later to the landlord: main linked both debits to the credit."""
    await _accounts(db)
    await _row(db, "a_move", "chk", -500.0, cp_iban=IBAN_SAV, internal=True, linked="c_in")
    await _row(
        db, "b_rent", "chk", -500.0, day=_D + timedelta(days=1), cp_iban=IBAN_LANDLORD,
        cp_name="Landlord BV", internal=True, linked="c_in", category=CAT_INTERNAL,
    )
    await _row(db, "c_in", "sav", 500.0, cp_iban=IBAN_CHK, internal=True, override=True, linked=back_link)


async def test_the_rent_main_linked_to_a_taken_credit_counts_as_spending_again(db_session: AsyncSession) -> None:
    await _as_main_wrote_it(db_session)
    await _run(db_session)
    assert await _state(db_session, "a_move") == (True, "c_in")
    assert await _state(db_session, "b_rent") == (False, None), "the second link stayed"
    assert await _state(db_session, "c_in") == (True, "a_move")
    rent = await db_session.get(Transaction, "b_rent")
    assert rent is not None and rent.category_id is None


async def test_the_debit_the_credit_links_back_to_keeps_the_pair_whatever_its_date(
    db_session: AsyncSession,
) -> None:
    """The credit names the rent's day-later debit: that is its pair, and the nearer one is freed."""
    await _as_main_wrote_it(db_session, back_link="b_rent")
    await _run(db_session)
    assert await _state(db_session, "b_rent") == (True, "c_in")
    # Freed, the transfer to savings finds no credit of its own and is a one-sided transfer.
    assert await _state(db_session, "a_move") == (True, None)


async def test_with_no_link_back_the_nearest_debit_keeps_the_pair(db_session: AsyncSession) -> None:
    await _as_main_wrote_it(db_session, back_link=None)
    await _run(db_session)
    assert await _state(db_session, "a_move") == (True, "c_in")
    assert await _state(db_session, "b_rent") == (False, None)


async def test_with_no_link_back_two_debits_as_near_go_by_id(db_session: AsyncSession) -> None:
    await _accounts(db_session)
    await _row(db_session, "b_rent", "chk", -500.0, day=_D + timedelta(days=1), cp_iban=IBAN_LANDLORD,
               internal=True, linked="c_in")
    await _row(db_session, "a_rent", "chk", -500.0, day=_D - timedelta(days=1), cp_iban=IBAN_LANDLORD,
               internal=True, linked="c_in")
    await _row(db_session, "c_in", "sav", 500.0, internal=True, override=True)
    await _run(db_session)
    assert await _state(db_session, "a_rent") == (True, "c_in")
    assert await _state(db_session, "b_rent") == (False, None)


async def test_a_link_the_reader_made_stays_and_the_matchers_second_comes_down(db_session: AsyncSession) -> None:
    """The reader linked the rent row to the credit themselves (their own pick); the matcher's link
    beside it is the second, whatever the credit names."""
    await _accounts(db_session)
    await _row(db_session, "a_move", "chk", -500.0, cp_iban=IBAN_SAV, internal=True, linked="c_in")
    await _row(db_session, "b_pick", "chk", -500.0, day=_D + timedelta(days=1), internal=True,
               override=True, linked="c_in")
    await _row(db_session, "c_in", "sav", 500.0, internal=True, override=True, linked=None)
    await _run(db_session)
    assert await _state(db_session, "b_pick") == (True, "c_in")
    assert await _state(db_session, "a_move") == (True, None)


async def test_two_links_the_reader_made_both_stay(db_session: AsyncSession) -> None:
    await _accounts(db_session)
    await _row(db_session, "a_pick", "chk", -500.0, internal=True, override=True, linked="c_in")
    await _row(db_session, "b_pick", "chk", -500.0, internal=True, override=True, linked="c_in")
    await _row(db_session, "c_in", "sav", 500.0, internal=True, override=True, linked="a_pick")
    await _run(db_session)
    assert await _state(db_session, "a_pick") == (True, "c_in")
    assert await _state(db_session, "b_pick") == (True, "c_in")


async def test_a_second_link_that_moved_a_pot_is_left_as_it_stands(db_session: AsyncSession) -> None:
    """A row that carries a pot's move is not lowered here: the move would have to be given back,
    which is the unlink endpoint's work, not a run's."""
    await _accounts(db_session)
    await _row(db_session, "a_move", "chk", -500.0, cp_iban=IBAN_SAV, internal=True, linked="c_in")
    await _row(db_session, "b_moved", "chk", -500.0, internal=True, linked="c_in", moved="pot")
    await _row(db_session, "c_in", "sav", 500.0, internal=True, override=True, linked="a_move")
    await _run(db_session)
    assert await _state(db_session, "b_moved") == (True, "c_in")
    pot = await db_session.get(Account, "pot")
    assert pot is not None
    await db_session.refresh(pot)
    assert pot.balance == pytest.approx(1000.0)


async def test_a_hidden_row_linking_to_the_credit_is_no_second_link(db_session: AsyncSession) -> None:
    """A pending row hidden behind its booking holds the pair it had; only visible rows are links."""
    await _accounts(db_session)
    await _row(db_session, "a_move", "chk", -500.0, cp_iban=IBAN_SAV, internal=True, linked="c_in")
    await _row(db_session, "a_pending", "chk", -500.0, cp_iban=IBAN_SAV, internal=True, linked="c_in",
               duplicate_of="a_move")
    await _row(db_session, "c_in", "sav", 500.0, internal=True, override=True, linked="a_move")
    await _run(db_session)
    assert await _state(db_session, "a_move") == (True, "c_in")
    assert await _state(db_session, "a_pending") == (True, "c_in")


async def test_a_freed_debit_pairs_with_its_own_credit_in_the_same_run(db_session: AsyncSession) -> None:
    """Freed before the walk: a second transfer main linked to the taken credit pairs with the
    savings credit that is its own, which main left unpaired."""
    await _accounts(db_session)
    await _row(db_session, "a_move", "chk", -500.0, cp_iban=IBAN_SAV, internal=True, linked="c_in")
    await _row(db_session, "b_move", "chk", -500.0, day=_D + timedelta(days=3), cp_iban=IBAN_SAV,
               internal=True, linked="c_in")
    await _row(db_session, "c_in", "sav", 500.0, internal=True, override=True, linked="a_move")
    await _row(db_session, "d_in", "sav", 500.0, day=_D + timedelta(days=3), cp_iban=IBAN_CHK)
    await _run(db_session)
    assert await _state(db_session, "a_move") == (True, "c_in")
    assert await _state(db_session, "b_move") == (True, "d_in")
    assert await _state(db_session, "d_in") == (True, "b_move")


async def test_a_freed_transfer_to_a_hand_kept_pot_moves_the_pot_it_never_moved(db_session: AsyncSession) -> None:
    """Main linked a transfer to the hand-kept pot to the taken credit, so the pot never moved by
    it. Freed, it is a one-sided transfer to the pot, which moves the pot once."""
    await _accounts(db_session)
    await _row(db_session, "a_move", "chk", -500.0, cp_iban=IBAN_SAV, internal=True, linked="c_in")
    await _row(db_session, "b_pot", "chk", -500.0, day=_D + timedelta(days=1), cp_iban=IBAN_POT,
               internal=True, linked="c_in")
    await _row(db_session, "c_in", "sav", 500.0, internal=True, override=True, linked="a_move")
    await _run(db_session)
    await _run(db_session)
    assert await _state(db_session, "b_pot") == (True, None)
    pot = await db_session.get(Account, "pot")
    assert pot is not None
    await db_session.refresh(pot)
    assert pot.balance == pytest.approx(1500.0)


async def test_the_repair_is_done_once(db_session: AsyncSession) -> None:
    await _as_main_wrote_it(db_session)
    await _run(db_session)
    first = [await _state(db_session, tid) for tid in ("a_move", "b_rent", "c_in")]
    await _run(db_session)
    assert [await _state(db_session, tid) for tid in ("a_move", "b_rent", "c_in")] == first
