"""Deleting a row, or a hand-kept account, frees what leaned on it (#2270).

Three delete paths left money out of the figures. A hand-typed row paired as a transfer took its
partner's pair with it but left the partner flagged internal (and, for a hand link, locked), so the
bank row counted nowhere. A hand-typed row that other rows were merged into let the database's
`SET NULL` put those copies back on screen without the balance move a put-back makes, so the pot no
longer matched its rows. And a hand-kept account deleted with its rows left the bank legs paired
with them flagged internal. Each case is read back from the rows and the API after the delete.
"""

from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction

pytestmark = pytest.mark.asyncio

_DAY = date(2026, 9, 10)


async def _accounts(db: AsyncSession) -> None:
    db.add_all(
        [
            Account(
                id="acc_cash", iban="MANUAL-CASH-1", name="Cash", balance=100.0, currency="EUR",
                is_active=True, is_manual=True, is_own_account=True,
            ),
            Account(
                id="acc_bank", iban="NL91BANK0000000001", name="Current", balance=500.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True,
            ),
        ]
    )
    db.add(
        Transaction(
            id="t_withdrawal", account_id="acc_bank", booking_date=_DAY, value_date=_DAY, amount=-25.0,
            currency="EUR", counterparty_name="ATM", is_internal_transfer=False,
        )
    )
    await db.commit()


async def _typed(client: AsyncClient, amount: float) -> str:
    resp = await client.post(
        "/api/v1/transactions/manual",
        json={"account_id": "acc_cash", "booking_date": _DAY.isoformat(), "amount": amount,
              "description": "Cash", "counterparty_name": "ATM"},
    )
    assert resp.status_code == 201, resp.text
    return str(resp.json()["id"])


async def _balance(client: AsyncClient, account_id: str) -> float:
    return float((await client.get(f"/api/v1/accounts/{account_id}")).json()["balance"])


async def _row(db: AsyncSession, txn_id: str) -> Transaction:
    db.expire_all()
    row = await db.get(Transaction, txn_id)
    assert row is not None
    return row


async def test_deleting_a_hand_linked_typed_row_frees_the_bank_leg(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _accounts(db_session)
    typed = await _typed(client, 25.0)
    resp = await client.post(f"/api/v1/transactions/{typed}/transfer-partner", json={"partner_id": "t_withdrawal"})
    assert resp.status_code == 200, resp.text
    assert (await _row(db_session, "t_withdrawal")).is_internal_transfer is True

    assert (await client.delete(f"/api/v1/transactions/{typed}")).status_code == 204

    bank = await _row(db_session, "t_withdrawal")
    assert bank.matched_transfer_id is None
    assert bank.is_internal_transfer is False
    assert bank.category_id != "cat_internal"
    assert bank.is_manual_override is False and bank.is_locked_by_user is False
    assert await _balance(client, "acc_cash") == pytest.approx(100.0)


async def test_deleting_a_matcher_paired_typed_row_frees_the_bank_leg(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _accounts(db_session)
    typed = await _typed(client, 25.0)
    # As the matcher writes a pair: both legs flagged, filed internal, each naming the other.
    legs = {typed: await _row(db_session, typed), "t_withdrawal": await _row(db_session, "t_withdrawal")}
    for own, other in ((typed, "t_withdrawal"), ("t_withdrawal", typed)):
        row = legs[own]
        row.is_internal_transfer = True
        row.matched_transfer_id = other
        row.category_id = "cat_internal"
    await db_session.commit()

    assert (await client.delete(f"/api/v1/transactions/{typed}")).status_code == 204

    bank = await _row(db_session, "t_withdrawal")
    assert bank.matched_transfer_id is None
    assert bank.is_internal_transfer is False
    assert bank.category_id != "cat_internal"


async def test_deleting_a_survivor_puts_its_merged_copies_back_with_their_move(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _accounts(db_session)
    keep = await _typed(client, -25.0)
    copy = await _typed(client, -25.0)
    assert await _balance(client, "acc_cash") == pytest.approx(50.0)
    resp = await client.post(
        "/api/v1/transactions/duplicate-suspects/merge", json={"keep_id": keep, "hide_ids": [copy]}
    )
    assert resp.status_code == 200, resp.text
    assert await _balance(client, "acc_cash") == pytest.approx(75.0)

    assert (await client.delete(f"/api/v1/transactions/{keep}")).status_code == 204

    # The copy is the booking that is left: visible, and the pot holds its move again, so the pot
    # and its visible rows agree (100 - 25), as an unmerge would have left them.
    assert (await _row(db_session, copy)).duplicate_of_id is None
    assert await _balance(client, "acc_cash") == pytest.approx(75.0)


async def test_a_copy_on_another_pot_comes_back_with_its_move_when_the_survivors_account_goes(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _accounts(db_session)
    db_session.add(
        Account(
            id="acc_jar", iban="MANUAL-JAR-1", name="Jar", balance=40.0, currency="EUR",
            is_active=True, is_manual=True, is_own_account=True,
        )
    )
    await db_session.commit()
    keep = await _typed(client, -25.0)
    resp = await client.post(
        "/api/v1/transactions/manual",
        json={"account_id": "acc_jar", "booking_date": _DAY.isoformat(), "amount": -10.0, "description": "Cash"},
    )
    assert resp.status_code == 201, resp.text
    copy = str(resp.json()["id"])
    resp = await client.post(
        "/api/v1/transactions/duplicate-suspects/merge",
        json={"keep_id": keep, "hide_ids": [copy], "override_amount_mismatch": True},
    )
    assert resp.status_code == 200, resp.text
    assert await _balance(client, "acc_jar") == pytest.approx(40.0)

    assert (await client.delete("/api/v1/accounts/acc_cash?force=true")).status_code == 204

    assert (await _row(db_session, copy)).duplicate_of_id is None
    assert await _balance(client, "acc_jar") == pytest.approx(30.0)


async def test_a_copy_whose_put_back_would_lift_a_loan_refuses_the_delete(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _accounts(db_session)
    db_session.add(
        Account(
            id="acc_loan", iban="MANUAL-LOAN-1", name="Loan", balance=-20.0, currency="EUR",
            is_active=True, is_manual=True, is_own_account=True, manual_account_kind="debt",
        )
    )
    await db_session.commit()
    keep = await _typed(client, 25.0)
    resp = await client.post(
        "/api/v1/transactions/manual",
        json={"account_id": "acc_loan", "booking_date": _DAY.isoformat(), "amount": 15.0, "description": "Repay"},
    )
    assert resp.status_code == 201, resp.text
    copy = str(resp.json()["id"])
    assert await _balance(client, "acc_loan") == pytest.approx(-5.0)
    # Hidden, the repayment gives its 15 back; the loan pays off 10 more by hand.
    resp = await client.post(
        "/api/v1/transactions/duplicate-suspects/merge",
        json={"keep_id": keep, "hide_ids": [copy], "override_amount_mismatch": True},
    )
    assert resp.status_code == 200, resp.text
    resp = await client.post(
        "/api/v1/transactions/manual",
        json={"account_id": "acc_loan", "booking_date": _DAY.isoformat(), "amount": 10.0, "description": "Repay"},
    )
    assert resp.status_code == 201, resp.text
    assert await _balance(client, "acc_loan") == pytest.approx(-10.0)

    # Putting the 15 back would take the loan to +5: refused, and nothing changed.
    resp = await client.delete(f"/api/v1/transactions/{keep}")
    assert resp.status_code == 422, resp.text
    await db_session.rollback()  # what the request's own session does on the refusal (`get_db`)
    assert (await _row(db_session, copy)).duplicate_of_id == keep
    assert (await _row(db_session, keep)).duplicate_of_id is None
    assert await _balance(client, "acc_loan") == pytest.approx(-10.0)
    assert await _balance(client, "acc_cash") == pytest.approx(125.0)


async def test_force_deleting_a_hand_kept_account_frees_its_bank_legs(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _accounts(db_session)
    typed = await _typed(client, 25.0)
    resp = await client.post(f"/api/v1/transactions/{typed}/transfer-partner", json={"partner_id": "t_withdrawal"})
    assert resp.status_code == 200, resp.text

    assert (await client.delete("/api/v1/accounts/acc_cash?force=true")).status_code == 204

    bank = await _row(db_session, "t_withdrawal")
    assert bank.matched_transfer_id is None
    assert bank.is_internal_transfer is False
    assert bank.category_id != "cat_internal"
    assert bank.is_manual_override is False


async def _loan(db: AsyncSession, balance: float) -> None:
    db.add(
        Account(
            id="acc_loan", iban="MANUAL-LOAN-1", name="Loan", balance=balance, currency="EUR",
            is_active=True, is_manual=True, is_own_account=True, manual_account_kind="debt",
            balance_as_of=date(2026, 9, 1),
        )
    )
    await db.commit()


async def _typed_on(client: AsyncClient, account_id: str, amount: float) -> str:
    resp = await client.post(
        "/api/v1/transactions/manual",
        json={"account_id": account_id, "booking_date": _DAY.isoformat(), "amount": amount, "description": "Loan"},
    )
    assert resp.status_code == 201, resp.text
    return str(resp.json()["id"])


async def _merge(client: AsyncClient, keep: str, copy: str) -> None:
    resp = await client.post(
        "/api/v1/transactions/duplicate-suspects/merge",
        json={"keep_id": keep, "hide_ids": [copy], "override_amount_mismatch": True},
    )
    assert resp.status_code == 200, resp.text


async def test_a_copy_that_takes_back_what_the_deleted_row_gives_a_loan_lets_the_delete_through(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    # #2757: the deleted row's own check was asked before its copy came back, on a balance the copy
    # was about to lower again, so a delete that leaves the loan where it stands was refused.
    await _accounts(db_session)
    await _loan(db_session, -20.0)
    keep = await _typed_on(client, "acc_loan", -30.0)
    copy = await _typed_on(client, "acc_loan", -30.0)
    await _merge(client, keep, copy)
    await _typed_on(client, "acc_loan", 40.0)
    assert await _balance(client, "acc_loan") == pytest.approx(-10.0)

    # The 30 the deleted row gives back is the 30 its copy takes again: the loan stays at -10.
    assert (await client.delete(f"/api/v1/transactions/{keep}")).status_code == 204

    assert (await _row(db_session, copy)).duplicate_of_id is None
    assert await _balance(client, "acc_loan") == pytest.approx(-10.0)


async def test_a_delete_whose_row_and_copies_together_lift_a_loan_is_still_refused(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _accounts(db_session)
    await _loan(db_session, -20.0)
    keep = await _typed_on(client, "acc_loan", -30.0)
    copy = await _typed_on(client, "acc_loan", -10.0)
    await _merge(client, keep, copy)
    await _typed_on(client, "acc_loan", 40.0)
    assert await _balance(client, "acc_loan") == pytest.approx(-10.0)

    # Back 30, the copy takes 10: the loan would end at +10, refused, and nothing changed.
    resp = await client.delete(f"/api/v1/transactions/{keep}")
    assert resp.status_code == 422, resp.text
    assert resp.json()["detail"]["code"] == "loan.in_credit"
    await db_session.rollback()  # what the request's own session does on the refusal (`get_db`)
    assert (await _row(db_session, keep)).duplicate_of_id is None
    assert (await _row(db_session, copy)).duplicate_of_id == keep
    assert await _balance(client, "acc_loan") == pytest.approx(-10.0)


async def test_a_typed_row_with_no_copies_that_would_lift_a_loan_is_still_refused(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _accounts(db_session)
    await _loan(db_session, -20.0)
    keep = await _typed_on(client, "acc_loan", -30.0)
    await _typed_on(client, "acc_loan", 40.0)
    assert await _balance(client, "acc_loan") == pytest.approx(-10.0)

    resp = await client.delete(f"/api/v1/transactions/{keep}")
    assert resp.status_code == 422, resp.text
    await db_session.rollback()
    assert (await _row(db_session, keep)).duplicate_of_id is None
    assert await _balance(client, "acc_loan") == pytest.approx(-10.0)


async def test_a_copy_whose_put_back_would_lift_a_loan_refuses_the_account_delete(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _accounts(db_session)
    await _loan(db_session, -20.0)
    keep = await _typed(client, 25.0)
    copy = await _typed_on(client, "acc_loan", 15.0)
    await _merge(client, keep, copy)
    await _typed_on(client, "acc_loan", 10.0)
    assert await _balance(client, "acc_loan") == pytest.approx(-10.0)

    # The cash account goes, its row with it, and the repayment merged into that row would come back
    # on the loan: -10 + 15 is in credit. Refused, and the account and its row are still there.
    resp = await client.delete("/api/v1/accounts/acc_cash?force=true")
    assert resp.status_code == 422, resp.text
    await db_session.rollback()
    assert (await _row(db_session, copy)).duplicate_of_id == keep
    assert (await client.get("/api/v1/accounts/acc_cash")).status_code == 200
    assert await _balance(client, "acc_loan") == pytest.approx(-10.0)


async def test_copies_that_cancel_out_on_a_loan_let_the_account_delete_through(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    # Asked in turn, whichever copy came back first decided; the loan ends where it stands.
    await _accounts(db_session)
    await _loan(db_session, -20.0)
    first, second = await _typed(client, 25.0), await _typed(client, -25.0)
    repay = await _typed_on(client, "acc_loan", 15.0)
    borrow = await _typed_on(client, "acc_loan", -15.0)
    await _merge(client, first, repay)
    await _merge(client, second, borrow)
    await _typed_on(client, "acc_loan", 15.0)
    assert await _balance(client, "acc_loan") == pytest.approx(-5.0)

    assert (await client.delete("/api/v1/accounts/acc_cash?force=true")).status_code == 204

    assert (await _row(db_session, repay)).duplicate_of_id is None
    assert (await _row(db_session, borrow)).duplicate_of_id is None
    assert await _balance(client, "acc_loan") == pytest.approx(-5.0)


async def test_a_move_put_back_on_the_loan_being_deleted_refuses_nothing(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    # #2757: a bank row merged into a row on the loan comes back when the loan goes, and its move
    # lands on the loan itself, which no one reads again: no refusal.
    await _accounts(db_session)
    await _loan(db_session, -5.0)
    keep = await _typed_on(client, "acc_loan", -1.0)
    db_session.add(
        Transaction(
            id="t_repay", account_id="acc_bank", booking_date=_DAY, value_date=_DAY, amount=-15.0,
            currency="EUR", counterparty_name="Loan", is_internal_transfer=False,
            moved_manual_account_id="acc_loan", moved_manual_minor_units=-1500, duplicate_of_id=keep,
        )
    )
    await db_session.commit()
    assert await _balance(client, "acc_loan") == pytest.approx(-6.0)

    assert (await client.delete("/api/v1/accounts/acc_loan?force=true")).status_code == 204

    assert (await _row(db_session, "t_repay")).duplicate_of_id is None
    assert await _balance(client, "acc_bank") == pytest.approx(500.0)


# A FORCE-DELETE TAKES BACK THE MOVES ITS ROWS MADE ON OTHER POTS (#2779), as deleting one row does: an
# imported row on the hand-kept account that the one-sided pass read as a transfer moved another
# hand-kept account, and the cascade took the row away and left the move on that pot, named by nothing.


async def _jar(db: AsyncSession, account_id: str, balance: float) -> None:
    db.add(
        Account(
            id=account_id, iban=f"MANUAL-{account_id.upper()}", name=account_id, balance=balance,
            currency="EUR", is_active=True, is_manual=True, is_own_account=True,
            balance_as_of=date(2026, 9, 1),
        )
    )
    await db.commit()


async def _moved(db: AsyncSession, txn_id: str, pot: str, amount: float) -> None:
    """An imported row on the cash account whose one-sided pass moved `pot` (`balance - amount`)."""
    db.add(
        Transaction(
            id=txn_id, account_id="acc_cash", booking_date=_DAY, value_date=_DAY, amount=amount,
            currency="EUR", counterparty_name="Pot", is_internal_transfer=True,
            moved_manual_account_id=pot, moved_manual_minor_units=round(amount * 100),
        )
    )
    await db.commit()


async def _movements(client: AsyncClient, account_id: str) -> list[str]:
    resp = await client.get(f"/api/v1/accounts/{account_id}/movements")
    assert resp.status_code == 200, resp.text
    return [str(row["transaction_id"]) for row in resp.json()]


async def test_force_deleting_an_account_takes_back_the_move_its_row_made_on_another_pot(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _accounts(db_session)
    await _jar(db_session, "acc_jar", 40.0)  # 30, and the row's 10 the pass moved in
    await _moved(db_session, "imp_r1", "acc_jar", -10.0)
    assert await _movements(client, "acc_jar") == ["imp_r1"]

    assert (await client.delete("/api/v1/accounts/acc_cash?force=true")).status_code == 204

    assert await _balance(client, "acc_jar") == pytest.approx(30.0)
    assert await _movements(client, "acc_jar") == []


async def test_force_deleting_an_account_takes_back_the_moves_on_two_pots(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _accounts(db_session)
    await _jar(db_session, "acc_jar", 40.0)
    await _jar(db_session, "acc_tin", 5.0)  # 12, less the 7 the pass took out
    await _moved(db_session, "imp_r1", "acc_jar", -10.0)
    await _moved(db_session, "imp_r2", "acc_tin", 7.0)

    assert (await client.delete("/api/v1/accounts/acc_cash?force=true")).status_code == 204

    assert await _balance(client, "acc_jar") == pytest.approx(30.0)
    assert await _balance(client, "acc_tin") == pytest.approx(12.0)


async def test_a_merged_copy_on_the_deleted_account_gives_its_move_back_only_once(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _accounts(db_session)
    await _jar(db_session, "acc_jar", 50.0)  # 30, and two imports of the same 10
    await _moved(db_session, "imp_r1", "acc_jar", -10.0)
    await _moved(db_session, "imp_r2", "acc_jar", -10.0)
    await _merge(client, "imp_r1", "imp_r2")  # hidden, the copy gave its 10 back
    assert await _balance(client, "acc_jar") == pytest.approx(40.0)

    assert (await client.delete("/api/v1/accounts/acc_cash?force=true")).status_code == 204

    assert await _balance(client, "acc_jar") == pytest.approx(30.0)


async def test_a_force_delete_whose_taken_back_move_would_lift_a_loan_is_refused(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _accounts(db_session)
    await _loan(db_session, -15.0)  # -5, less the 10 the cash row borrowed
    await _jar(db_session, "acc_jar", 40.0)
    await _moved(db_session, "imp_borrow", "acc_loan", 10.0)
    await _moved(db_session, "imp_r1", "acc_jar", -10.0)
    await _typed_on(client, "acc_loan", 12.0)  # paid off by hand since
    assert await _balance(client, "acc_loan") == pytest.approx(-3.0)

    # Taking the borrowed 10 back would leave the loan at +7: refused, and nothing changed.
    resp = await client.delete("/api/v1/accounts/acc_cash?force=true")
    assert resp.status_code == 422, resp.text
    assert "loan.in_credit" in resp.text
    await db_session.rollback()  # what the request's own session does on the refusal (`get_db`)
    assert (await client.get("/api/v1/accounts/acc_cash")).status_code == 200
    assert (await _row(db_session, "imp_borrow")).duplicate_of_id is None
    assert (await _row(db_session, "imp_r1")).duplicate_of_id is None
    assert await _balance(client, "acc_loan") == pytest.approx(-3.0)
    assert await _balance(client, "acc_jar") == pytest.approx(40.0)
    assert await _movements(client, "acc_jar") == ["imp_r1"]


async def test_a_delete_without_force_still_refuses_and_moves_nothing(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _accounts(db_session)
    await _jar(db_session, "acc_jar", 40.0)
    await _moved(db_session, "imp_r1", "acc_jar", -10.0)

    assert (await client.delete("/api/v1/accounts/acc_cash")).status_code == 409

    await db_session.rollback()
    assert (await client.get("/api/v1/accounts/acc_cash")).status_code == 200
    assert await _balance(client, "acc_jar") == pytest.approx(40.0)
    assert await _movements(client, "acc_jar") == ["imp_r1"]


async def test_a_copy_merged_into_a_deleted_row_cancels_out_its_taken_back_move_on_a_loan(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    # #2781: the cash row borrowed 10 on the loan, and the bank's import of the same booking, merged
    # into it, gave its 10 back when it was hidden. The force-delete takes the cash row's 10 back
    # and puts the copy back with its 10: the loan ends where it stands, so nothing refuses.
    await _accounts(db_session)
    await _loan(db_session, -15.0)  # -5, less the 10 the cash row borrowed
    await _moved(db_session, "imp_borrow", "acc_loan", 10.0)
    db_session.add(
        Transaction(
            id="t_borrow", account_id="acc_bank", booking_date=_DAY, value_date=_DAY, amount=10.0,
            currency="EUR", counterparty_name="Loan", is_internal_transfer=True,
            moved_manual_account_id="acc_loan", moved_manual_minor_units=1000, duplicate_of_id="imp_borrow",
        )
    )
    await db_session.commit()
    await _typed_on(client, "acc_loan", 12.0)  # paid off by hand since
    assert await _balance(client, "acc_loan") == pytest.approx(-3.0)

    # Taken back alone the 10 would leave the loan at +7 (refused above); with the copy it is -3.
    assert (await client.delete("/api/v1/accounts/acc_cash?force=true")).status_code == 204

    assert (await client.get("/api/v1/accounts/acc_cash")).status_code == 404
    assert (await _row(db_session, "t_borrow")).duplicate_of_id is None
    assert await _balance(client, "acc_loan") == pytest.approx(-3.0)
    assert await _movements(client, "acc_loan") == ["t_borrow"]
