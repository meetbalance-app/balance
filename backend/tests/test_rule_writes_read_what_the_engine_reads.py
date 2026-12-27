"""A rule write reaches the rows the engine reaches, says so when it ran out of time, and the rules
Balance ships are not counted as the reader's (#2025).

Saving a rule re-files the rows it matches, but that scan read only the stored description, while
the engine and the rule tester also read it the way the screen shows it: a bank that cuts the text
mid-word stores "Monthly Su | bscription". Saving said "Nothing moved", an edit left the old
category, a delete left it on the rows, and the next sync re-files only the rows it touched.

A scan that ran out of time answered the same "Nothing moved"; it now answers `timed_out`, and the
next sync re-files the whole table once. The overview's "Your rules" counted the ten Balance ships.
"""
from __future__ import annotations

from datetime import date
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import rules as rules_endpoints
from app.core.timezone import now_utc
from app.models.account import Account
from app.models.category import Category
from app.models.rule import Rule
from app.models.transaction import Transaction
from app.services import categorization, shipped_rules, simplefin_sync
from app.services.categorization_governance import sorting_overview

pytestmark = pytest.mark.asyncio

# Three ways a bank cuts "Monthly Subscription" at its column: the screen glues each back.
WRAPPED = (
    "Naam: Streamco | Omschrijving: Monthly Su | bscription",
    "Naam: Streamco | Omschrijving: Monthly Subscr | iption",
    "Naam: Streamco | Omschrijving: Mon | thly Subscription",
)
RULE = {"pattern": "monthly subscription", "match_field": "description", "priority": 50}


async def _wrapped_rows(db: AsyncSession) -> list[str]:
    db.add(Account(id="acc_wrapped", iban="NL01TEST0000002025", name="Wrapped", balance=0.0,
                   currency="EUR", is_active=True, is_manual=False))
    ids = [f"wrapped_{n}" for n in range(len(WRAPPED))]
    for txn_id, description in zip(ids, WRAPPED, strict=True):
        db.add(Transaction(id=txn_id, account_id="acc_wrapped", booking_date=date(2026, 3, 1),
                           amount=-12.99, currency="EUR", counterparty_name="Streamco", description=description))
    await db.commit()
    return ids


async def _categories(db: AsyncSession, ids: list[str]) -> list[str | None]:
    db.expire_all()
    rows = (await db.execute(select(Transaction.id, Transaction.category_id).where(Transaction.id.in_(ids)))).all()
    return [category for _, category in sorted(rows)]


async def test_a_rule_files_the_wrapped_rows_and_a_delete_gives_them_back(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    ids = await _wrapped_rows(db_session)

    created = await client.post("/api/v1/rules", json={**RULE, "category_id": "cat_fixed_costs"})

    assert created.status_code == 201
    assert (created.json()["matched"], created.json()["recategorized"]) == (3, 3)
    assert await _categories(db_session, ids) == ["cat_fixed_costs"] * 3

    deleted = await client.delete(f"/api/v1/rules/{created.json()['rule']['id']}")

    assert deleted.status_code == 200
    assert "cat_fixed_costs" not in await _categories(db_session, ids)


async def test_an_edit_moves_the_wrapped_rows_with_it(client: AsyncClient, db_session: AsyncSession) -> None:
    ids = await _wrapped_rows(db_session)
    created = await client.post("/api/v1/rules", json={**RULE, "category_id": "cat_fixed_costs"})
    assert created.status_code == 201

    patched = await client.patch(f"/api/v1/rules/{created.json()['rule']['id']}", json={"category_id": "cat_groceries"})

    assert patched.status_code == 200
    assert patched.json()["recategorized"] == 3
    assert await _categories(db_session, ids) == ["cat_groceries"] * 3


def _out_of_time(monkeypatch: pytest.MonkeyPatch) -> None:
    """A scan that holds until the wait is over, as a slow pattern on a large ledger does."""

    def held(*args: Any) -> set[str]:
        args[-1].wait(5)  # the stop the endpoint sets when it stops waiting
        return set()

    monkeypatch.setattr(rules_endpoints, "_ids_matching", held)
    monkeypatch.setattr(rules_endpoints, "_REAPPLY_SCAN_TIMEOUT_SECONDS", 0.05)


async def test_a_save_in_time_says_it_did_not_run_out(client: AsyncClient, db_session: AsyncSession) -> None:
    await _wrapped_rows(db_session)

    created = await client.post("/api/v1/rules", json={**RULE, "category_id": "cat_fixed_costs"})

    assert created.json()["timed_out"] is False
    assert await categorization.rows_to_refile(db_session, {"wrapped_0"}) == {"wrapped_0"}


async def test_a_save_that_runs_out_of_time_says_so_and_owes_the_next_sync_a_full_pass(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _wrapped_rows(db_session)
    _out_of_time(monkeypatch)

    created = await client.post("/api/v1/rules", json={**RULE, "category_id": "cat_fixed_costs"})

    assert created.status_code == 201
    assert created.json()["timed_out"] is True
    assert await categorization.rows_to_refile(db_session, {"wrapped_0"}) is None, "the next sync re-files only what it touched"

    # Any pass over the whole table re-files those rows, and settles what was owed.
    await categorization.recategorize_all(db_session, refresh_subscriptions=False)

    assert await categorization.rows_to_refile(db_session, {"wrapped_0"}) == {"wrapped_0"}


async def test_a_delete_that_runs_out_of_time_owes_the_pass_too(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _wrapped_rows(db_session)
    created = await client.post("/api/v1/rules", json={**RULE, "category_id": "cat_fixed_costs"})
    _out_of_time(monkeypatch)

    deleted = await client.delete(f"/api/v1/rules/{created.json()['rule']['id']}")

    assert deleted.status_code == 200
    assert await categorization.rows_to_refile(db_session, set()) is None


async def test_a_full_pass_keeps_a_debt_that_arrived_while_it_walked(db_session: AsyncSession) -> None:
    """A rule saved during a pass over the whole table may come after that pass read the rules."""
    await categorization.owe_full_refile(db_session)
    real = categorization.apply_categorization

    async def meanwhile(*args: Any, **kwargs: Any) -> int:
        await categorization.owe_full_refile(db_session)
        return await real(*args, **kwargs)

    await _wrapped_rows(db_session)
    with patch.object(categorization, "apply_categorization", meanwhile):
        await categorization.recategorize_all(db_session, refresh_subscriptions=False)

    assert await categorization.rows_to_refile(db_session, set()) is None


async def test_a_simplefin_sync_runs_the_owed_pass_over_the_whole_table(db_session: AsyncSession) -> None:
    await categorization.owe_full_refile(db_session)
    recategorize = AsyncMock(return_value=0)
    with (
        patch("app.services.categorization.recategorize_all", recategorize),
        patch("app.services.recurring_expenses._refresh_flags", AsyncMock(return_value={})),
        patch("app.services.recurring_expenses.sync_subscription_profiles", AsyncMock(return_value=0)),
        patch("app.services.category_memory.bootstrap_from_consistent_history", AsyncMock(return_value=None)),
    ):
        await simplefin_sync._categorise(db_session, since=now_utc())

    assert recategorize.await_count == 1
    assert recategorize.await_args is not None
    assert recategorize.await_args.kwargs["transaction_ids"] is None


async def _shipped_and_own(db: AsyncSession) -> None:
    """The ten as Balance ships them, one of them changed by the reader, and two of the reader's own."""
    present = set((await db.execute(select(Category.id))).scalars())
    db.add_all(Category(id=s.category_id, name=s.category_id) for s in shipped_rules.SHIPPED_RULES
               if s.category_id not in present)
    await db.flush()
    for shipped in shipped_rules.SHIPPED_RULES:
        changed = shipped.category_id == "cat_clothing"
        db.add(Rule(pattern=shipped.pattern, match_field=shipped.match_field, category_id=shipped.category_id,
                    priority=shipped.priority + (1 if changed else 0), is_active=True))
    db.add(Rule(pattern="streamco", match_field="counterparty_name", category_id="cat_fixed_costs",
                priority=50, is_active=True))
    db.add(Rule(pattern="old gym", match_field="counterparty_name", category_id="cat_fixed_costs",
                priority=50, is_active=False))
    await db.commit()


async def test_the_overview_counts_only_the_readers_own_rules(db_session: AsyncSession) -> None:
    await _shipped_and_own(db_session)

    overview = await sorting_overview(db_session)

    assert overview["rules"] == 2, "the changed shipped rule and the reader's active one, not Balance's nine"


async def test_the_rules_list_marks_balances_own(client: AsyncClient, db_session: AsyncSession) -> None:
    await _shipped_and_own(db_session)

    listed = (await client.get("/api/v1/rules")).json()

    shipped = sorted(rule["pattern"] for rule in listed if rule["shipped"])
    clothing = next(s for s in shipped_rules.SHIPPED_RULES if s.category_id == "cat_clothing")
    assert shipped == sorted(s.pattern for s in shipped_rules.SHIPPED_RULES if s is not clothing)
