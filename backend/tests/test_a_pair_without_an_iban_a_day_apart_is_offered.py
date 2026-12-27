"""#1830 — two rows without an IBAN, one day apart, are offered as a possible duplicate.

WHAT WAS WRONG. The duplicates screen's exact rule (`duplicate_pairs.same_movement`) pairs two rows
that name the same IBAN within a day either side, but two rows that name no IBAN only on the same
booking date. Bank data from the United States and Canada (SimpleFIN, OFX) names no IBAN, and a
payment the bank lists twice — pending, then booked a day later — was never offered. The import's
rule (`same_booking`) does compare across days, but only rows that did not arrive together.

WHAT HOLDS NOW. The screen also offers two rows that name no IBAN, the same counterparty and the
same description, with amounts within the duplicate band, one day apart: the name path with the
IBAN path's day. It offers them and nothing more: the reader decides. The exact rule itself, which
the repair of a statement imported twice hides by and the double-import notice counts by, is
unchanged, so two real equal purchases on two days are never hidden without the reader.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import transactions as txn_endpoints
from app.core.timezone import today_local
from app.models.account import Account
from app.models.transaction import Transaction
from app.services import duplicate_import


def _row(tid: str, day: date, **kw: object) -> Transaction:
    base: dict[str, object] = {
        "account_id": "acc_card",
        "booking_date": day,
        "value_date": day,
        "amount": -4.75,
        "currency": "USD",
        "counterparty_name": "Blue Bottle Coffee",
        "counterparty_iban": None,
        "description": "Card purchase",
        "is_internal_transfer": False,
        "is_manual_override": False,
        "duplicate_of_id": None,
    }
    base.update(kw)
    return Transaction(id=tid, **base)


async def _card(db: AsyncSession, rows: list[Transaction]) -> None:
    db.add(
        Account(
            id="acc_card",
            # A SimpleFIN account: its uid stands where an IBAN goes (`simplefin_sync`).
            iban="11111111-2222-5333-8444-777777777777",
            name="Visa",
            balance=0.0,
            currency="USD",
            is_active=True,
            is_manual=False,
        )
    )
    await db.flush()
    db.add_all(rows)
    await db.commit()
    txn_endpoints._invalidate_duplicate_cache()  # the screen caches its answer for ten minutes


async def _offered(client: AsyncClient) -> set[frozenset[str]]:
    response = await client.get("/api/v1/transactions/duplicate-suspects")
    assert response.status_code == 200, response.text
    return {frozenset(str(t["id"]) for t in group) for group in response.json()["groups"]}


@pytest.mark.parametrize(
    "amounts",
    [(-4.75, -4.75), (-64.21, -64.20)],
    ids=["the same amount", "a cent apart, pending then booked"],
)
async def test_two_rows_without_an_iban_a_day_apart_are_offered(
    client: AsyncClient, db_session: AsyncSession, amounts: tuple[float, float]
) -> None:
    """THE ACCEPTANCE LINE. Two synced rows, which the import's rule never compares with each other."""
    day = today_local() - timedelta(days=10)
    await _card(
        db_session,
        [_row("sfin_a", day, amount=amounts[0]), _row("sfin_b", day + timedelta(days=1), amount=amounts[1])],
    )

    assert frozenset({"sfin_a", "sfin_b"}) in await _offered(client)


async def test_it_is_offered_and_not_hidden(client: AsyncClient, db_session: AsyncSession) -> None:
    """Two real coffees on two days look exactly like this. The screen asks; nothing hides them: the
    repair of a statement imported twice leaves them alone, and the notice does not count them."""
    day = today_local() - timedelta(days=10)
    await _card(db_session, [_row("sfin_a", day), _row("sfin_b", day + timedelta(days=1))])

    assert frozenset({"sfin_a", "sfin_b"}) in await _offered(client)

    plan = await duplicate_import.plan(db_session, same_moment_too=True)
    assert plan.pairs == 0 and plan.hide == {}
    assert (await duplicate_import.measure_count(db_session)).pairs == 0
    hidden = await db_session.execute(select(Transaction.id).where(Transaction.duplicate_of_id.is_not(None)))
    assert hidden.scalars().all() == []


async def test_only_one_day_and_only_the_same_counterparty_and_description(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    day = today_local() - timedelta(days=20)
    await _card(
        db_session,
        [
            # Two days apart: outside the day the IBAN path allows too.
            _row("far_a", day, amount=-9.10),
            _row("far_b", day + timedelta(days=2), amount=-9.10),
            # Another description: an absent or different description is no evidence.
            _row("desc_a", day, amount=-7.30, description="Card purchase 1"),
            _row("desc_b", day + timedelta(days=1), amount=-7.30, description="Card purchase 2"),
            # Another counterparty.
            _row("name_a", day, amount=-5.55, counterparty_name="Blue Bottle Coffee"),
            _row("name_b", day + timedelta(days=1), amount=-5.55, counterparty_name="Philz Coffee"),
            # An IBAN on one side: the IBAN path's question, not this one.
            _row("iban_a", day, amount=-3.20, counterparty_iban="NL11RABO0999999901"),
            _row("iban_b", day + timedelta(days=1), amount=-3.20),
        ],
    )

    offered = await _offered(client)

    assert not any(group & {"far_a", "desc_a", "name_a", "iban_a"} for group in offered), offered
