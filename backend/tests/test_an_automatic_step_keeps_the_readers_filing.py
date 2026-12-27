"""Three automatic steps that overwrote or froze a reader's filing (#1742).

Measured before the change, each with synthetic rows:

1. "Not a transfer" on the row itself. `PATCH /transactions/{id}` with `is_internal_transfer: false`
   left the touched row in Uncategorized with the override AND the lock, and the question screen
   passes over the reader's own rows: it was never filed or asked again. Only its counter-booking
   went back to the engine. The row keeps the override now — it is the refusal the transfer matcher
   reads (manual and not internal); handed back to the engine, the next pass paired the two rows
   again — but not the lock, and the questions ask it.
2. The memory after a sync: `test_the_memory_keeps_a_rows_own_filing.py`, which touches no guarded
   file and stands on its own.
3. From pending to booked. `same_booking._hand_over` guarded the category with the override but not
   the transfer mark or the exclusion mark: a booking the reader had filed by hand took the pending
   row's flag at the next sync. Both marks go over only onto a booking nobody filed by hand, and a
   booking that keeps no transfer mark takes no move on a hand-kept pot either: the pending row gives
   its move back, where `hand_over_move` used to hand it to a row that is no transfer.
"""

from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import CAT_INTERNAL, CAT_UNCATEGORIZED
from app.models.account import Account
from app.models.transaction import Transaction
from app.services import questions
from app.services.transfer_matcher import match_internal_transfers
from tests.test_import_no_duplicates import _eb, _rows, _sync
from tests.test_one_payment_moves_a_pot_once import TO_POT, TO_POT_BOOKED, _pot, _pot_balance
from tests.test_one_payment_moves_a_pot_once import _eb as _eb_to_pot
from tests.test_one_payment_moves_a_pot_once import _rows as _all_rows
from tests.test_one_payment_moves_a_pot_once import _sync as _sync_checking

pytestmark = pytest.mark.asyncio


# ── 1. "not a transfer" on the row itself ─────────────────────────────────────────────────────────


async def _a_pair_the_matcher_made(db: AsyncSession) -> None:
    db.add_all([
        Account(id="cur_1742", iban="NL00PAIR0000017421", name="Current", balance=1000.0, currency="EUR",
                is_active=True, is_manual=False),
        Account(id="sav_1742", iban="NL00PAIR0000017422", name="Savings", balance=5000.0, currency="EUR",
                is_active=True, is_manual=False),
    ])
    await db.flush()
    day = date(2026, 7, 1)
    db.add_all([
        Transaction(id="out_1742", account_id="cur_1742", booking_date=day, value_date=day, amount=-750.0,
                    currency="EUR", counterparty_name="Own savings", counterparty_iban="NL00PAIR0000017422",
                    description="To savings", is_internal_transfer=False, is_manual_override=False),
        Transaction(id="in_1742", account_id="sav_1742", booking_date=day, value_date=day, amount=750.0,
                    currency="EUR", counterparty_name="Own current", counterparty_iban="NL00PAIR0000017421",
                    description="From current", is_internal_transfer=False, is_manual_override=False),
    ])
    await db.commit()
    await match_internal_transfers(db)
    for leg_id in ("out_1742", "in_1742"):
        leg = await db.get(Transaction, leg_id)
        assert leg is not None and leg.is_internal_transfer
        leg.category_id = CAT_INTERNAL  # as the engine files a transfer after the pass
    await db.commit()
    paired = await db.get(Transaction, "out_1742")
    assert paired is not None and paired.matched_transfer_id == "in_1742"


async def test_a_row_whose_flag_alone_comes_down_is_asked(client: AsyncClient, db_session: AsyncSession) -> None:
    await _a_pair_the_matcher_made(db_session)

    response = await client.patch("/api/v1/transactions/out_1742", json={"is_internal_transfer": False})
    assert response.status_code == 200, response.text

    asked = {row_id for q in await questions.build_questions(db_session) for row_id in q["row_ids"]}
    assert "out_1742" in asked, "the reader said what it is not, not what it is: it is asked"
    assert "in_1742" in asked, "and its counter-booking, as before (#1586)"
    db_session.expire_all()
    row = await db_session.get(Transaction, "out_1742")
    assert row is not None
    assert row.category_id == CAT_UNCATEGORIZED and row.is_locked_by_user is False
    # The reader's "not a transfer" still holds: the next pass leaves the two apart.
    await match_internal_transfers(db_session)
    await db_session.commit()
    db_session.expire_all()
    row = await db_session.get(Transaction, "out_1742")
    assert row is not None and row.matched_transfer_id is None and row.is_internal_transfer is False


# ── 3. from pending to booked ─────────────────────────────────────────────────────────────────────


async def test_a_booking_filed_by_hand_keeps_its_marks_when_the_pending_row_goes(
    db_session: AsyncSession,
) -> None:
    """A pending payment carries the transfer mark and the reader left it out of the totals. The
    booking arrives beside it and the reader files it by hand; at the next sync the bank drops the
    pending row and the booking replaces it. The booking keeps what the reader said of it."""
    uid, iban = "acc-1742-pending", "NL01TEST0017420001"
    shop = ("2026-05-20", "-9.99", "Webshop Noord", None)
    await _sync(db_session, uid, iban, [_eb("p-1742", shop, status="PDNG")])
    await _sync(db_session, uid, iban, [_eb("b-1742", shop, day="2026-05-21"), _eb("p-1742", shop, status="PDNG")])
    rows = {row.id: row for row in await _rows(db_session, uid)}
    pending, booked = rows["p-1742"], rows["b-1742"]
    pending.is_internal_transfer = True
    pending.excluded_from_reports = True
    booked.category_id = "cat_shopping"
    booked.is_manual_override = True
    booked.is_locked_by_user = True
    await db_session.commit()

    await _sync(db_session, uid, iban, [_eb("b-1742", shop, day="2026-05-21")])

    rows = {row.id: row for row in await _rows(db_session, uid)}
    assert rows["p-1742"].duplicate_of_id == "b-1742", "the booking replaced the pending row"
    assert rows["b-1742"].is_internal_transfer is False, "the reader filed the booking: no transfer mark"
    assert rows["b-1742"].excluded_from_reports is False
    assert rows["b-1742"].category_id == "cat_shopping"


async def test_a_booking_nobody_filed_still_takes_both_marks(db_session: AsyncSession) -> None:
    """The hand-over itself stays (#1566): a booking the reader never touched takes the marks."""
    uid, iban = "acc-1742-untouched", "NL01TEST0017420002"
    shop = ("2026-05-20", "-9.99", "Webshop Noord", None)
    await _sync(db_session, uid, iban, [_eb("p-1742b", shop, status="PDNG")])
    await _sync(db_session, uid, iban, [_eb("b-1742b", shop, day="2026-05-21"), _eb("p-1742b", shop, status="PDNG")])
    pending = {row.id: row for row in await _rows(db_session, uid)}["p-1742b"]
    pending.is_internal_transfer = True
    pending.excluded_from_reports = True
    await db_session.commit()

    await _sync(db_session, uid, iban, [_eb("b-1742b", shop, day="2026-05-21")])

    booked = {row.id: row for row in await _rows(db_session, uid)}["b-1742b"]
    assert booked.is_internal_transfer is True and booked.excluded_from_reports is True


async def test_a_booking_filed_by_hand_as_no_transfer_takes_no_move_either(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The move goes with the mark (#1566, #1609). A pending transfer of 500 moved a hand-kept pot
    from 1000 to 1500; its booking, listed beside it, moved it again, and the reader filed the
    booking under shopping, which gave that move back. When the pending row goes, the booking keeps
    no transfer mark, so it takes no move over either: the pending row gives its move back, and the
    pot is where it was before the payment the reader says was no transfer."""
    db_session.add(_pot())
    await db_session.commit()
    await _sync_checking(db_session, _eb_to_pot("p-pot", TO_POT, status="PDNG"))
    await _sync_checking(
        db_session, _eb_to_pot("b-pot", TO_POT_BOOKED), _eb_to_pot("p-pot", TO_POT, status="PDNG")
    )
    filed = await client.patch("/api/v1/transactions/b-pot", json={"category_id": "cat_shopping"})
    assert filed.status_code == 200, filed.text
    assert await _pot_balance(db_session) == pytest.approx(1500.0)

    await _sync_checking(db_session, _eb_to_pot("b-pot", TO_POT_BOOKED))

    rows = await _all_rows(db_session)
    assert rows["p-pot"].duplicate_of_id == "b-pot"
    assert rows["b-pot"].is_internal_transfer is False
    assert rows["b-pot"].moved_manual_account_id is None, "no move on a row that is no transfer"
    assert rows["p-pot"].moved_manual_account_id is None
    assert await _pot_balance(db_session) == pytest.approx(1000.0)
