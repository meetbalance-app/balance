"""The duplicate screen states how many duplicates there are, not how many it can carry.

The badge on the transactions screen counted the groups in the response body. The response body
came from a pair query that stopped at 500 rows, in whatever order the planner produced, and the
answer was then cached for ten minutes. A tester read 493 off that badge. Nothing on the screen —
and nothing in the endpoint's own description — said whether 493 was a measurement or a ceiling,
on the one surface whose whole job is telling someone their money might be counted twice.

These pin the three properties that make the number readable again: the total is counted over
every pair rather than over the carried groups, hitting the scan's own bound is reported instead
of hidden, and the order is deterministic so two runs can be compared.

The fourth test is the description wildcard: `_descriptions_match` used to return true when
EITHER side was NULL, so a row without a description matched any same-amount, same-IBAN row
within a day — while the endpoint's documented predicate says the descriptions must match.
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

IBAN = "NL91ABNA0417164300"

#: "use the same description as the first row" — distinct from a deliberate None.
_SAME = object()


async def _account(db: AsyncSession) -> Account:
    account = (await db.execute(select(Account).limit(1))).scalar_one_or_none()
    if account is None:
        account = Account(
            id="acc_dupbounds", name="Duplicates", iban="NL01BANK0000000009", balance=0.0
        )
        db.add(account)
        await db.flush()
    return account


async def _pair(
    db: AsyncSession,
    tag: str,
    *,
    day: date,
    amount: float = -12.5,
    description: str | None = "Naam: Kiosk | Omschrijving: Koffie",
    second_description: str | None | object = _SAME,
    iban: str | None = IBAN,
) -> None:
    """Two rows the detector should pair: same account, IBAN, amount and day.

    `second_description` needs a sentinel rather than a `None` default: `None` is a value a test
    deliberately passes (a bank that sent no description), and `or description` would quietly turn
    it back into the first one — which is how the first draft of the wildcard test passed against
    the unpatched code.
    """
    account = await _account(db)
    second = description if second_description is _SAME else second_description
    for index, text in enumerate((description, second)):
        db.add(
            Transaction(
                id=f"txn_dup_{tag}_{index}",
                account_id=account.id,
                booking_date=day,
                amount=amount,
                currency="EUR",
                counterparty_name="Kiosk",
                counterparty_iban=iban,
                description=text,
            )
        )
    await db.commit()


@pytest.fixture(autouse=True)
def _cold_cache():
    """The endpoint caches its answer for ten minutes; every test here needs a fresh scan."""
    txn_endpoints._invalidate_duplicate_cache()
    yield
    txn_endpoints._invalidate_duplicate_cache()


@pytest.mark.asyncio
async def test_the_total_counts_groups_the_response_does_not_carry(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The number on the badge is the count, not the size of the payload behind it."""
    monkeypatch.setattr(txn_endpoints, "_DUP_MAX_GROUPS", 2)
    start = date(2026, 2, 1)
    for i in range(5):
        await _pair(db_session, f"count{i}", day=start + timedelta(days=i), amount=-10.0 - i)

    body = (await client.get("/api/v1/transactions/duplicate-suspects")).json()

    assert body["total_groups"] >= 5
    assert body["returned_groups"] == 2
    assert len(body["groups"]) == 2
    # The whole defect in one assertion: counting what came back understates the truth.
    assert body["returned_groups"] < body["total_groups"]


@pytest.mark.asyncio
async def test_a_scan_that_hit_its_bound_says_so(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`truncated` is what turns "493" into "more than 493" on the screen."""
    monkeypatch.setattr(txn_endpoints, "_DUP_MAX_PAIRS", 2)
    start = date(2026, 3, 1)
    for i in range(4):
        await _pair(db_session, f"trunc{i}", day=start + timedelta(days=i), amount=-20.0 - i)

    body = (await client.get("/api/v1/transactions/duplicate-suspects")).json()

    assert body["truncated"] is True


@pytest.mark.asyncio
async def test_an_untruncated_scan_does_not_claim_to_be_truncated(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _pair(db_session, "clean", day=date(2026, 4, 1), amount=-33.0)

    body = (await client.get("/api/v1/transactions/duplicate-suspects")).json()

    assert body["truncated"] is False
    assert body["returned_groups"] == body["total_groups"]


@pytest.mark.asyncio
async def test_a_missing_description_is_not_a_wildcard(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Two unrelated payments to one counterparty, one of which the bank sent without a
    description. Absence is not evidence of sameness, and it used to be treated as proof."""
    await _pair(
        db_session,
        "nulldesc",
        day=date(2026, 5, 1),
        amount=-44.0,
        description="Naam: Kiosk | Omschrijving: Krant",
        second_description=None,
    )

    body = (await client.get("/api/v1/transactions/duplicate-suspects")).json()
    paired = {t["id"] for group in body["groups"] for t in group}

    assert "txn_dup_nulldesc_0" not in paired
    assert "txn_dup_nulldesc_1" not in paired


@pytest.mark.asyncio
async def test_two_runs_return_the_same_groups_in_the_same_order(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Without an ORDER BY the surviving subset was whatever the planner produced that time, and
    then it was frozen for ten minutes — so the screen could disagree with itself between runs."""
    start = date(2026, 6, 1)
    for i in range(4):
        await _pair(db_session, f"order{i}", day=start + timedelta(days=i), amount=-50.0 - i)

    first = (await client.get("/api/v1/transactions/duplicate-suspects")).json()
    txn_endpoints._invalidate_duplicate_cache()
    second = (await client.get("/api/v1/transactions/duplicate-suspects")).json()

    ids = lambda body: [[t["id"] for t in group] for group in body["groups"]]  # noqa: E731
    assert ids(first) == ids(second)
    # Newest first, so the reader meets the duplicates they are most likely to remember.
    dates = [group[0]["booking_date"] for group in second["groups"]]
    assert dates == sorted(dates, reverse=True)
