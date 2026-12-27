"""Every value the app can WRITE must survive the way out (#631, swept in #608).

Three bounds, one shape. A read model that admits less than the app stores does not fail on the
row that violates it — it fails on the whole `list[AccountRead]`, because a list response model
validates every element.

THE SHAPE THIS PINS. `backend/tests/test_manual_card_repayments.py:263` already asserts that the
transfer pass stamps ``balance_source = "transfers"`` — on the ORM object. That proves the value is
written and says nothing about whether it can be read back. It could not: the read model listed
four values, the app writes five, and `GET /api/v1/accounts` answered 500 for the WHOLE list the
moment one row carried the fifth. One row poisons a list response model.

So these assertions go through the ENDPOINT. A test that checks a value on the model proves
nothing about the way out.
"""
from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.schemas.account import AccountRead
from app.services import card_balance

# Every value the codebase writes into `Account.balance_source`, gathered from the writers rather
# than from the schema — reading it off the schema would make this test agree with itself.
#   'provider' / 'absent'  sync_service (`_upsert_accounts`)
#   'transactions'         sync_service running-balance rescue, and `POST /accounts/{id}/reconcile`
#   'user'                 create, PATCH, and `?force=true`
#   'transfers'            the transfer pass (`card_balance.TRANSFERS`), added by #594
WRITTEN_SOURCES = ["provider", "transactions", "user", "absent", card_balance.TRANSFERS, None]


def _acct(idx: int, source: str | None) -> Account:
    return Account(
        id=f"acc_{idx}", iban=f"NL{idx:02d}READMODEL00000{idx:03d}", name=f"Account {idx}",
        balance=100.0, currency="EUR", is_active=True, is_manual=True, is_own_account=True,
        manual_account_kind="savings", balance_source=source,
    )


@pytest.mark.asyncio
async def test_every_written_balance_source_survives_the_list_endpoint(
    db_session: AsyncSession, client: AsyncClient
) -> None:
    """THE ACCEPTANCE. One account per written value, and the list still answers.

    Asserted as a LIST, not one account at a time, because the defect was never about a single
    row: `response_model=list[AccountRead]` validates every element, so one unreadable value takes
    the other six with it. Testing them one by one would have passed on a codebase that still 500s
    in front of a reader with two accounts.
    """
    for idx, source in enumerate(WRITTEN_SOURCES):
        db_session.add(_acct(idx, source))
    await db_session.commit()

    response = await client.get("/api/v1/accounts")

    assert response.status_code == 200, response.text
    got = {row["balance_source"] for row in response.json()}
    assert got == set(WRITTEN_SOURCES), "every written provenance reaches the reader unchanged"


@pytest.mark.asyncio
async def test_the_transfer_pass_value_reaches_a_single_account_too(
    db_session: AsyncSession, client: AsyncClient
) -> None:
    """The detail endpoint, because the two read the same model and could still drift apart."""
    db_session.add(_acct(9, card_balance.TRANSFERS))
    await db_session.commit()

    response = await client.get("/api/v1/accounts/acc_9")

    assert response.status_code == 200, response.text
    assert response.json()["balance_source"] == "transfers"


def test_the_read_model_admits_exactly_what_the_app_writes() -> None:
    """The gate that fails the DAY a sixth value is introduced, not the day someone stores one.

    Both sides are read from the code rather than restated here: the writers via
    `card_balance.COUNTABLE_BALANCE_SOURCES` plus `ABSENT`, the reader via the annotation itself.
    A future value added to one and not the other stops the suite while it is still a constant.
    """
    import typing

    annotation = AccountRead.model_fields["balance_source"].annotation
    admitted = {
        value
        for arg in typing.get_args(annotation)
        for value in typing.get_args(arg)
        if isinstance(value, str)
    }
    writable = {s for s in card_balance.COUNTABLE_BALANCE_SOURCES if s is not None}
    writable.add(card_balance.ABSENT)

    assert writable <= admitted, (
        f"the app writes {sorted(writable - admitted)} and the read model refuses it — "
        "a stored value the API cannot express is a 500 on every list that contains it"
    )


# The provider decides these two, and nothing between the wire and the column narrows them: the
# account path writes `raw.get("currency", "EUR")` and `raw["name"] or raw["product"]` verbatim,
# while the transaction path clamps the same fields with `[:3]` / `[:255]`. SQLite does not enforce
# VARCHAR(n), so what the bank sent is what is stored.
_NOT_THREE_UPPERCASE = "eur"
_OVER_255 = "A" * 300


@pytest.mark.asyncio
async def test_a_stored_currency_the_write_schema_would_refuse_still_reads_back(
    db_session: AsyncSession, client: AsyncClient
) -> None:
    """`AccountBase.currency` carries `^[A-Z]{3}$`; a row that predates or bypasses it must load.

    Asserted beside a second, ordinary account so the failure mode under test is the real one:
    one unreadable row taking a readable one down with it.
    """
    db_session.add(_acct(20, "user"))
    bad = _acct(21, "provider")
    bad.currency = _NOT_THREE_UPPERCASE
    db_session.add(bad)
    await db_session.commit()

    response = await client.get("/api/v1/accounts")

    assert response.status_code == 200, response.text
    rows = {row["id"]: row for row in response.json()}
    assert rows["acc_21"]["currency"] == _NOT_THREE_UPPERCASE, "reported as stored, not normalised"
    assert "acc_20" in rows, "and it did not take the account beside it down"


@pytest.mark.asyncio
async def test_a_stored_name_longer_than_the_column_still_reads_back(
    db_session: AsyncSession, client: AsyncClient
) -> None:
    """`AccountBase.name` carries `max_length=255`; a longer provider name must not 500 the list."""
    db_session.add(_acct(22, "user"))
    long_named = _acct(23, "provider")
    long_named.name = _OVER_255
    db_session.add(long_named)
    await db_session.commit()

    response = await client.get("/api/v1/accounts")

    assert response.status_code == 200, response.text
    rows = {row["id"]: row for row in response.json()}
    assert rows["acc_23"]["name"] == _OVER_255, "the full stored name, not a truncation"
    assert "acc_22" in rows


@pytest.mark.asyncio
async def test_the_write_schemas_keep_the_bounds_the_read_model_dropped(
    client: AsyncClient
) -> None:
    """Dropping the bound on the way OUT must not drop it on the way IN.

    Without this, the repair reads as "the caps were wrong" instead of "the caps belong on the
    write side", and the next edit removes them there too.
    """
    response = await client.post(
        "/api/v1/accounts",
        json={
            "iban": "NL99WRITEBOUND0000001", "name": "Fine", "balance": 0.0,
            "currency": _NOT_THREE_UPPERCASE + "x", "is_own_account": True,
            "account_kind": "savings",
        },
    )
    assert response.status_code == 422, "a four-character currency is still refused on input"
