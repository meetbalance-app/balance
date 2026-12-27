"""An IBAN rule carries the party behind the number — the designer's 2a of 18 September 2026.

A rule on `counterparty_iban` shows an account number and nothing a person recognises; the
tester scanned a column of identification codes while looking for names. The name is already in
the ledger: every transaction with that IBAN carries a `counterparty_name`. So the list endpoint
reads it — the most recent transaction with that number, one lookup per rule, served by
`ix_transactions_counterparty_iban`.

FOUR CASES, hers (19 September). (1) One name on every transaction with the number: shown.
(2) Different spellings: the most recent one, no variants. (3) No transaction with the number
yet: `single_iban` is true and the name is null — Balance looked and found nothing, which is a
finding the screen says quietly. (4) A pattern that is not one plain number — an alternation, an
anchor, a fragment: no lookup, `single_iban` false, nothing to say, because the reader typed the
pattern and can see it.

And the number is stored the way the transaction column stores it — no spaces, upper case —
otherwise the row would show `NL44 RABO …` while it matches the folded form.
"""
from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction

IBAN = "NL44RABO0123456789"


async def _seed(db: AsyncSession) -> None:
    account = (await db.execute(select(Account).limit(1))).scalar_one_or_none()
    if account is None:
        account = Account(id="acc_iban_name", name="Iban name", iban="NL01BANK0000000001", balance=0.0)
        db.add(account)
        await db.flush()
    db.add_all(
        [
            Transaction(
                id="txn_iban_name_old",
                account_id=account.id,
                booking_date=date(2026, 1, 5),
                amount=-410.0,
                currency="EUR",
                counterparty_name="VOORBEELD LEASE",
                counterparty_iban=IBAN,
                description="Lease januari",
            ),
            Transaction(
                id="txn_iban_name_new",
                account_id=account.id,
                booking_date=date(2026, 9, 5),
                amount=-410.0,
                currency="EUR",
                counterparty_name="Voorbeeld Lease B.V.",
                counterparty_iban=IBAN,
                description="Lease september",
            ),
        ]
    )
    await db.commit()


async def _rule(client: AsyncClient, pattern: str, field: str = "counterparty_iban") -> int:
    created = await client.post(
        "/api/v1/rules",
        json={"pattern": pattern, "match_field": field, "category_id": "cat_transport", "priority": 100},
    )
    assert created.status_code == 201, created.text
    return int(created.json()["rule"]["id"])


async def _listed(client: AsyncClient, rule_id: int) -> dict:
    rows = (await client.get("/api/v1/rules")).json()
    return next(row for row in rows if row["id"] == rule_id)


@pytest.mark.asyncio
async def test_one_plain_iban_gets_the_most_recent_name(client: AsyncClient, db_session: AsyncSession) -> None:
    await _seed(db_session)
    rule_id = await _rule(client, IBAN)
    row = await _listed(client, rule_id)
    assert row["single_iban"] is True
    # Case 2: two spellings, the most recent wins and the older one is not listed beside it.
    assert row["counterparty_name"] == "Voorbeeld Lease B.V."


@pytest.mark.asyncio
async def test_a_number_nobody_has_paid_yet_is_a_finding_and_not_a_name(client: AsyncClient) -> None:
    rule_id = await _rule(client, "NL20INGB0001234567")
    row = await _listed(client, rule_id)
    # Case 3: Balance looked and found nothing — the screen may say so.
    assert row["single_iban"] is True
    assert row["counterparty_name"] is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "pattern",
    [
        f"(?i){IBAN}|NL91ABNA0417164300",  # two parties
        "^NL\\d\\dRABO",  # every Rabobank account
        "0123456789",  # a fragment, without country and bank
    ],
)
async def test_a_pattern_that_is_more_than_one_number_gets_no_lookup(
    client: AsyncClient, db_session: AsyncSession, pattern: str
) -> None:
    await _seed(db_session)
    rule_id = await _rule(client, pattern)
    row = await _listed(client, rule_id)
    # Case 4: no lookup and nothing to say — the alternation names the same number the ledger
    # knows, and still gets no name, because the rule is more than that number.
    assert row["single_iban"] is False
    assert row["counterparty_name"] is None
    assert row["pattern"] == pattern


@pytest.mark.asyncio
async def test_a_rule_on_the_other_fields_never_looks_up_a_name(client: AsyncClient, db_session: AsyncSession) -> None:
    await _seed(db_session)
    rule_id = await _rule(client, IBAN, field="description")
    row = await _listed(client, rule_id)
    assert row["single_iban"] is False
    assert row["counterparty_name"] is None


@pytest.mark.asyncio
async def test_a_pasted_number_is_stored_the_way_the_ledger_stores_it(client: AsyncClient, db_session: AsyncSession) -> None:
    await _seed(db_session)
    # Pasted from a banking app: grouped in fours, lower case, with the form's own prefix.
    rule_id = await _rule(client, "(?i)nl44 rabo 0123 4567 89")
    row = await _listed(client, rule_id)
    assert row["pattern"] == IBAN
    assert row["counterparty_name"] == "Voorbeeld Lease B.V."
    # And the same on an edit that hands in the spaced form again.
    patched = await client.patch(f"/api/v1/rules/{rule_id}", json={"pattern": "NL44 RABO 0123 4567 89"})
    assert patched.status_code == 200, patched.text
    assert patched.json()["rule"]["pattern"] == IBAN
    # A pattern with regex in it is the reader's and stays exactly as typed.
    patched = await client.patch(f"/api/v1/rules/{rule_id}", json={"pattern": "(?i)nl44rabo|nl91abna"})
    assert patched.json()["rule"]["pattern"] == "(?i)nl44rabo|nl91abna"


@pytest.mark.asyncio
@pytest.mark.parametrize("field", ["pattern", "match_field", "priority", "is_active"])
async def test_a_field_a_rule_cannot_be_without_is_refused_as_null(client: AsyncClient, field: str) -> None:
    """#1801: a PATCH may leave these four out but not set one to null, as the create schema
    requires them. `pattern: null` on an IBAN rule reached `plain_iban(None)`, a 500; the other
    three were a 409 from the database. The fields a rule may be without (`category_id` and the two
    amount bounds) still take a null, which is how the form clears them."""
    rule_id = await _rule(client, IBAN)
    before = await _listed(client, rule_id)

    resp = await client.patch(f"/api/v1/rules/{rule_id}", json={field: None})

    assert resp.status_code == 422, resp.text
    assert await _listed(client, rule_id) == before, "a refused edit changes nothing"
