"""Undoing an import and hiding a row free the other leg of a transfer, and ask the loan first (#1725).

Measured before the change: the undo of an import hid its rows without `_unlink_transfer_pair` —
a link the matcher made is not the reader's work, so the planner does not keep such a row — and
the other leg of the transfer kept its flag and its link to a hidden row. Hiding one row had the
same shape. And hiding asked `_refuse_lifting_a_loan` while the undo did not, although
`duplicates.md` promises the check there too. Now both free the pair, and the undo is refused, as
hiding is, when giving back a row's move would take a hand-kept loan above zero.
"""

from __future__ import annotations

from datetime import date, datetime

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.schemas.account import LOAN_IN_CREDIT_CODE

pytestmark = pytest.mark.asyncio

_IMPORT = "/api/v1/transactions/import"
_HEADER = "booking_date,amount,counterparty_name,counterparty_iban,description\n"

_OWN_A = "acc_1725_a"
_OWN_B = "acc_1725_b"
_IBAN_A = "NL02ABNA0000017251"
_IBAN_B = "NL02ABNA0000017252"
_SYNCED_IN = "t_1725_in"


async def _two_own_accounts_and_a_synced_arrival(db: AsyncSession) -> None:
    """Two linked accounts of the reader's, and the arrival of 250 on B from A, already synced."""
    created = datetime(2026, 1, 1, 12, 0)
    db.add_all([
        Account(id=_OWN_A, iban=_IBAN_A, name="Current", balance=1000.0, currency="EUR",
                is_active=True, is_manual=False, is_own_account=True, created_at=created),
        Account(id=_OWN_B, iban=_IBAN_B, name="Savings", balance=250.0, currency="EUR",
                is_active=True, is_manual=False, is_own_account=True, created_at=created),
    ])
    await db.flush()
    day = date(2026, 5, 10)
    db.add(
        Transaction(id=_SYNCED_IN, account_id=_OWN_B, booking_date=day, value_date=day, amount=250.0,
                    currency="EUR", counterparty_iban=_IBAN_A, counterparty_name="Current",
                    description="To savings", is_internal_transfer=False, is_manual_override=False)
    )
    await db.commit()


async def _import(client: AsyncClient, account_id: str, rows: str) -> dict:
    response = await client.post(
        _IMPORT,
        data={"account_id": account_id},
        files={"file": ("statement.csv", (_HEADER + rows).encode("utf-8"), "text/csv")},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["imported"] == 1, body
    return body


async def _the_imported_leg_is_paired(db: AsyncSession) -> Transaction:
    arrival = await db.get(Transaction, _SYNCED_IN)
    assert arrival is not None
    await db.refresh(arrival)
    assert arrival.is_internal_transfer, "the matcher pairs the imported leg with the synced one"
    leg = await db.get(Transaction, arrival.matched_transfer_id)
    assert leg is not None and leg.account_id == _OWN_A and leg.matched_transfer_id == _SYNCED_IN
    return leg


async def _the_arrival_is_free(db: AsyncSession) -> None:
    arrival = await db.get(Transaction, _SYNCED_IN)
    assert arrival is not None
    await db.refresh(arrival)
    assert arrival.duplicate_of_id is None, "the other leg itself stays in the ledger"
    assert arrival.matched_transfer_id is None, "no link to a hidden row"
    assert arrival.is_internal_transfer is False


async def test_undoing_an_import_frees_the_other_leg_of_its_transfer(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """#1725's first acceptance line: an imported transfer is paired, the import is undone, and the
    other leg has no partner afterwards."""
    await _two_own_accounts_and_a_synced_arrival(db_session)
    run = await _import(client, _OWN_A, f"2026-05-10,-250.00,Savings,{_IBAN_B},To savings\n")
    leg = await _the_imported_leg_is_paired(db_session)

    undo = await client.post(f"/api/v1/transactions/import/runs/{run['import_run_id']}/undo")
    assert undo.status_code == 200, undo.text
    assert undo.json()["hidden_ids"] == [leg.id]
    await _the_arrival_is_free(db_session)


async def test_hiding_one_leg_frees_the_other(client: AsyncClient, db_session: AsyncSession) -> None:
    await _two_own_accounts_and_a_synced_arrival(db_session)
    await _import(client, _OWN_A, f"2026-05-10,-250.00,Savings,{_IBAN_B},To savings\n")
    leg = await _the_imported_leg_is_paired(db_session)

    hidden = await client.post(f"/api/v1/transactions/{leg.id}/hide")
    assert hidden.status_code == 200, hidden.text
    assert hidden.json() == {"hidden": 1}
    await _the_arrival_is_free(db_session)


async def test_merging_one_leg_into_its_copy_frees_the_other(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """#1775, point 5: a merge hides a row as hiding does, and it left the other leg linked to the
    hidden row, flagged and out of the totals. The copy the leg is merged into is a second row of
    the same payment on the same account, as a sync and an import each bring one."""
    await _two_own_accounts_and_a_synced_arrival(db_session)
    await _import(client, _OWN_A, f"2026-05-10,-250.00,Savings,{_IBAN_B},To savings\n")
    leg = await _the_imported_leg_is_paired(db_session)
    day = date(2026, 5, 10)
    db_session.add(
        Transaction(id="t_1775_copy", account_id=_OWN_A, booking_date=day, value_date=day,
                    amount=-250.0, currency="EUR", counterparty_iban=_IBAN_B,
                    counterparty_name="Savings", description="To savings",
                    is_internal_transfer=False, is_manual_override=False)
    )
    await db_session.commit()

    merged = await client.post(
        "/api/v1/transactions/duplicate-suspects/merge",
        json={"keep_id": "t_1775_copy", "hide_ids": [leg.id]},
    )
    assert merged.status_code == 200, merged.text
    assert merged.json() == {"merged": 1, "keep_id": "t_1775_copy"}
    await db_session.refresh(leg)
    assert leg.duplicate_of_id == "t_1775_copy"
    assert leg.matched_transfer_id is None
    await _the_arrival_is_free(db_session)


async def _put_back(client: AsyncClient, leg_id: str) -> None:
    """The Hidden tab's put-back of the leg; its Undo is `hide-again` (`_hide_again`)."""
    restored = await client.post(
        "/api/v1/transactions/duplicate-suspects/unmerge", json={"ids": [leg_id]}
    )
    assert restored.status_code == 200, restored.text
    assert restored.json() == {"restored": 1}


async def _hide_again(client: AsyncClient, leg_id: str) -> None:
    again = await client.post(
        "/api/v1/transactions/duplicate-suspects/hide-again",
        json={"rows": [{"id": leg_id, "duplicate_of_id": leg_id}]},
    )
    assert again.status_code == 200, again.text
    assert again.json() == {"hidden": 1, "left": 0}


async def test_hiding_again_a_leg_hidden_before_1725_frees_the_other(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """#1775: a leg hidden before #1725 kept its link, and so did its partner; put back, it is a
    visible pair again, and `hide-again` hid it without freeing the partner."""
    await _two_own_accounts_and_a_synced_arrival(db_session)
    await _import(client, _OWN_A, f"2026-05-10,-250.00,Savings,{_IBAN_B},To savings\n")
    leg = await _the_imported_leg_is_paired(db_session)
    leg_id = leg.id
    leg.duplicate_of_id = leg_id  # hidden the way hiding worked before #1725: the pair kept
    await db_session.commit()

    await _put_back(client, leg_id)
    await _hide_again(client, leg_id)
    await db_session.refresh(leg)
    assert leg.duplicate_of_id == leg_id
    assert leg.matched_transfer_id is None
    await _the_arrival_is_free(db_session)


async def test_hiding_again_a_leg_paired_again_frees_the_other(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """#1775: hidden now, the leg frees its partner; put back, the reader links the two again
    (`transfer-partner`), and the Undo of the put-back hid the leg with that new link. The transfer
    pass does not pair them again by itself: the put-back leg still carries its own flag, and the
    pass takes a debit only with the flag down (measured)."""
    await _two_own_accounts_and_a_synced_arrival(db_session)
    await _import(client, _OWN_A, f"2026-05-10,-250.00,Savings,{_IBAN_B},To savings\n")
    leg = await _the_imported_leg_is_paired(db_session)
    leg_id = leg.id
    hidden = await client.post(f"/api/v1/transactions/{leg_id}/hide")
    assert hidden.status_code == 200, hidden.text
    await _the_arrival_is_free(db_session)

    await _put_back(client, leg_id)
    linked = await client.post(
        f"/api/v1/transactions/{leg_id}/transfer-partner", json={"partner_id": _SYNCED_IN}
    )
    assert linked.status_code == 200, linked.text
    await _the_imported_leg_is_paired(db_session)
    await _hide_again(client, leg_id)
    await _the_arrival_is_free(db_session)


_CURRENT = "chk_1725"
_LOAN = "loan_1725"
_LOAN_IBAN = "NL91LOAN0000017259"


async def _loan_balance(client: AsyncClient) -> float:
    return float((await client.get(f"/api/v1/accounts/{_LOAN}")).json()["balance"])


async def test_undoing_an_import_is_refused_where_hiding_its_row_is(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """#1725's second acceptance line. An imported payout of 500 from a hand-kept loan: the
    one-sided pass books it against the loan. Once the loan stands at -40, hiding the row would
    give the loan its 500 back and take it above zero: hiding is refused (#1574), and the undo of
    the import now is too, with the same code, before anything is hidden. With room on the loan,
    the undo goes through and gives the move back."""
    created = datetime(2026, 1, 1, 12, 0)
    db_session.add_all([
        Account(id=_CURRENT, iban="NL91CHKX0000017258", name="Current", balance=900.0, currency="EUR",
                is_active=True, is_manual=False, is_own_account=True, created_at=created),
        Account(id=_LOAN, iban=_LOAN_IBAN, name="Car loan", balance=-100.0, currency="EUR",
                is_active=True, is_manual=True, is_own_account=True, manual_account_kind="debt",
                created_at=created),
    ])
    await db_session.commit()
    run = await _import(client, _CURRENT, f"2026-05-10,500.00,Car loan,{_LOAN_IBAN},Payout\n")
    payout = (
        await db_session.execute(select(Transaction).where(Transaction.account_id == _CURRENT))
    ).scalar_one()
    payout_id = payout.id
    assert payout.moved_manual_account_id == _LOAN
    assert await _loan_balance(client) == pytest.approx(-600.0)

    typed = await client.post(
        "/api/v1/transactions/manual",
        json={"account_id": _LOAN, "booking_date": "2026-09-20", "amount": 560.0, "kind": "income"},
    )
    assert typed.status_code == 201, typed.text
    assert await _loan_balance(client) == pytest.approx(-40.0)

    hide = await client.post(f"/api/v1/transactions/{payout_id}/hide")
    assert hide.status_code == 422, hide.text
    assert hide.json()["detail"]["code"] == LOAN_IN_CREDIT_CODE
    undo_url = f"/api/v1/transactions/import/runs/{run['import_run_id']}/undo"
    undo = await client.post(undo_url)
    assert undo.status_code == 422, undo.text
    assert undo.json()["detail"]["code"] == LOAN_IN_CREDIT_CODE
    await db_session.refresh(payout)
    assert payout.duplicate_of_id is None
    assert await _loan_balance(client) == pytest.approx(-40.0)

    room = await client.post(
        "/api/v1/transactions/manual",
        json={"account_id": _LOAN, "booking_date": "2026-09-20", "amount": 480.0, "kind": "expense"},
    )
    assert room.status_code == 201, room.text
    undone = await client.post(undo_url)
    assert undone.status_code == 200, undone.text
    assert undone.json()["hidden_ids"] == [payout_id]
    assert await _loan_balance(client) == pytest.approx(-20.0)
