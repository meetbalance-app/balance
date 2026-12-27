"""The duplicates screen and the import counter must answer with the same rule.

`services/duplicate_pairs.same_movement` exists so that the screen, the import's "how many of these
were already here" line and the repair script cannot say different things about the same two rows.
Its docstring says so and so does the commit that introduced it — but the endpoint kept a full
private restatement of the predicate, with its own `_not_reviewed`, its own `_descriptions_match`
and its own tolerance constant (#903).

NO NUMBER WAS WRONG WHILE THE TWO COPIES AGREED. That is exactly how long a second copy agrees,
which is why this is a test rather than a note.

WHAT THIS FILE DOES, and why it is not a tautology once the endpoint imports the rule: it builds
the pair set TWICE — once by asking the endpoint, once by asking `same_movement` directly — and
demands they be identical. Probed on the code it replaces by changing ONLY the service's tolerance:
the endpoint kept its own 0.02, the two answers diverged, and this file went red. After the change
the same mutation moves both, and it stays green. A test that cannot be made to disagree is the
outcome being bought here.

THE LEDGER holds one pair down each branch of the predicate, because a divergence in either would
otherwise be invisible:
  * IBAN path — same IBAN, one day apart, identical descriptions.
  * NAME path — no IBAN, same name, the SAME booking date, identical descriptions.
and four rows that must be rejected, one per exclusion the rule carries.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import transactions as txn_endpoints
from app.models.account import Account
from app.models.transaction import Transaction
from app.services.duplicate_pairs import same_movement

DAY = date(2026, 3, 10)


def _txn(tid: str, **kw: object) -> Transaction:
    base: dict = {
        "account_id": "acc_dup",
        "booking_date": DAY,
        "value_date": DAY,
        "amount": -42.50,
        "currency": "EUR",
        "counterparty_name": "Bakkerij Vermeer",
        "counterparty_iban": None,
        "description": "Order 8891",
        "is_internal_transfer": False,
        "is_manual_override": False,
        "duplicate_of_id": None,
    }
    base.update(kw)
    return Transaction(id=tid, **base)


async def _seed(db: AsyncSession) -> None:
    db.add(
        Account(
            id="acc_dup",
            iban="NL90ABNA0123456700",
            name="Current",
            balance=0.0,
            currency="EUR",
            is_active=True,
            is_manual=False,
        )
    )
    await db.flush()
    db.add_all(
        [
            # THE IBAN PAIR — one day apart is inside the band.
            _txn("dup_iban_a", counterparty_iban="NL11RABO0999999901", amount=-88.00),
            _txn(
                "dup_iban_b",
                counterparty_iban="NL11RABO0999999901",
                amount=-88.00,
                booking_date=DAY + timedelta(days=1),
                value_date=DAY + timedelta(days=1),
            ),
            # THE NAME PAIR — no IBAN, so the date must match exactly.
            _txn("dup_name_a"),
            _txn("dup_name_b"),
            # REJECTED: descriptions differ. An absent or different description is not evidence.
            _txn("no_desc_a", amount=-19.95, description="Invoice 1"),
            _txn("no_desc_b", amount=-19.95, description="Invoice 2"),
            # REJECTED: two days apart on the IBAN path.
            _txn("no_far_a", counterparty_iban="NL11RABO0999999902", amount=-31.00),
            _txn(
                "no_far_b",
                counterparty_iban="NL11RABO0999999902",
                amount=-31.00,
                booking_date=DAY + timedelta(days=2),
                value_date=DAY + timedelta(days=2),
            ),
            # REJECTED: internal transfers are supposed to exist twice.
            _txn("no_int_a", amount=-500.0, description="Naar spaarrekening", is_internal_transfer=True),
            _txn("no_int_b", amount=-500.0, description="Naar spaarrekening", is_internal_transfer=True),
            # REJECTED: the reader already dismissed this one.
            _txn("no_rev_a", amount=-12.34, description="Kiosk", tags=["duplicate-reviewed"]),
            _txn("no_rev_b", amount=-12.34, description="Kiosk"),
        ]
    )
    await db.flush()


async def _pairs_from_the_rule(db: AsyncSession) -> set[tuple[str, str]]:
    """The pair set as `same_movement` defines it — the service's answer, not the endpoint's."""
    t1 = Transaction.__table__.alias("t1")
    t2 = Transaction.__table__.alias("t2")
    rows = (
        await db.execute(
            select(t1.c.id, t2.c.id).where(same_movement(t1, t2), t1.c.id < t2.c.id)
        )
    ).all()
    return {(str(a), str(b)) for a, b in rows}


@pytest.mark.asyncio
async def test_the_screen_and_the_rule_return_the_same_pairs(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed(db_session)
    txn_endpoints._invalidate_duplicate_cache()  # the endpoint caches for ten minutes

    response = await client.get("/api/v1/transactions/duplicate-suspects")
    assert response.status_code == 200, response.text
    groups = [
        {str(t["id"]) for t in group}
        for group in response.json()["groups"]
    ]
    mine = [g for g in groups if all(i.startswith(("dup_", "no_")) for i in g)]

    assert {frozenset(g) for g in mine} == {
        frozenset({"dup_iban_a", "dup_iban_b"}),
        frozenset({"dup_name_a", "dup_name_b"}),
    }, f"the screen's groups over this ledger: {mine}"

    # THE SAME QUESTION, ASKED OF THE SERVICE. Any divergence between the two definitions shows up
    # here as a pair one side has and the other does not.
    from_rule = {p for p in await _pairs_from_the_rule(db_session) if p[0].startswith(("dup_", "no_"))}
    assert from_rule == {("dup_iban_a", "dup_iban_b"), ("dup_name_a", "dup_name_b")}, (
        f"`same_movement` over this ledger: {sorted(from_rule)}"
    )

    screen_pairs = {
        tuple(sorted(g)) for g in mine if len(g) == 2
    }
    assert screen_pairs == from_rule, (
        "the screen and the service disagree about the same ledger — two definitions have drifted: "
        f"screen={sorted(screen_pairs)} rule={sorted(from_rule)}"
    )
