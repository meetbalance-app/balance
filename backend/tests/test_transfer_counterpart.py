"""Where the other leg of a transfer lives, whichever page you are on (#555).

`matched_transfer_id` names the counterpart and `transfer_matcher` writes it symmetrically, so the
app has always known where the money went. The one reader resolved it from the rows it happened to
be rendering, so a counterpart one page further along came back as nothing: whether you could see
where your own money went depended on where the page break fell.

THE PAGE SIZE IS THE POINT. Both tests seed the same two legs; the first asks for a page big enough
to hold both and the second asks for a page of one. A lookup that reaches only as far as the
current page passes the first and fails the second, which is exactly the shape of the defect.
"""
from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction

# THE LIST HIDES INTERNAL TRANSFERS UNLESS ASKED — `exclude_internal` defaults to True on the
# endpoint, and the transaction table passes False. A test that forgot this gets an empty page and
# would have read as "the field is not filled" rather than "the rows are not there".
_LIST = {"from_date": "2026-07-01", "to_date": "2026-07-01", "exclude_internal": "false"}


async def _matched_pair(db: AsyncSession) -> tuple[str, str]:
    """Two accounts and one transfer between them, each leg pointing at the other."""
    current = Account(
        id="acc_555_current",
        iban="NL90ABNA0123456720",
        name="Current",
        balance=1000.0,
        currency="EUR",
        is_active=True,
        is_manual=False,
    )
    savings = Account(
        id="acc_555_savings",
        iban="NL90ABNA0123456721",
        name="Savings",
        balance=5000.0,
        currency="EUR",
        is_active=True,
        is_manual=False,
    )
    db.add_all([current, savings])
    await db.flush()

    out = Transaction(
        id="txn_555_out",
        account_id=current.id,
        booking_date=date(2026, 7, 1),
        value_date=date(2026, 7, 1),
        amount=-750.0,
        currency="EUR",
        counterparty_name="Own savings",
        description="To savings",
        is_internal_transfer=True,
        is_manual_override=False,
        matched_transfer_id="txn_555_in",
    )
    incoming = Transaction(
        id="txn_555_in",
        account_id=savings.id,
        booking_date=date(2026, 7, 1),
        value_date=date(2026, 7, 1),
        amount=750.0,
        currency="EUR",
        counterparty_name="Own current",
        description="From current",
        is_internal_transfer=True,
        is_manual_override=False,
        matched_transfer_id="txn_555_out",
    )
    db.add_all([out, incoming])
    await db.commit()
    return current.id, savings.id


@pytest.mark.asyncio
async def test_names_the_counterpart_account_when_both_legs_are_listed(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The easy half: with room for both, each leg names the other's account."""
    current_id, savings_id = await _matched_pair(db_session)

    response = await client.get(
        "/api/v1/transactions",
        params=_LIST | {"page_size": 100},
    )
    assert response.status_code == 200
    rows = {row["id"]: row for row in response.json()["items"]}

    assert rows["txn_555_out"]["matched_transfer_account_id"] == savings_id
    assert rows["txn_555_in"]["matched_transfer_account_id"] == current_id


@pytest.mark.asyncio
async def test_names_it_when_the_counterpart_is_on_another_page(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The half that was broken: one row to a page, so the counterpart is not in the response.

    A resolver that looks at the rows it is returning has nothing to look at here and answers
    null — which is what the table did, and why a transfer straddling a page boundary read as
    money that left.
    """
    _current_id, savings_id = await _matched_pair(db_session)

    response = await client.get(
        "/api/v1/transactions",
        params=_LIST | {"page_size": 1, "page": 1},
    )
    assert response.status_code == 200
    body = response.json()
    assert len(body["items"]) == 1, "this test only means something with one row to a page"

    row = body["items"][0]
    assert row["matched_transfer_id"] not in {item["id"] for item in body["items"]}, (
        "the counterpart must be absent from the response, or this proves nothing"
    )
    assert row["matched_transfer_account_id"] is not None
    assert row["matched_transfer_account_id"] in {"acc_555_current", "acc_555_savings"}
    assert row["matched_transfer_account_id"] != row["account_id"], (
        "the counterpart of a transfer is in the OTHER account"
    )
    assert savings_id  # both accounts exist; named for the reader of this test


@pytest.mark.asyncio
async def test_an_unmatched_transaction_keeps_a_null(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """No counterpart, no answer — and no extra query looking for one."""
    account = Account(
        id="acc_555_solo",
        iban="NL90ABNA0123456722",
        name="Solo",
        balance=100.0,
        currency="EUR",
        is_active=True,
        is_manual=False,
    )
    db_session.add(account)
    await db_session.flush()
    db_session.add(
        Transaction(
            id="txn_555_solo",
            account_id=account.id,
            booking_date=date(2026, 7, 2),
            value_date=date(2026, 7, 2),
            amount=-12.5,
            currency="EUR",
            counterparty_name="Baker",
            description="Bread",
            is_internal_transfer=False,
            is_manual_override=False,
        )
    )
    await db_session.commit()

    response = await client.get(
        "/api/v1/transactions",
        params={"from_date": "2026-07-02", "to_date": "2026-07-02", "page_size": 100,
                "exclude_internal": "false"},
    )
    assert response.status_code == 200
    row = response.json()["items"][0]
    assert row["matched_transfer_account_id"] is None
