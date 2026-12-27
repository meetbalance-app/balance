"""Audit 13 (functional): the balance check of a linked account reads a partial history as missing rows.

A bank link (PSD2) brings the last months of an account, never its whole life: the balance the bank
reports is the opening balance before the first synced row plus every row since. `GET
/accounts/{id}/reconcile` compares that balance with the sum of the rows alone, so an account with
NOTHING missing shows its whole opening balance as a difference, and the account card says
"Difference indicates missing transactions". `POST` then writes that partial sum over the bank's own
balance. The app holds the anchor that would make the check right: the balance snapshot of the first
synced day.
"""
from __future__ import annotations

from datetime import date, datetime

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.account_balance_snapshot import AccountBalanceSnapshot
from app.models.transaction import Transaction


async def _linked_account_with_ninety_days(db: AsyncSession) -> None:
    db.add(Account(
        id="acc_psd2", iban="NL91ABNA0417164300", name="Current account", balance=5000.00,
        currency="EUR", is_active=True, is_manual=False,
    ))
    # The first sync's day: the bank said 5,312.40, and every row since came in with the link.
    db.add(AccountBalanceSnapshot(account_id="acc_psd2", snapshot_date=date(2026, 8, 15), balance=5312.40))
    for i, (day, amount) in enumerate([
        (date(2026, 8, 20), -1250.00),   # rent
        (date(2026, 9, 25), 2400.00),    # salary
        (date(2026, 10, 3), -1462.40),   # card bill
    ]):
        db.add(Transaction(
            id=f"psd2_{i}", account_id="acc_psd2", booking_date=day, value_date=day, amount=amount,
            currency="EUR", description="row", is_manual_override=False, is_internal_transfer=False,
        ))
    await db.flush()


async def test_an_account_with_nothing_missing_shows_no_difference(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _linked_account_with_ninety_days(db_session)

    check = (await client.get("/api/v1/accounts/acc_psd2/reconcile")).json()

    assert check["difference"] == 0, (
        f"the card shows a difference of {check['difference']} ('missing transactions') on an account where "
        f"nothing is missing: 5312.40 on the first synced day + {check['derived_balance']} since = 5000.00"
    )


async def test_applying_the_check_never_writes_a_partial_sum_over_the_banks_balance(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _linked_account_with_ninety_days(db_session)

    applied = await client.post("/api/v1/accounts/acc_psd2/reconcile")

    assert applied.json()["balance"] == 5000.00, (
        f"the bank's balance 5000.00 was overwritten with {applied.json()['balance']}, the sum of ninety days of rows"
    )


async def test_a_row_missing_since_the_first_snapshot_still_shows(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _linked_account_with_ninety_days(db_session)
    # The bank booked 40.00 more that never reached Balance: its balance is 4960.00.
    account = await db_session.get(Account, "acc_psd2")
    assert account is not None
    account.balance = 4960.00
    await db_session.flush()

    check = (await client.get("/api/v1/accounts/acc_psd2/reconcile")).json()

    assert float(check["difference"]) == -40.0, check
    assert check["transaction_count"] == 3, "the rows after the first snapshot"


async def test_a_hand_kept_account_still_adds_up_every_row(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    db_session.add(Account(id="acc_cash", iban="MANUAL-CASH-A13", name="Cash", balance=30.0, currency="EUR",
                           is_active=True, is_manual=True))
    db_session.add(AccountBalanceSnapshot(account_id="acc_cash", snapshot_date=date(2026, 8, 15), balance=999.0))
    db_session.add(Transaction(
        id="manual_cash_1", account_id="acc_cash", booking_date=date(2026, 8, 1), value_date=date(2026, 8, 1),
        amount=30.0, currency="EUR", description="row", is_manual_override=False, is_internal_transfer=False,
    ))
    await db_session.flush()

    check = (await client.get("/api/v1/accounts/acc_cash/reconcile")).json()

    assert float(check["derived_balance"]) == 30.0 and float(check["difference"]) == 0.0, check


async def _linked_account(db: AsyncSession, *, balance: float) -> None:
    db.add(Account(
        id="acc_live", iban="NL02ABNA0123456789", name="Current account", balance=balance,
        currency="EUR", is_active=True, is_manual=False,
    ))


def _row(row_id: str, day: date, amount: float, created: datetime) -> Transaction:
    return Transaction(
        id=row_id, account_id="acc_live", booking_date=day, value_date=day, amount=amount, currency="EUR",
        description="row", is_manual_override=False, is_internal_transfer=False, created_at=created,
    )


async def test_a_row_booked_on_a_live_first_day_after_its_last_sync_is_not_missing(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    # The first snapshot was written ON its own day (no older day could be reconstructed): the
    # balance at that day's last sync, 975.00, with the 10.00 synced that morning in it. The bank
    # booked 25.00 more that evening, dated that day, and the next morning's sync brought it in.
    await _linked_account(db_session, balance=1000.00)
    db_session.add(AccountBalanceSnapshot(
        account_id="acc_live", snapshot_date=date(2026, 8, 15), balance=975.00,
        created_at=datetime(2026, 8, 15, 6, 0),
    ))
    db_session.add(_row("live_morning", date(2026, 8, 15), 10.00, datetime(2026, 8, 15, 6, 0)))
    # Fetched at 00:30 on the 16th in Amsterdam, which is still the 15th in UTC (22:30): the day
    # is the installation's local day, not the stored timestamp's UTC date.
    db_session.add(_row("live_evening", date(2026, 8, 15), 25.00, datetime(2026, 8, 15, 22, 30)))
    await db_session.flush()

    check = (await client.get("/api/v1/accounts/acc_live/reconcile")).json()

    assert float(check["difference"]) == 0.0, (
        f"the evening's 25.00 is in Balance and in the bank's 1000.00, yet the check reports "
        f"{check['difference']} missing: it fell outside the first day's snapshot and outside the rows after it"
    )
    assert check["transaction_count"] == 1, "only the row the first snapshot did not hold"


async def test_a_reconstructed_first_day_holds_its_own_rows_whenever_they_were_fetched(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    # A first day reconstructed after it ended already holds every row booked on it; a refetch
    # that writes those rows again later must not count them a second time.
    await _linked_account(db_session, balance=1000.00)
    db_session.add(AccountBalanceSnapshot(
        account_id="acc_live", snapshot_date=date(2026, 8, 15), balance=1000.00,
        created_at=datetime(2026, 11, 13, 6, 0),
    ))
    db_session.add(_row("refetched", date(2026, 8, 15), 25.00, datetime(2026, 11, 14, 6, 0)))
    await db_session.flush()

    check = (await client.get("/api/v1/accounts/acc_live/reconcile")).json()

    assert float(check["difference"]) == 0.0 and check["transaction_count"] == 0, check
