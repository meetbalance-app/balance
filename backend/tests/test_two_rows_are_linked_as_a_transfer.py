"""Two rows are linked as one internal transfer by the reader (#1075).

WHAT THIS PINS. The matcher pairs the obvious legs on its own and misses one a month — a date that
drifted past its two-day window, a counterparty text that names no own account. Until now the
reader could raise the flag on ONE row and never say which row on the other account was the other
half. Now `GET /transactions/{id}/transfer-candidates` lists the rows that could be it — same
amount the other way, same currency, another account, within a fortnight, not hidden, not yet
paired, nearest date first — and `POST /transactions/{id}/transfer-partner` makes the pick: both
rows flagged, filed under `cat_internal`, each naming the other, both locked against the engine.

THE CONTRACT IS STRICT. The list is free and measured without a marker; the write lives in
`endpoints/transactions.py`, a guarded path, and lands by applyscript; until then its tests carry
`xfail(strict=True)` under one name.
"""
from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import CAT_INTERNAL
from app.models.account import Account
from app.models.transaction import Transaction

pytestmark = pytest.mark.asyncio

# APPLY-1075 LANDED THE WRITE on this commit. Until then this name was a strict xfail and the tests
# below were the contract; now it passes them through and they are the permanent test.
until_applyscript_1075 = pytest.mark.asyncio

_LIST = {"from_date": "2026-07-01", "to_date": "2026-07-31", "exclude_internal": "false", "page_size": 100}


def _account(id: str, name: str, iban: str) -> Account:
    return Account(
        id=id, iban=iban, name=name, balance=1000.0, currency="EUR", is_active=True, is_manual=False
    )


def _row(id: str, account_id: str, day: int, amount: float, **extra: object) -> Transaction:
    return Transaction(
        id=id,
        account_id=account_id,
        booking_date=date(2026, 7, day),
        value_date=date(2026, 7, day),
        amount=amount,
        currency="EUR",
        counterparty_name=str(extra.pop("counterparty_name", "Someone")),
        description=str(extra.pop("description", "Row")),
        is_internal_transfer=False,
        is_manual_override=False,
        **extra,
    )


async def _ledger(db: AsyncSession) -> None:
    """A current and a savings account; one transfer the matcher missed, and the rows that are not it."""
    db.add_all(
        [
            _account("acc_1075_current", "Current", "NL90ABNA0123456730"),
            _account("acc_1075_savings", "Savings", "NL90ABNA0123456731"),
            _account("acc_1075_usd", "Dollars", "NL90ABNA0123456732"),
        ]
    )
    await db.flush()
    db.add_all(
        [
            # The row the reader starts from: € 250 out of Current on the 10th.
            _row("txn_out", "acc_1075_current", 10, -250.0, description="To savings"),
            # The other leg, five days later (past the matcher's window), on Savings.
            _row("txn_in_late", "acc_1075_savings", 15, 250.0, description="From current"),
            # The same amount the next day — the nearest date, listed first.
            _row("txn_in_near", "acc_1075_savings", 11, 250.0, description="Also from current"),
            # Not it: same sign (another payment out), same account, a cent off, out of the window,
            # another currency, hidden as a duplicate, already paired.
            _row("txn_same_sign", "acc_1075_savings", 11, -250.0),
            _row("txn_same_account", "acc_1075_current", 11, 250.0),
            _row("txn_cent_off", "acc_1075_savings", 11, 250.01),
            _row("txn_too_late", "acc_1075_savings", 30, 250.0),
            _row("txn_dup", "acc_1075_savings", 11, 250.0, duplicate_of_id="txn_in_near"),
            _row("txn_paired", "acc_1075_savings", 11, 250.0, matched_transfer_id="txn_elsewhere"),
            _row("txn_elsewhere", "acc_1075_current", 11, -250.0, matched_transfer_id="txn_paired"),
        ]
    )
    usd = _row("txn_usd", "acc_1075_usd", 11, 250.0)
    usd.currency = "USD"
    db.add(usd)
    await db.commit()


async def test_the_candidates_are_the_same_amount_the_other_way_nearest_first(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _ledger(db_session)
    response = await client.get("/api/v1/transactions/txn_out/transfer-candidates")
    assert response.status_code == 200, response.text
    rows = response.json()
    assert [row["id"] for row in rows] == ["txn_in_near", "txn_in_late"]
    assert rows[0]["days_apart"] == 1 and rows[1]["days_apart"] == 5
    assert rows[0]["account_id"] == "acc_1075_savings"
    assert rows[0]["amount"] == 250.0
    assert rows[1]["description"] == "From current"


async def test_an_unknown_row_has_no_candidates(client: AsyncClient) -> None:
    response = await client.get("/api/v1/transactions/txn_nobody/transfer-candidates")
    assert response.status_code == 404


async def _pair(db: AsyncSession, a: str, b: str) -> tuple[Transaction, Transaction]:
    db.expire_all()
    rows = {
        row.id: row
        for row in (await db.execute(select(Transaction).where(Transaction.id.in_([a, b])))).scalars()
    }
    return rows[a], rows[b]


@until_applyscript_1075
async def test_the_pick_makes_one_transfer_of_the_two_rows(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _ledger(db_session)
    response = await client.post(
        "/api/v1/transactions/txn_out/transfer-partner", json={"partner_id": "txn_in_late"}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["id"] == "txn_out"
    assert body["is_internal_transfer"] is True
    assert body["matched_transfer_id"] == "txn_in_late"

    out, incoming = await _pair(db_session, "txn_out", "txn_in_late")
    for row in (out, incoming):
        assert row.is_internal_transfer is True
        assert row.category_id == CAT_INTERNAL
        assert row.is_manual_override is True and row.is_locked_by_user is True
    assert out.matched_transfer_id == "txn_in_late"
    assert incoming.matched_transfer_id == "txn_out"

    # The list names the counterpart's account both ways, like a pair the matcher made (#555).
    listed = await client.get("/api/v1/transactions", params=_LIST)
    rows = {row["id"]: row for row in listed.json()["items"]}
    assert rows["txn_out"]["matched_transfer_account_id"] == "acc_1075_savings"
    assert rows["txn_in_late"]["matched_transfer_account_id"] == "acc_1075_current"

    # Once paired, neither is a candidate for anything else.
    response = await client.get("/api/v1/transactions/txn_same_sign/transfer-candidates")
    assert "txn_out" not in {row["id"] for row in response.json()}


@until_applyscript_1075
async def test_a_new_pick_frees_the_old_partner(client: AsyncClient, db_session: AsyncSession) -> None:
    await _ledger(db_session)
    await client.post("/api/v1/transactions/txn_out/transfer-partner", json={"partner_id": "txn_in_near"})
    response = await client.post(
        "/api/v1/transactions/txn_out/transfer-partner", json={"partner_id": "txn_in_late"}
    )
    assert response.status_code == 200, response.text
    near, late = await _pair(db_session, "txn_in_near", "txn_in_late")
    assert late.matched_transfer_id == "txn_out"
    # The row that was the partner is a plain row again (#1019's rule: a freed leg keeps no flag).
    assert near.matched_transfer_id is None
    assert near.is_internal_transfer is False
    assert near.category_id != CAT_INTERNAL


@until_applyscript_1075
async def test_a_pick_that_cannot_be_a_transfer_is_refused(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _ledger(db_session)
    for partner, why in (
        ("txn_out", "itself"),
        ("txn_same_account", "the same account"),
        ("txn_same_sign", "the same sign"),
        ("txn_cent_off", "a cent off"),
        ("txn_usd", "another currency"),
        ("txn_dup", "hidden as a duplicate"),
    ):
        response = await client.post(
            "/api/v1/transactions/txn_out/transfer-partner", json={"partner_id": partner}
        )
        assert response.status_code == 422, why
    response = await client.post(
        "/api/v1/transactions/txn_out/transfer-partner", json={"partner_id": "txn_nobody"}
    )
    assert response.status_code == 404
    out, _ = await _pair(db_session, "txn_out", "txn_in_late")
    assert out.is_internal_transfer is False and out.matched_transfer_id is None


@until_applyscript_1075
async def test_a_partner_already_paired_elsewhere_is_taken_over_and_its_old_leg_freed(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The reader's pick outranks the matcher's: the old leg of the partner is freed, not left half-linked."""
    await _ledger(db_session)
    response = await client.post(
        "/api/v1/transactions/txn_out/transfer-partner", json={"partner_id": "txn_paired"}
    )
    assert response.status_code == 200, response.text
    paired, elsewhere = await _pair(db_session, "txn_paired", "txn_elsewhere")
    assert paired.matched_transfer_id == "txn_out"
    assert elsewhere.matched_transfer_id is None and elsewhere.is_internal_transfer is False


async def test_a_freed_leg_is_decided_again_through_the_cut(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """#1354: the freed leg got its remembered default back, and on a row filed before the cut that
    default is a guess the cut would hold as a question. The engine decides it again instead."""
    await _ledger(db_session)
    near = await db_session.get(Transaction, "txn_in_near")
    assert near is not None
    # The model's guess from before the cut, beside a bank code the cut does not trust.
    near.category_id = "cat_income_other"
    near.categorization_source = "ml"
    near.raw_payload = {"bank_transaction_code": {"description": "SEPA CREDIT TRANSFER"}}
    await db_session.commit()
    await client.post("/api/v1/transactions/txn_out/transfer-partner", json={"partner_id": "txn_in_near"})
    response = await client.post(
        "/api/v1/transactions/txn_out/transfer-partner", json={"partner_id": "txn_in_late"}
    )
    assert response.status_code == 200, response.text

    near, _ = await _pair(db_session, "txn_in_near", "txn_in_late")
    assert near.is_manual_override is False and near.is_locked_by_user is False
    assert near.category_id == "cat_uncategorized", "the old guess waits as a question"
