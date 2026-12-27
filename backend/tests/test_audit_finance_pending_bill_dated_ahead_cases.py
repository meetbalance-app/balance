"""What a debit dated ahead may NOT pay (#2826, APP-7, the second review): another amount, a row the
buffer never took off (on savings, an inactive or a hidden account, a pending row whose booking is
already here), a refused row. In each, Safe to spend set the bill aside before the fix and must
still."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.services.recurring_expenses import invalidate_recurring_cache

pytestmark = pytest.mark.asyncio
NOW = datetime(2026, 8, 3, 12, 0, tzinfo=ZoneInfo("Europe/Amsterdam"))
RENT = "Woonstichting Oost"


def _acc(acc, balance, kind="checking", manual=False, **kw):
    return Account(id=acc, iban=f"NL20SYNC{sum(map(ord, acc)):010d}", name=acc, balance=balance,
                   currency="EUR", is_active=kw.pop("is_active", True), is_manual=manual, is_own_account=True,
                   manual_account_kind=kind, balance_source="user" if manual else "provider", **kw)


def _tx(tid, acc, day, amount, name=RENT, status="BOOK"):
    return Transaction(id=tid, account_id=acc, booking_date=day, value_date=day, amount=amount,
                       currency="EUR", counterparty_name=name, description=name,
                       is_internal_transfer=False, raw_payload=None if status is None else {"status": status})


async def _read(client):
    invalidate_recurring_cache()
    card = (await client.get("/api/v1/dashboard/safe-to-spend")).json()
    fc = (await client.get("/api/v1/dashboard/forecast")).json()
    return card, fc


async def _rent(db, acc="acc_c", balance=2000.0, **kw):
    db.add(_acc(acc, balance, **kw))
    await db.flush()
    db.add_all([_tx(f"eb_{acc}_{m}", acc, date(2026, m, 4), -1000.0) for m in (5, 6, 7)])


async def test_a_one_off_pending_to_the_landlord_leaves_the_rent_due(client: AsyncClient, db_session: AsyncSession) -> None:
    """Pending -30 to the landlord dated 4 Aug (a key, a repair). Buffer 1970; rent still owed: STS 970."""
    with time_machine.travel(NOW, tick=False):
        await _rent(db_session)
        db_session.add(_tx("eb_oneoff", "acc_c", date(2026, 8, 4), -30.0, status="PDNG"))
        await db_session.commit()
        card, fc = await _read(client)
    assert card["buffer"] == 1970.0
    assert card["safe_to_spend"] == 970.0, card["bills"]


async def test_a_one_off_typed_ahead_to_the_landlord_leaves_the_rent_due(client: AsyncClient, db_session: AsyncSession) -> None:
    with time_machine.travel(NOW, tick=False):
        db_session.add(_acc("acc_h", 3000.0, manual=True))
        await db_session.flush()
        db_session.add_all([_tx(f"manual_h_{m}", "acc_h", date(2026, m, 4), -1000.0, status=None) for m in (5, 6, 7)])
        await db_session.commit()
        r = await client.post("/api/v1/transactions/manual", json={
            "account_id": "acc_h", "booking_date": "2026-08-06", "amount": -30.0,
            "description": RENT, "counterparty_name": RENT})
        assert r.status_code in (200, 201), r.text
        card, fc = await _read(client)
    assert card["safe_to_spend"] == card["buffer"] - 1000.0, card["bills"]


async def test_a_pending_on_savings_leaves_the_current_accounts_rent_due(client: AsyncClient, db_session: AsyncSession) -> None:
    with time_machine.travel(NOW, tick=False):
        await _rent(db_session)
        db_session.add(_acc("acc_sav", 5000.0, kind="savings"))
        await db_session.flush()
        db_session.add(_tx("eb_sav_p", "acc_sav", date(2026, 8, 4), -1000.0, status="PDNG"))
        await db_session.commit()
        card, fc = await _read(client)
    assert card["buffer"] == 2000.0
    assert card["safe_to_spend"] == 1000.0, card["bills"]


async def test_a_pending_on_an_inactive_account_leaves_the_rent_due(client: AsyncClient, db_session: AsyncSession) -> None:
    with time_machine.travel(NOW, tick=False):
        await _rent(db_session)
        db_session.add(_acc("acc_old", 500.0, is_active=False))
        await db_session.flush()
        db_session.add(_tx("eb_old_p", "acc_old", date(2026, 8, 4), -1000.0, status="PDNG"))
        await db_session.commit()
        card, fc = await _read(client)
    assert card["buffer"] == 2000.0
    assert card["safe_to_spend"] == 1000.0, card["bills"]


async def test_a_pending_on_a_hidden_account_leaves_the_rent_due(client: AsyncClient, db_session: AsyncSession) -> None:
    with time_machine.travel(NOW, tick=False):
        await _rent(db_session)
        db_session.add(_acc("acc_hid", 500.0, hidden_by_user=True))
        await db_session.flush()
        db_session.add(_tx("eb_hid_p", "acc_hid", date(2026, 8, 4), -1000.0, status="PDNG"))
        await db_session.commit()
        card, fc = await _read(client)
    assert card["buffer"] == 2000.0
    assert card["safe_to_spend"] == 1000.0, card["bills"]


async def test_a_pending_row_whose_booking_is_here_leaves_next_week_due(client: AsyncClient, db_session: AsyncSession) -> None:
    """Weekly 50 Mondays, booked today; its pending row dated 5 Aug still listed (booking is here, so
    the buffer keeps it in). 10, 17, 24, 31 Aug still owed: 200."""
    with time_machine.travel(NOW, tick=False):
        db_session.add(_acc("acc_w", 1000.0))
        await db_session.flush()
        d, i = date(2026, 6, 1), 0
        while d <= date(2026, 8, 3):
            db_session.add(_tx(f"eb_w_{i}", "acc_w", d, -50.0, name="Schoonmaak Jansen"))
            d += timedelta(days=7)
            i += 1
        db_session.add(_tx("eb_w_p", "acc_w", date(2026, 8, 5), -50.0, name="Schoonmaak Jansen", status="PDNG"))
        await db_session.commit()
        card, fc = await _read(client)
    assert card["buffer"] == 1000.0
    assert card["upcoming_bills"] == 200.0, card["bills"]


async def test_a_refused_row_dated_ahead_pays_no_bill(client: AsyncClient, db_session: AsyncSession) -> None:
    with time_machine.travel(NOW, tick=False):
        await _rent(db_session)
        db_session.add(_tx("eb_rj", "acc_c", date(2026, 8, 4), -1000.0, status="RJCT"))
        await db_session.commit()
        card, fc = await _read(client)
    assert card["safe_to_spend"] == card["buffer"] - 1000.0


async def test_two_pending_rows_for_one_rent_pay_it_once(client: AsyncClient, db_session: AsyncSession) -> None:
    with time_machine.travel(NOW, tick=False):
        await _rent(db_session, balance=3000.0)
        db_session.add(_tx("eb_p1", "acc_c", date(2026, 8, 4), -1000.0, status="PDNG"))
        db_session.add(_tx("eb_p2", "acc_c", date(2026, 8, 5), -1000.0, status="PDNG"))
        await db_session.commit()
        card, fc = await _read(client)
    assert card["safe_to_spend"] == card["buffer"] - card["upcoming_bills"]


async def test_a_late_rent_listed_pending_pays_the_overdue_day(client: AsyncClient, db_session: AsyncSession) -> None:
    """Rent on the 1st, unbooked by 3 Aug (owed, #1608); the bank lists its pending dated 4 Aug."""
    with time_machine.travel(NOW, tick=False):
        db_session.add(_acc("acc_o", 2000.0))
        await db_session.flush()
        db_session.add_all([_tx(f"eb_o_{m}", "acc_o", date(2026, m, 1), -1000.0) for m in (5, 6, 7)])
        db_session.add(_tx("eb_o_p", "acc_o", date(2026, 8, 4), -1000.0, status="PDNG"))
        await db_session.commit()
        card, fc = await _read(client)
    assert (card["buffer"], card["safe_to_spend"]) == (1000.0, 1000.0), card["bills"]


async def test_a_pending_row_between_two_bill_days_pays_the_one_of_its_amount(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """One payee, two monthly charges: 115 on the 10th and 100 on the 12th. A pending 100 dated the
    11th is the 12th's charge listed a day early (review of #2826, APP-7): both days are one day off,
    and the tie went to the earlier day, so the 115 came off and 100 stayed, 15 high. The day of the
    pending row's own amount comes off: 115 is still owed."""
    with time_machine.travel(NOW, tick=False):
        db_session.add(_acc("acc_c", 2000.0))
        await db_session.flush()
        db_session.add_all([
            *(_tx(f"eb_a_{m}", "acc_c", date(2026, m, 10), -115.0, name="Telco Plus") for m in (4, 5, 6, 7)),
            *(_tx(f"eb_b_{m}", "acc_c", date(2026, m, 12), -100.0, name="Telco Plus") for m in (4, 5, 6, 7)),
            _tx("eb_p", "acc_c", date(2026, 8, 11), -100.0, name="Telco Plus", status="PDNG"),
        ])
        await db_session.commit()
        card, _fc = await _read(client)
    assert card["upcoming_bills"] == 115.0, [(b["amount"], b["expected_date"]) for b in card["bills"]]
