"""A rule write reaches the transactions already in the ledger.

Before this, `POST`/`PATCH`/`DELETE /api/v1/rules` committed a `Rule` row and returned: the
engine met the rule only on the next sync, up to `SYNC_INTERVAL_HOURS` later. A tester made a
mistake in a rule, corrected the category, and nothing moved — which is what these tests pin.

What must NOT move is the other half of the promise: a row the reader categorised by hand, or
locked, is never overwritten by a rule.
"""
from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import rules as rules_endpoints
from app.models.account import Account
from app.models.transaction import Transaction


async def _seed(
    db: AsyncSession,
    *,
    counterparty: str = "Zorgverzekeraar",
    description: str = "Naam: Zorgverzekeraar | Omschrijving: Premie maart",
    manual: bool = False,
    locked: bool = False,
    txn_id: str = "txn_reapply_1",
) -> Transaction:
    account = (await db.execute(select(Account).limit(1))).scalar_one_or_none()
    if account is None:
        account = Account(id="acc_reapply", name="Reapply", iban="NL01BANK0000000001", balance=0.0)
        db.add(account)
        await db.flush()
    txn = Transaction(
        id=txn_id,
        account_id=account.id,
        booking_date=date(2026, 3, 1),
        amount=-142.5,
        currency="EUR",
        counterparty_name=counterparty,
        description=description,
        is_manual_override=manual,
        is_locked_by_user=locked,
    )
    db.add(txn)
    await db.commit()
    return txn


@pytest.mark.asyncio
async def test_creating_a_rule_files_the_transactions_it_already_matches(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed(db_session, txn_id="txn_reapply_create")

    created = await client.post(
        "/api/v1/rules",
        json={
            "pattern": r"zorgverzekeraar",
            "match_field": "counterparty_name",
            "category_id": "cat_fixed_costs",
            "priority": 100,
        },
    )
    assert created.status_code == 201
    body = created.json()
    assert body["matched"] >= 1
    assert body["recategorized"] >= 1

    row = await db_session.get(Transaction, "txn_reapply_create")
    assert row is not None
    await db_session.refresh(row)
    assert row.category_id == "cat_fixed_costs"


@pytest.mark.asyncio
async def test_correcting_a_rules_category_moves_the_transactions_with_it(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The tester's exact report: the rule is wrong, he fixes it, the rows must follow."""
    await _seed(db_session, txn_id="txn_reapply_patch")

    created = await client.post(
        "/api/v1/rules",
        json={
            "pattern": r"zorgverzekeraar",
            "match_field": "counterparty_name",
            "category_id": "cat_groceries",
            "priority": 100,
        },
    )
    assert created.status_code == 201
    rule_id = created.json()["rule"]["id"]

    row = await db_session.get(Transaction, "txn_reapply_patch")
    assert row is not None
    await db_session.refresh(row)
    assert row.category_id == "cat_groceries"

    patched = await client.patch(
        f"/api/v1/rules/{rule_id}", json={"category_id": "cat_fixed_costs"}
    )
    assert patched.status_code == 200
    assert patched.json()["recategorized"] >= 1

    await db_session.refresh(row)
    assert row.category_id == "cat_fixed_costs"


@pytest.mark.asyncio
async def test_narrowing_a_rules_pattern_releases_the_rows_it_no_longer_matches(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Both sides of an edit: the OLD pattern's rows have to be re-derived too, or a row keeps a
    category assigned by a rule that no longer reaches it."""
    await _seed(db_session, txn_id="txn_reapply_narrow")

    created = await client.post(
        "/api/v1/rules",
        json={
            "pattern": r"zorgverzekeraar",
            "match_field": "counterparty_name",
            "category_id": "cat_fixed_costs",
            "priority": 100,
        },
    )
    rule_id = created.json()["rule"]["id"]
    row = await db_session.get(Transaction, "txn_reapply_narrow")
    assert row is not None
    await db_session.refresh(row)
    assert row.category_id == "cat_fixed_costs"

    narrowed = await client.patch(
        f"/api/v1/rules/{rule_id}", json={"pattern": r"iets\s+heel\s+anders"}
    )
    assert narrowed.status_code == 200

    await db_session.refresh(row)
    assert row.category_id != "cat_fixed_costs"


@pytest.mark.asyncio
async def test_deleting_a_rule_releases_the_rows_it_had_claimed(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed(db_session, txn_id="txn_reapply_delete")

    created = await client.post(
        "/api/v1/rules",
        json={
            "pattern": r"zorgverzekeraar",
            "match_field": "counterparty_name",
            "category_id": "cat_fixed_costs",
            "priority": 100,
        },
    )
    rule_id = created.json()["rule"]["id"]
    row = await db_session.get(Transaction, "txn_reapply_delete")
    assert row is not None
    await db_session.refresh(row)
    assert row.category_id == "cat_fixed_costs"

    deleted = await client.delete(f"/api/v1/rules/{rule_id}")
    assert deleted.status_code == 200

    await db_session.refresh(row)
    assert row.category_id != "cat_fixed_costs"


async def _rule(client: AsyncClient, pattern: str, priority: int = 100) -> int:
    created = await client.post(
        "/api/v1/rules",
        json={
            "pattern": pattern,
            "match_field": "counterparty_name",
            "category_id": "cat_fixed_costs",
            "priority": priority,
        },
    )
    assert created.status_code == 201, created.text
    return int(created.json()["rule"]["id"])


@pytest.mark.asyncio
async def test_a_delete_says_how_many_rows_it_gave_back(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """#2056: the delete answers what it re-filed, as a save does — the screen says it."""
    filed = [await _seed(db_session, txn_id=f"txn_delete_says_{n}") for n in (1, 2)]
    by_hand = await _seed(db_session, manual=True, txn_id="txn_delete_says_by_hand")
    by_hand.category_id = "cat_groceries"
    await db_session.commit()
    rule_id = await _rule(client, r"zorgverzekeraar")
    for row in filed:
        await db_session.refresh(row)
        assert row.category_id == "cat_fixed_costs"

    deleted = await client.delete(f"/api/v1/rules/{rule_id}")

    assert deleted.status_code == 200, deleted.text
    assert (deleted.json()["matched"], deleted.json()["recategorized"]) == (2, 2)
    assert deleted.json()["timed_out"] is False
    for row in filed:
        await db_session.refresh(row)
        assert row.category_id != "cat_fixed_costs"
    await db_session.refresh(by_hand)
    assert by_hand.category_id == "cat_groceries"


@pytest.mark.asyncio
async def test_a_delete_another_rule_covers_moves_nothing(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    rows = [await _seed(db_session, txn_id=f"txn_delete_covered_{n}") for n in (1, 2)]
    higher = await _rule(client, r"zorgverzekeraar", priority=100)
    await _rule(client, r"zorgverzek", priority=50)

    deleted = await client.delete(f"/api/v1/rules/{higher}")

    assert deleted.status_code == 200, deleted.text
    assert (deleted.json()["matched"], deleted.json()["recategorized"]) == (2, 0)
    for row in rows:
        await db_session.refresh(row)
        assert row.category_id == "cat_fixed_costs"


@pytest.mark.asyncio
async def test_a_delete_of_a_rule_that_reached_nothing_says_nothing_moved(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed(db_session, txn_id="txn_delete_unreached")
    rule_id = await _rule(client, r"iets\s+heel\s+anders")

    deleted = await client.delete(f"/api/v1/rules/{rule_id}")

    assert deleted.status_code == 200, deleted.text
    assert (deleted.json()["matched"], deleted.json()["recategorized"]) == (0, 0)
    assert deleted.json()["timed_out"] is False


@pytest.mark.asyncio
async def test_a_delete_that_runs_out_of_time_says_so_with_no_count(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Out of time is not "nothing moved" (#2025): nothing was counted, and the answer says so."""
    await _seed(db_session, txn_id="txn_delete_out_of_time")
    rule_id = await _rule(client, r"zorgverzekeraar")

    def held(*args: Any) -> set[str]:
        args[-1].wait(5)  # the stop the endpoint sets when it stops waiting
        return set()

    monkeypatch.setattr(rules_endpoints, "_ids_matching", held)
    monkeypatch.setattr(rules_endpoints, "_REAPPLY_SCAN_TIMEOUT_SECONDS", 0.05)

    deleted = await client.delete(f"/api/v1/rules/{rule_id}")

    assert deleted.status_code == 200, deleted.text
    assert deleted.json() == {"matched": 0, "recategorized": 0, "timed_out": True}


@pytest.mark.asyncio
async def test_a_hand_filed_row_is_never_moved_by_a_rule_write(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The guard that makes the re-apply safe to run without asking."""
    manual = await _seed(
        db_session, manual=True, txn_id="txn_reapply_manual"
    )
    manual.category_id = "cat_groceries"
    locked = await _seed(db_session, locked=True, txn_id="txn_reapply_locked")
    locked.category_id = "cat_groceries"
    await db_session.commit()

    created = await client.post(
        "/api/v1/rules",
        json={
            "pattern": r"zorgverzekeraar",
            "match_field": "counterparty_name",
            "category_id": "cat_fixed_costs",
            "priority": 100,
        },
    )
    assert created.status_code == 201

    await db_session.refresh(manual)
    await db_session.refresh(locked)
    assert manual.category_id == "cat_groceries"
    assert locked.category_id == "cat_groceries"


@pytest.mark.asyncio
async def test_matched_and_recategorized_are_two_different_numbers(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """A rule that changes nothing still reports what it reaches — otherwise `0` reads as failure
    when it means "they were already filed there"."""
    await _seed(db_session, txn_id="txn_reapply_idempotent")

    first = await client.post(
        "/api/v1/rules",
        json={
            "pattern": r"zorgverzekeraar",
            "match_field": "counterparty_name",
            "category_id": "cat_fixed_costs",
            "priority": 100,
        },
    )
    rule_id = first.json()["rule"]["id"]

    again = await client.patch(f"/api/v1/rules/{rule_id}", json={"priority": 101})
    assert again.status_code == 200
    assert again.json()["matched"] >= 1
    assert again.json()["recategorized"] == 0
