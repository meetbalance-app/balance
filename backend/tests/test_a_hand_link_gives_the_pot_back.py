"""Linking two rows as one transfer gives a hand-kept pot back what the one-sided pass moved (#2273).

The one-sided pass reads a bank row that names a hand-kept account as a transfer to it and moves
that account by the row (`moved_manual_account_id`, #1196). When the reader then links the row to
its real other leg on another account (`POST /transactions/{id}/transfer-partner`, #1075), the
other leg holds the money, so the pot's move has to go: it used to stay, and the 200 counted twice,
once in the pot and once in the savings account the credit landed on. The link is the reader's only
repair here, because the matcher's pair pass never reads a row already marked as a transfer. Only
when the other leg holds the money itself, though: a statement row imported onto a hand-kept
account moves no balance, so there the pass's move is the one place the money arrived, and it stays.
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

IBAN_CHK = "NL00HLKCHK0000022731"
IBAN_POT = "NL00HLKPOT0000022732"
IBAN_SAV = "NL00HLKSAV0000022733"
_D = date(2026, 5, 10)
_CREATED = datetime(2026, 1, 1, 12, 0)


async def _matched(db: AsyncSession, *, currency: str = "EUR", amount: float = 200.0) -> None:
    """A pot at 1000, a bank row out of Checking to the pot's IBAN, the pass over it, and the
    credit of the same amount on a synced savings account: the leg the money really reached."""
    db.add_all([
        Account(id="chk2273", iban=IBAN_CHK, name="Checking", balance=0.0, currency=currency,
                is_active=True, is_manual=False, is_own_account=True, created_at=_CREATED),
        Account(id="pot2273", iban=IBAN_POT, name="Pot", balance=1000.0, currency="EUR",
                is_active=True, is_manual=True, is_own_account=True, created_at=_CREATED),
        Account(id="sav2273", iban=IBAN_SAV, name="Savings", balance=amount, currency=currency,
                is_active=True, is_manual=False, is_own_account=True, created_at=_CREATED),
    ])
    if currency == "USD":
        db.add(ExchangeRate(currency="USD", rate=0.8, quote="1.25", source="ecb"))
    await db.flush()
    db.add(Transaction(id="out2273", account_id="chk2273", booking_date=_D, value_date=_D,
                       amount=-amount, currency=currency, counterparty_iban=IBAN_POT,
                       counterparty_name="Pot"))
    await db.commit()
    await match_internal_transfers(db, timeframe_days=2, adjust_manual_balances=True)
    await db.commit()
    # The credit arrives later, past the pair pass's window and naming no own account.
    db.add(Transaction(id="in2273", account_id="sav2273", booking_date=date(2026, 5, 16),
                       value_date=date(2026, 5, 16), amount=amount, currency=currency,
                       counterparty_name="Someone", description="Deposit"))
    await db.commit()


async def _pot(db: AsyncSession) -> float:
    pot = await db.get(Account, "pot2273")
    assert pot is not None
    await db.refresh(pot)
    return pot.balance


async def _row(db: AsyncSession, row_id: str) -> Transaction:
    row = await db.get(Transaction, row_id)
    assert row is not None
    await db.refresh(row)
    return row


async def _link(client: AsyncClient, row_id: str, partner_id: str) -> None:
    response = await client.post(
        f"/api/v1/transactions/{row_id}/transfer-partner", json={"partner_id": partner_id}
    )
    assert response.status_code == 200, response.text


async def test_linking_the_real_leg_gives_the_pot_its_move_back(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _matched(db_session)
    assert await _pot(db_session) == pytest.approx(1200.0), "the pass moved the pot"
    assert (await _row(db_session, "out2273")).moved_manual_account_id == "pot2273"

    await _link(client, "out2273", "in2273")

    assert await _pot(db_session) == pytest.approx(1000.0), "the savings credit holds the 200; was 1200"
    row = await _row(db_session, "out2273")
    assert row.matched_transfer_id == "in2273" and row.is_internal_transfer
    assert row.moved_manual_account_id is None and row.moved_manual_minor_units is None
    listed = await client.get("/api/v1/accounts/pot2273/movements")
    assert listed.status_code == 200, listed.text
    assert listed.json() == [], "the pot no longer names the row as what moved it"


async def test_linking_from_the_other_leg_gives_it_back_too(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _matched(db_session)

    await _link(client, "in2273", "out2273")

    assert await _pot(db_session) == pytest.approx(1000.0)
    assert (await _row(db_session, "out2273")).moved_manual_account_id is None


async def test_a_move_in_another_currency_comes_back_as_it_was_made(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """100 dollars moved the euro pot by 80 (#1574); the link gives back 80, not 100."""
    await _matched(db_session, currency="USD", amount=100.0)
    assert await _pot(db_session) == pytest.approx(1080.0)

    await _link(client, "out2273", "in2273")

    assert await _pot(db_session) == pytest.approx(1000.0)


async def test_a_balance_stated_after_the_move_keeps_the_figure_the_reader_typed(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _matched(db_session)
    restated = await client.patch(
        "/api/v1/accounts/pot2273", json={"balance": 1000.0, "balance_as_of": "2026-05-20"}
    )
    assert restated.status_code == 200, restated.text

    await _link(client, "out2273", "in2273")

    assert await _pot(db_session) == pytest.approx(1000.0), "the typed figure, not 800"
    assert (await _row(db_session, "out2273")).moved_manual_account_id is None, "only the record goes"


async def test_a_second_link_moves_nothing_more(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _matched(db_session)
    await _link(client, "out2273", "in2273")
    await _link(client, "out2273", "in2273")

    assert await _pot(db_session) == pytest.approx(1000.0), "given back once, not twice (800)"


async def _pot_and_pass(db: AsyncSession, *, balance: float = 1000.0, kind: str | None = None,
                        amount: float = -200.0) -> None:
    """Checking and a hand-kept pot, a bank row between them, and the pass over it."""
    db.add_all([
        Account(id="chk2273", iban=IBAN_CHK, name="Checking", balance=0.0, currency="EUR",
                is_active=True, is_manual=False, is_own_account=True, created_at=_CREATED),
        Account(id="pot2273", iban=IBAN_POT, name="Pot", balance=balance, currency="EUR",
                is_active=True, is_manual=True, is_own_account=True, created_at=_CREATED,
                manual_account_kind=kind),
    ])
    await db.flush()
    db.add(Transaction(id="out2273", account_id="chk2273", booking_date=_D, value_date=_D,
                       amount=amount, currency="EUR", counterparty_iban=IBAN_POT,
                       counterparty_name="Pot"))
    await db.commit()
    await match_internal_transfers(db, timeframe_days=2, adjust_manual_balances=True)
    await db.commit()


async def test_a_statement_row_imported_on_the_pot_keeps_the_move(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """An imported row moves no hand-kept balance: the pass's move is the only place the 200
    arrived, so linking the two leaves the pot at 1200 rather than losing the money."""
    await _pot_and_pass(db_session)
    db_session.add(Transaction(id="imp2273", account_id="pot2273", booking_date=_D, value_date=_D,
                               amount=200.0, currency="EUR", counterparty_name="Checking",
                               description="Statement line"))
    await db_session.commit()

    await _link(client, "out2273", "imp2273")

    assert await _pot(db_session) == pytest.approx(1200.0), "the 200 arrived once, in the pot"
    assert (await _row(db_session, "out2273")).moved_manual_account_id == "pot2273"


async def test_a_row_typed_on_the_pot_gives_the_move_back(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """A typed row moved the pot itself (to 1400 with the pass's move): linking it gives back the
    pass's move, 1200."""
    await _pot_and_pass(db_session)
    typed = await client.post(
        "/api/v1/transactions/manual",
        json={"account_id": "pot2273", "booking_date": _D.isoformat(), "amount": 200.0,
              "kind": "income", "counterparty_name": "Checking"},
    )
    assert typed.status_code == 201, typed.text
    typed_id = typed.json()["id"]
    assert typed_id.startswith("manual_")
    assert await _pot(db_session) == pytest.approx(1400.0)

    await _link(client, "out2273", typed_id)

    assert await _pot(db_session) == pytest.approx(1200.0), "counted once; was 1400"
    assert (await _row(db_session, "out2273")).moved_manual_account_id is None


async def test_a_link_that_would_take_a_loan_into_credit_is_refused_and_changes_nothing(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """300 borrowed from a hand-kept loan into Checking took it from -1000 to -1300; the reader then
    restated it at -100 from a day before the move. Giving the 300 back would leave it at +200."""
    await _pot_and_pass(db_session, balance=-1000.0, kind="debt", amount=300.0)
    assert await _pot(db_session) == pytest.approx(-1300.0)
    loan = await db_session.get(Account, "pot2273")
    assert loan is not None
    loan.balance = -100.0
    loan.balance_as_of = date(2026, 1, 1)
    db_session.add(Account(id="sav2273", iban=IBAN_SAV, name="Savings", balance=0.0, currency="EUR",
                           is_active=True, is_manual=False, is_own_account=True, created_at=_CREATED))
    await db_session.flush()
    db_session.add(Transaction(id="in2273", account_id="sav2273", booking_date=_D, value_date=_D,
                               amount=-300.0, currency="EUR", counterparty_name="Someone"))
    await db_session.commit()

    response = await client.post(
        "/api/v1/transactions/out2273/transfer-partner", json={"partner_id": "in2273"}
    )

    assert response.status_code == 422, response.text
    assert await _pot(db_session) == pytest.approx(-100.0)
    row = await _row(db_session, "out2273")
    assert row.moved_manual_account_id == "pot2273" and row.matched_transfer_id is None


async def test_with_no_rate_to_convert_it_back_the_pot_keeps_the_move_and_the_row_its_record(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """A move from before the pass kept one, and the rate gone since: nothing converts it back, so
    the pot is not moved by a guess and the row still names what the pot holds."""
    await _matched(db_session, currency="USD", amount=100.0)
    rate = await db_session.get(ExchangeRate, "USD")
    assert rate is not None
    await db_session.delete(rate)
    row = await _row(db_session, "out2273")
    row.moved_manual_minor_units = None
    await db_session.commit()

    await _link(client, "out2273", "in2273")

    assert await _pot(db_session) == pytest.approx(1080.0)
    row = await _row(db_session, "out2273")
    assert row.moved_manual_account_id == "pot2273" and row.matched_transfer_id == "in2273"
