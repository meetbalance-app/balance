"""Audit (finance, 13 Nov 2026): a pending rent the bank lists one day ahead is taken off Safe to spend twice.

#2005 takes every pending debit off the buffer, also one dated ahead (`same_booking.unbooked_debits`:
"a hold dated ahead is still unbooked", no upper date bound), because the recurring detector counts a
listed pending row as the bill's payment, so the bill leaves the list. But the detector reads rows only
up to today (#911, recurring_expenses.py:1220-1225, "A BOOKING DATED AHEAD IS NOT EVIDENCE YET"), so a
pending rent dated tomorrow is no payment to it: the bill stays in the list, and the same 1,000 goes
off as a pending debit AND as an upcoming bill. Same fixture as test_a_pending_debit_leaves_the_balance_at_once.py,
with the pending row dated a day ahead of today instead of a day before.
"""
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

ACCOUNT = "acc_au_pend"


def _row(tid: str, amount: float, day: date, *, status: str) -> Transaction:
    """A row as the sync writes it: no `imp_`/`manual_` prefix, the bank's status on its payload."""
    return Transaction(id=tid, account_id=ACCOUNT, booking_date=day, value_date=day, amount=amount,
                       currency="EUR", counterparty_name="Woonstichting Oost", description="Woonstichting Oost",
                       is_internal_transfer=False, raw_payload={"status": status})


@pytest.mark.parametrize("pending_day", [date(2026, 8, 3), date(2026, 8, 4)], ids=["dated-today", "dated-tomorrow"])
async def test_a_pending_rent_goes_off_once_whatever_day_the_bank_dates_it(
    client: AsyncClient, db_session: AsyncSession, pending_day: date
) -> None:
    """Rent of 1,000 on the 4th for three months; this month's listed pending on a booked 2,000.
    Today is 3 August: Safe to spend is 1,000 whether the bank dates the pending rent today or tomorrow, the bill's own day."""
    with time_machine.travel(datetime(2026, 8, 3, 12, 0, tzinfo=ZoneInfo("Europe/Amsterdam")), tick=False):
        db_session.add(Account(id=ACCOUNT, iban="NL20PEND0000AUDIT1", name="Current", balance=2000.0,
                               currency="EUR", is_active=True, is_manual=False, is_own_account=True,
                               manual_account_kind="checking", balance_source="provider"))
        await db_session.flush()
        db_session.add_all([
            *(_row(f"eb_au_rent_{m}", -1000.0, date(2026, m, 4), status="BOOK") for m in (5, 6, 7)),
            _row("eb_au_rent_8", -1000.0, pending_day, status="PDNG"),
        ])
        await db_session.commit()
        invalidate_recurring_cache()
        card = (await client.get("/api/v1/dashboard/safe-to-spend")).json()
        forecast = (await client.get("/api/v1/dashboard/forecast")).json()

    # The forecast's balance starts from the same buffer and sets the same bills against it, while
    # its expenses still hold the month's rent once (#2826, APP-7).
    assert (forecast["current_balance"], forecast["projected_balance"]) == (1000.0, 1000.0), forecast
    assert forecast["projected_expenses"] == 1000.0, forecast
    assert card["buffer"] == 1000.0, card["buffer_trace"]
    assert (card["upcoming_bills"], card["safe_to_spend"]) == (0.0, 1000.0), (
        f"pending rent dated {pending_day}: buffer {card['buffer']} (pending taken off), bills "
        f"{card['upcoming_bills']} {[(b['label'], b['expected_date']) for b in card['bills']]}, "
        f"safe to spend {card['safe_to_spend']}"
    )


async def test_a_bill_typed_ahead_on_a_hand_kept_account_stays_set_aside(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The same rent kept on a hand-kept current account: the reader types this month's rent a day ahead
    (`POST /transactions/manual`), which moves the account's balance at once (docs line 1283). Its bill
    stays set aside until it books (review of #2826, APP-7): a balance the reader restates afterwards no
    longer holds the row, and nothing records which came first, so the card errs low, never high."""
    with time_machine.travel(datetime(2026, 8, 3, 12, 0, tzinfo=ZoneInfo("Europe/Amsterdam")), tick=False):
        db_session.add(Account(id="acc_au_hand", iban="NL00HAND0000AUDIT1", name="Cash book", balance=3000.0,
                               currency="EUR", is_active=True, is_manual=True, is_own_account=True,
                               manual_account_kind="checking", balance_source="user"))
        await db_session.flush()
        db_session.add_all([
            Transaction(id=f"manual_au_rent_{m}", account_id="acc_au_hand", booking_date=date(2026, m, 4),
                        value_date=date(2026, m, 4), amount=-1000.0, currency="EUR",
                        counterparty_name="Woonstichting Oost", description="Woonstichting Oost",
                        is_internal_transfer=False)
            for m in (5, 6, 7)
        ])
        await db_session.commit()
        invalidate_recurring_cache()
        typed = await client.post("/api/v1/transactions/manual", json={
            "account_id": "acc_au_hand", "booking_date": "2026-08-04", "amount": -1000.0,
            "description": "Woonstichting Oost", "counterparty_name": "Woonstichting Oost",
        })
        assert typed.status_code in (200, 201), typed.text
        invalidate_recurring_cache()
        card = (await client.get("/api/v1/dashboard/safe-to-spend")).json()

    assert card["buffer"] == 2000.0, card["buffer_trace"]
    assert (card["upcoming_bills"], card["safe_to_spend"]) == (1000.0, 1000.0), (
        f"rent typed for tomorrow: buffer {card['buffer']} (already lowered), bills {card['upcoming_bills']} "
        f"{[(b['label'], b['expected_date']) for b in card['bills']]}, safe to spend {card['safe_to_spend']}"
    )


@pytest.mark.asyncio
async def test_a_balance_restated_after_a_rent_typed_ahead_keeps_the_rent_set_aside(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The reader types tomorrow's rent (balance 3,000 -> 2,000), then restates the balance to the 3,000
    the bank's app shows, the rent not yet gone (review of #2826, APP-7). Truth: 3,000 on the account and
    1,000 still to leave, so Safe to spend is 2,000 and the forecast projects 2,000. Read as paid ahead,
    the typed row took the bill off a balance that no longer held it: 3,000 on both."""
    with time_machine.travel(datetime(2026, 8, 3, 12, 0, tzinfo=ZoneInfo("Europe/Amsterdam")), tick=False):
        db_session.add(Account(id="acc_au_restated", iban="NL20HAND0000AUDIT2", name="Cash book", balance=3000.0,
                               currency="EUR", is_active=True, is_manual=True, is_own_account=True,
                               manual_account_kind="checking", balance_source="user"))
        await db_session.flush()
        db_session.add_all([
            Transaction(id=f"manual_au_restated_{m}", account_id="acc_au_restated", booking_date=date(2026, m, 4),
                        value_date=date(2026, m, 4), amount=-1000.0, currency="EUR",
                        counterparty_name="Woonstichting Oost", description="Woonstichting Oost",
                        is_internal_transfer=False)
            for m in (5, 6, 7)
        ])
        await db_session.commit()
        typed = await client.post("/api/v1/transactions/manual", json={
            "account_id": "acc_au_restated", "booking_date": "2026-08-04", "amount": -1000.0,
            "description": "Woonstichting Oost", "counterparty_name": "Woonstichting Oost",
        })
        assert typed.status_code in (200, 201), typed.text
        restated = await client.patch("/api/v1/accounts/acc_au_restated", json={"balance": 3000.0})
        assert restated.status_code == 200, restated.text
        invalidate_recurring_cache()
        card = (await client.get("/api/v1/dashboard/safe-to-spend")).json()
        forecast = (await client.get("/api/v1/dashboard/forecast")).json()

    assert (card["buffer"], card["upcoming_bills"], card["safe_to_spend"]) == (3000.0, 1000.0, 2000.0), (
        f"restated to 3000 after typing tomorrow's rent: buffer {card['buffer']}, bills {card['upcoming_bills']}, "
        f"safe to spend {card['safe_to_spend']}"
    )
    assert forecast["projected_balance"] == 2000.0, forecast


# A debit dated ahead pays the ONE bill day it lies beside, and only when it has already left the
# balance (review of #2826, APP-7): it never moves the bill's next day or its last payment.
_NOW = datetime(2026, 8, 3, 12, 0, tzinfo=ZoneInfo("Europe/Amsterdam"))


def _hand(acc: str, balance: float, kind: str = "checking") -> Account:
    return Account(id=acc, iban=f"NL20HAND{sum(map(ord, acc)):010d}", name=acc, balance=balance,
                   currency="EUR", is_active=True, is_manual=True, is_own_account=True,
                   manual_account_kind=kind, balance_source="user")


def _tx(
    tid: str, acc: str, day: date, amount: float, name: str = "Woonstichting Oost", payload: dict | None = None
) -> Transaction:
    return Transaction(id=tid, account_id=acc, booking_date=day, value_date=day, amount=amount,
                       currency="EUR", counterparty_name=name, description=name,
                       is_internal_transfer=False, raw_payload=payload)


async def _read(client: AsyncClient) -> tuple[dict, dict]:
    invalidate_recurring_cache()
    card = (await client.get("/api/v1/dashboard/safe-to-spend")).json()
    fc = (await client.get("/api/v1/dashboard/forecast")).json()
    return card, fc


async def test_an_imported_row_dated_ahead_on_a_hand_kept_account_pays_no_bill(client: AsyncClient, db_session: AsyncSession) -> None:
    """A statement row imported onto a hand-kept account moves no balance (docs: 'A statement row
    imported onto a hand-kept account moves no balance'). Dated ahead, it must not pay the bill."""
    with time_machine.travel(_NOW, tick=False):
        db_session.add(_hand("acc_h_imp", 2000.0))
        await db_session.flush()
        db_session.add_all([_tx(f"imp_r_{m}", "acc_h_imp", date(2026, m, 4), -1000.0) for m in (5, 6, 7)])
        db_session.add(_tx("imp_r_8", "acc_h_imp", date(2026, 8, 4), -1000.0))
        await db_session.commit()
        card, fc = await _read(client)
    assert card["buffer"] == 2000.0
    assert card["upcoming_bills"] == 1000.0, card["bills"]


async def test_a_weekly_payment_typed_weeks_ahead_pays_no_other_week(client: AsyncClient, db_session: AsyncSession) -> None:
    """Weekly 50 every Monday on a hand-kept account; today Mon 3 Aug (paid). The reader types
    the 24 Aug payment ahead: 10, 17 and 31 Aug are still owed, not only 31 Aug (50). A row typed
    ahead pays no bill day at all (review of #2826, APP-7), so its own week stays too: 200."""
    with time_machine.travel(_NOW, tick=False):
        db_session.add(_hand("acc_h_wk", 1000.0))
        await db_session.flush()
        d = date(2026, 6, 1)
        i = 0
        while d <= date(2026, 8, 3):
            db_session.add(_tx(f"manual_wk_{i}", "acc_h_wk", d, -50.0, name="Schoonmaak Jansen"))
            d += timedelta(days=7)
            i += 1
        await db_session.commit()
        invalidate_recurring_cache()
        before, _ = await _read(client)
        typed = await client.post("/api/v1/transactions/manual", json={
            "account_id": "acc_h_wk", "booking_date": "2026-08-24", "amount": -50.0,
            "description": "Schoonmaak Jansen", "counterparty_name": "Schoonmaak Jansen"})
        assert typed.status_code in (200, 201), typed.text
        card, fc = await _read(client)
    assert card["upcoming_bills"] == 200.0


async def test_next_months_rent_typed_ahead_pays_no_bill_of_this_month(client: AsyncClient, db_session: AsyncSession) -> None:
    """Rent of 1000 on the 4th on a hand-kept account; today 3 Aug; the reader types September's
    rent ahead (4 Sep) but not August's. August's 1000 is still owed."""
    with time_machine.travel(_NOW, tick=False):
        db_session.add(_hand("acc_h_nm", 3000.0))
        await db_session.flush()
        db_session.add_all([_tx(f"manual_nm_{m}", "acc_h_nm", date(2026, m, 4), -1000.0) for m in (5, 6, 7)])
        await db_session.commit()
        typed = await client.post("/api/v1/transactions/manual", json={
            "account_id": "acc_h_nm", "booking_date": "2026-09-04", "amount": -1000.0,
            "description": "Woonstichting Oost", "counterparty_name": "Woonstichting Oost"})
        assert typed.status_code in (200, 201), typed.text
        card, fc = await _read(client)
    assert card["upcoming_bills"] == 1000.0, card["bills"]


async def test_a_pending_row_dated_ahead_whose_booking_is_here_pays_once(client: AsyncClient, db_session: AsyncSession) -> None:
    """Synced: rent booked today (3 Aug), the pending row dated 4 Aug still listed. The buffer keeps
    the pending row in (its booking is here); the bill is paid once. Safe to spend 1000."""
    with time_machine.travel(_NOW, tick=False):
        db_session.add(Account(id="acc_s", iban="NL20SYNC0000REV7B1", name="Current", balance=1000.0,
                               currency="EUR", is_active=True, is_manual=False, is_own_account=True,
                               manual_account_kind="checking", balance_source="provider"))
        await db_session.flush()
        db_session.add_all([_tx(f"eb_r_{m}", "acc_s", date(2026, m, 4), -1000.0, payload={"status": "BOOK"}) for m in (5, 6, 7)])
        db_session.add(_tx("eb_r_8b", "acc_s", date(2026, 8, 3), -1000.0, payload={"status": "BOOK"}))
        db_session.add(_tx("eb_r_8p", "acc_s", date(2026, 8, 4), -1000.0, payload={"status": "PDNG"}))
        await db_session.commit()
        card, fc = await _read(client)
    assert (card["buffer"], card["upcoming_bills"]) == (1000.0, 0.0)


async def test_a_weekly_payment_pending_two_weeks_ahead_pays_its_own_week_only(client: AsyncClient, db_session: AsyncSession) -> None:
    """Synced weekly 50 on Mondays; today Mon 3 Aug booked; the bank lists 17 Aug pending (not 10 Aug).
    10, 24 and 31 Aug are still owed."""
    with time_machine.travel(_NOW, tick=False):
        db_session.add(Account(id="acc_s2", iban="NL20SYNC0000REV7B2", name="Current", balance=1000.0,
                               currency="EUR", is_active=True, is_manual=False, is_own_account=True,
                               manual_account_kind="checking", balance_source="provider"))
        await db_session.flush()
        d = date(2026, 6, 1)
        i = 0
        while d <= date(2026, 8, 3):
            db_session.add(_tx(f"eb_wk_{i}", "acc_s2", d, -50.0, name="Schoonmaak Jansen", payload={"status": "BOOK"}))
            d += timedelta(days=7)
            i += 1
        db_session.add(_tx("eb_wk_p", "acc_s2", date(2026, 8, 17), -50.0, name="Schoonmaak Jansen", payload={"status": "PDNG"}))
        await db_session.commit()
        card, fc = await _read(client)
    assert card["upcoming_bills"] == 150.0


async def test_a_rent_typed_a_year_ahead_pays_no_bill_of_this_month(client: AsyncClient, db_session: AsyncSession) -> None:
    with time_machine.travel(_NOW, tick=False):
        db_session.add(_hand("acc_h_yr", 3000.0))
        await db_session.flush()
        db_session.add_all([_tx(f"manual_yr_{m}", "acc_h_yr", date(2026, m, 4), -1000.0) for m in (5, 6, 7)])
        await db_session.commit()
        typed = await client.post("/api/v1/transactions/manual", json={
            "account_id": "acc_h_yr", "booking_date": "2027-08-04", "amount": -1000.0,
            "description": "Woonstichting Oost", "counterparty_name": "Woonstichting Oost"})
        assert typed.status_code in (200, 201), typed.text
        card, fc = await _read(client)
    assert card["upcoming_bills"] == 1000.0, card["bills"]
