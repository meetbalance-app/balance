"""Saying a row is no transfer gives the hand-kept pot back what the transfer pass moved (#1609).

The one-sided pass reads a bank row that names a hand-kept account as a transfer to it, moves that
account (`balance -= amount`) and records which one in `moved_manual_account_id` (#1196). Hiding,
undoing and merging take the move back (#1340); the three PATCH paths that lower the flag did not.
Measured before the change: a pot at 1000 read 1200 after the pass, and still 1200 after
`{"is_internal_transfer": false}` and after filing the row under Groceries, while the row now
counted as spending as well. Read from the same code, not measured: after "back to automatic" the
next pass would move it a second time (1400), and a hidden row, given back when it was hidden,
would be put in again on restore although it is no transfer any more (1200). A balance the reader
stated after the transfer already holds the truth, so there the move is not taken back a second
time: only its record goes (#626, the anchor the pass itself moves from).
"""
from __future__ import annotations

from datetime import date, datetime

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from app.services.transfer_matcher import match_internal_transfers

pytestmark = pytest.mark.asyncio

IBAN_CHK = "NL00UNMCHK0000016091"
IBAN_POT = "NL00UNMPOT0000016092"
_D = date(2026, 5, 10)
_CREATED = datetime(2026, 1, 1, 12, 0)


async def _run_the_pass(db: AsyncSession) -> None:
    await match_internal_transfers(db, timeframe_days=2, adjust_manual_balances=True)
    await db.commit()


async def _matched(db: AsyncSession) -> None:
    """A pot at 1000, a bank row of 200 to its IBAN, and the pass over both."""
    db.add_all([
        Account(id="chk1609", iban=IBAN_CHK, name="Checking", balance=0.0, currency="EUR",
                is_active=True, is_manual=False, is_own_account=True, created_at=_CREATED),
        Account(id="pot1609", iban=IBAN_POT, name="Pot", balance=1000.0, currency="EUR",
                is_active=True, is_manual=True, is_own_account=True, created_at=_CREATED),
    ])
    await db.flush()
    db.add(Transaction(id="d1609", account_id="chk1609", booking_date=_D, value_date=_D,
                       amount=-200.0, currency="EUR", counterparty_iban=IBAN_POT,
                       counterparty_name="Pot"))
    await db.commit()
    await _run_the_pass(db)


async def _pot(db: AsyncSession) -> float:
    pot = await db.get(Account, "pot1609")
    assert pot is not None
    await db.refresh(pot)
    return pot.balance


async def _row(db: AsyncSession) -> Transaction:
    row = await db.get(Transaction, "d1609")
    assert row is not None
    await db.refresh(row)
    return row


async def _patch(client: AsyncClient, body: dict[str, object]) -> None:
    response = await client.patch("/api/v1/transactions/d1609", json=body)
    assert response.status_code == 200, response.text


async def test_the_pass_moved_the_pot(db_session: AsyncSession) -> None:
    await _matched(db_session)
    assert await _pot(db_session) == pytest.approx(1200.0)
    row = await _row(db_session)
    assert row.is_internal_transfer and row.moved_manual_account_id == "pot1609"


async def test_lowering_the_flag_gives_the_pot_its_amount_back(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _matched(db_session)
    listed = await client.get("/api/v1/accounts/pot1609/movements")
    assert listed.status_code == 200, listed.text
    assert [m["transaction_id"] for m in listed.json()] == ["d1609"], "the pot names the row"

    await _patch(client, {"is_internal_transfer": False})

    assert await _pot(db_session) == pytest.approx(1000.0), "as before the pass; it read 1200"
    row = await _row(db_session)
    assert row.is_internal_transfer is False
    assert row.moved_manual_account_id is None, "the move is taken back once, and its record goes"
    movements = await client.get("/api/v1/accounts/pot1609/movements")
    assert movements.status_code == 200, movements.text
    assert movements.json() == [], "the pot no longer names the row as what moved it"


async def test_filing_the_row_under_a_real_category_gives_it_back_too(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _matched(db_session)

    await _patch(client, {"category_id": "cat_groceries"})

    assert await _pot(db_session) == pytest.approx(1000.0)
    assert (await _row(db_session)).moved_manual_account_id is None


async def test_back_to_automatic_lets_the_pass_move_the_pot_once_not_twice(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _matched(db_session)
    # The reader confirms the transfer, which gives the row an override "back to automatic" undoes.
    await _patch(client, {"is_internal_transfer": True})
    assert await _pot(db_session) == pytest.approx(1200.0), "confirming the flag moves nothing"

    await _patch(client, {"reset_to_default": True})
    assert await _pot(db_session) == pytest.approx(1000.0), "the reset lowered the flag; was 1200"

    await _run_the_pass(db_session)

    assert await _pot(db_session) == pytest.approx(1200.0), "moved once more, not twice (1400)"
    assert (await _row(db_session)).moved_manual_account_id == "pot1609"


async def test_a_hidden_row_gives_nothing_back_twice_and_restores_nothing(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _matched(db_session)
    hidden = await client.post("/api/v1/transactions/d1609/hide")
    assert hidden.status_code == 200, hidden.text
    assert await _pot(db_session) == pytest.approx(1000.0), "hiding took the move back (#1340)"

    await _patch(client, {"is_internal_transfer": False})
    assert await _pot(db_session) == pytest.approx(1000.0), "not a second time"

    restored = await client.post(
        "/api/v1/transactions/duplicate-suspects/unmerge", json={"ids": ["d1609"]}
    )
    assert restored.status_code == 200, restored.text
    assert await _pot(db_session) == pytest.approx(1000.0), "no transfer, nothing to re-apply"


async def test_a_balance_stated_after_the_transfer_keeps_the_figure_the_reader_typed(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _matched(db_session)
    # The reader sees 1200, types the real 1000 dated after the transfer, then un-marks the row.
    restated = await client.patch(
        "/api/v1/accounts/pot1609", json={"balance": 1000.0, "balance_as_of": "2026-05-20"}
    )
    assert restated.status_code == 200, restated.text

    await _patch(client, {"is_internal_transfer": False})

    assert await _pot(db_session) == pytest.approx(1000.0), "the figure the reader typed, not 800"
    assert (await _row(db_session)).moved_manual_account_id is None, "only the record goes"


async def _dollars_matched(db: AsyncSession) -> None:
    """A linked dollar account pays 100 dollars into the euro pot at 1000; 0.80 EUR a dollar (the
    ECB's 1.25 dollars to the euro)."""
    db.add_all([
        Account(id="chk1609", iban=IBAN_CHK, name="Dollars", balance=0.0, currency="USD",
                is_active=True, is_manual=False, is_own_account=True, created_at=_CREATED),
        Account(id="pot1609", iban=IBAN_POT, name="Pot", balance=1000.0, currency="EUR",
                is_active=True, is_manual=True, is_own_account=True, created_at=_CREATED),
        ExchangeRate(currency="USD", rate=0.8, quote="1.25", source="ecb"),
    ])
    await db.flush()
    db.add(Transaction(id="d1609", account_id="chk1609", booking_date=_D, value_date=_D,
                       amount=-100.0, currency="USD", counterparty_iban=IBAN_POT,
                       counterparty_name="Pot"))
    await db.commit()
    await _run_the_pass(db)


async def test_a_transfer_in_another_currency_gives_back_what_it_moved(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """#1574 on this path: 100 dollars moved the euro pot by 80, so saying the row is no transfer
    gives back 80. The raw amount would leave the pot at 980."""
    await _dollars_matched(db_session)
    assert await _pot(db_session) == pytest.approx(1080.0)

    await _patch(client, {"is_internal_transfer": False})

    assert await _pot(db_session) == pytest.approx(1000.0), "as before the pass, not 980"
    assert (await _row(db_session)).moved_manual_account_id is None


async def test_with_no_rate_to_convert_it_back_the_move_keeps_its_record(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """A rate gone since the pass (#1574): nothing converts the row back, so the pot keeps the move
    and the row keeps its record of it, and the pot still lists what it holds. Only a move made
    before the pass kept its figure (#1743) is converted back, so this one kept none."""
    await _dollars_matched(db_session)
    rate = await db_session.get(ExchangeRate, "USD")
    assert rate is not None
    await db_session.delete(rate)
    row = await _row(db_session)
    row.moved_manual_minor_units = None
    await db_session.commit()

    await _patch(client, {"is_internal_transfer": False})

    assert await _pot(db_session) == pytest.approx(1080.0), "left alone, never moved by a guess"
    row = await _row(db_session)
    assert row.is_internal_transfer is False
    assert row.moved_manual_account_id == "pot1609", "the record of a move the pot still holds"
    listed = await client.get("/api/v1/accounts/pot1609/movements")
    assert listed.status_code == 200, listed.text
    assert [(m["transaction_id"], m["currency"]) for m in listed.json()] == [("d1609", "USD")]


async def test_a_kept_move_needs_no_rate_to_come_back(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The pass keeps the move it made on the row (#1743), so with the rate gone since, the pot
    still gets back exactly the 80 it got, and the record goes."""
    await _dollars_matched(db_session)
    rate = await db_session.get(ExchangeRate, "USD")
    assert rate is not None
    await db_session.delete(rate)
    await db_session.commit()

    await _patch(client, {"is_internal_transfer": False})

    assert await _pot(db_session) == pytest.approx(1000.0), "as before the pass"
    assert (await _row(db_session)).moved_manual_account_id is None
