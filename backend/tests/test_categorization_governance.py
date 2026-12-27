from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction


async def _seed_account(db: AsyncSession, account_id: str) -> None:
    db.add(
        Account(
            id=account_id,
            iban=f"NL99TEST{account_id[-8:].upper():0<8}",
            name=f"Account {account_id}",
            balance=1000.0,
            currency="EUR",
            is_active=True,
            is_manual=False,
        )
    )
    await db.flush()


async def _seed_txn(
    db: AsyncSession,
    *,
    txn_id: str,
    account_id: str,
    description: str,
    amount: float = -25.0,
    counterparty_name: str | None = None,
    counterparty_iban: str | None = None,
) -> None:
    db.add(
        Transaction(
            id=txn_id,
            account_id=account_id,
            booking_date=date(2026, 6, 9),
            value_date=date(2026, 6, 9),
            amount=amount,
            currency="EUR",
            description=description,
            counterparty_name=counterparty_name,
            counterparty_iban=counterparty_iban,
            category_id="cat_uncategorized",
            is_manual_override=False,
            is_internal_transfer=False,
        )
    )
    await db.flush()


@pytest.mark.asyncio
async def test_repeated_category_patch_does_not_revert(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """Patching the same transaction's category twice must not revert it.

    The second patch triggers remember_override which tries to INSERT a CategoryMemory
    row that already exists (from the first patch), causing a flush inside the savepoint.
    Without the savepoint fix the session would be invalidated and the outer commit
    would roll back, silently reverting the category change to its previous value.
    """
    await _seed_account(db_session, "acc_double_patch")
    await _seed_txn(
        db_session,
        txn_id="txn_double_patch",
        account_id="acc_double_patch",
        description="AMAZON PAYMENTS",
        counterparty_name="Amazon",
        counterparty_iban="NL91ABNA0417164300",
    )
    await db_session.commit()

    # First patch: uncategorized → groceries
    r1 = await client.patch(
        "/api/v1/transactions/txn_double_patch",
        json={"category_id": "cat_groceries"},
    )
    assert r1.status_code == 200
    assert r1.json()["category_id"] == "cat_groceries"

    # Second patch to a different category — also triggers remember_override.
    r2 = await client.patch(
        "/api/v1/transactions/txn_double_patch",
        json={"category_id": "cat_fixed_costs"},
    )
    assert r2.status_code == 200
    assert r2.json()["category_id"] == "cat_fixed_costs"

    # Third patch back to groceries — this MUST succeed and stick.
    # remember_override will try to INSERT the same CategoryMemory key for "amazon"
    # that was inserted in the first patch (then deleted + re-inserted in the second).
    # Without the savepoint fix the session would be invalidated and this commit
    # would silently roll back.
    r3 = await client.patch(
        "/api/v1/transactions/txn_double_patch",
        json={"category_id": "cat_groceries"},
    )
    assert r3.status_code == 200
    assert r3.json()["category_id"] == "cat_groceries"

    # Verify via DB that the final state is correct and the override is locked.
    txn = await db_session.get(Transaction, "txn_double_patch")
    assert txn is not None
    assert txn.category_id == "cat_groceries"
    assert txn.is_manual_override is True
    assert txn.is_locked_by_user is True


@pytest.mark.asyncio
async def test_prune_categorization_decisions_keeps_latest_per_txn(
    db_session: AsyncSession,
) -> None:
    """The prune dedupes to the genuinely LATEST decision per transaction (by decided_at, not the
    random uuid id) and removes rows older than 90 days."""
    from datetime import datetime, timedelta

    from sqlalchemy import select as _select

    from app.models.categorization_governance import CategorizationDecision
    from app.services.categorization import prune_categorization_decisions
    from app.services.categorization_governance import ensure_active_policy

    await _seed_account(db_session, "acc_prune")
    await _seed_txn(db_session, txn_id="txn_prune", account_id="acc_prune", description="x")
    policy = await ensure_active_policy(db_session)
    now = datetime.utcnow()
    # 3 decisions for the SAME txn at increasing decided_at — only the newest must survive. The id
    # ordering is intentionally REVERSED vs recency to prove we key on decided_at, not MAX(id).
    for i, suffix in enumerate(["zzz", "mmm", "aaa"]):  # i=2 ("aaa") is newest but lexicographically smallest
        db_session.add(
            CategorizationDecision(
                id=f"catdec_{suffix}",
                transaction_id="txn_prune",
                policy_version_id=policy.id,
                stage_name="test",
                chosen_category_id=None,
                confidence=1.0,
                explanation_json={"i": i},
                decided_at=now - timedelta(days=3 - i),  # i=0 oldest, i=2 newest, all <90d
            )
        )
    # A 4th decision for the same txn, >90 days old — must be removed even though it's a "latest"
    # candidate-by-id, because the survivor is the newest within the window.
    await db_session.commit()

    deleted = await prune_categorization_decisions(db_session)
    assert deleted == 2  # the two older same-window duplicates

    rows = (
        await db_session.execute(
            _select(CategorizationDecision).where(
                CategorizationDecision.transaction_id == "txn_prune"
            )
        )
    ).scalars().all()
    assert len(rows) == 1
    assert rows[0].explanation_json["i"] == 2  # the newest by decided_at, not the max id


@pytest.mark.asyncio
async def test_the_prune_keeps_a_decision_later_on_the_cutoff_day(db_session: AsyncSession) -> None:
    """The cutoff is compared with the stored stamp as text. It was written with a "T" and the
    stamps with a space, so every decision made on the cutoff day sorted below it and went, up to a
    day early. One an hour younger than the cutoff stays; one an hour older goes."""
    from datetime import timedelta

    from sqlalchemy import select as _select

    from app.core.timezone import now_utc
    from app.models.categorization_governance import CategorizationDecision
    from app.services.categorization import prune_categorization_decisions
    from app.services.categorization_governance import ensure_active_policy

    await _seed_account(db_session, "acc_cutoff")
    policy = await ensure_active_policy(db_session)
    cutoff = now_utc() - timedelta(days=90)
    for txn_id, decided_at in (("txn_younger", cutoff + timedelta(hours=1)),
                               ("txn_older", cutoff - timedelta(hours=1))):
        await _seed_txn(db_session, txn_id=txn_id, account_id="acc_cutoff", description="x")
        db_session.add(CategorizationDecision(
            id=f"catdec_{txn_id}", transaction_id=txn_id, policy_version_id=policy.id,
            stage_name="test", chosen_category_id=None, confidence=1.0, explanation_json={},
            decided_at=decided_at,
        ))
    await db_session.commit()

    await prune_categorization_decisions(db_session)

    left = (await db_session.execute(_select(CategorizationDecision.transaction_id))).scalars().all()
    assert sorted(left) == ["txn_younger"]


class TestPromoteRuleAboveMemory:
    """The transform a migration applies to an install that was created before the reorder.

    THE STAGE ORDER IS DATA, NOT CODE. `ensure_active_policy` writes `DEFAULT_STAGE_ORDER` into
    `categorization_policy_versions.stage_order_json` once, when there is no active policy, and
    never reconciles it again. So flipping the constant moves a fresh install and nobody else — the
    database that has been running for months keeps deciding in the old order. This is the half that
    reaches it, and it is tested here rather than inside `upgrade()` because the suite builds its
    schema from the models and never runs the migrations (#666).
    """

    def test_moves_rule_in_front_of_memory(self) -> None:
        from app.services.categorization_governance import promote_rule_above_memory

        assert promote_rule_above_memory(
            ["internal_transfer", "memory", "mcc", "rule", "ob_hint", "fallback"]
        ) == ["internal_transfer", "rule", "memory", "mcc", "ob_hint", "fallback"]

    def test_leaves_an_order_that_is_already_right_alone(self) -> None:
        """Idempotent, because a migration that is not is a migration you cannot re-run."""
        from app.services.categorization_governance import promote_rule_above_memory

        already = ["internal_transfer", "rule", "memory", "mcc", "fallback"]
        assert promote_rule_above_memory(already) == already

    def test_leaves_an_order_holding_only_one_of_the_two_alone(self) -> None:
        """An install that dropped a stage through the settings screen is not repaired here.

        Moving a stage that is not there would be inventing one. The only claim this makes is about
        their ORDER relative to each other.
        """
        from app.services.categorization_governance import promote_rule_above_memory

        no_memory = ["internal_transfer", "mcc", "rule", "fallback"]
        no_rule = ["internal_transfer", "memory", "mcc", "fallback"]
        assert promote_rule_above_memory(no_memory) == no_memory
        assert promote_rule_above_memory(no_rule) == no_rule

    def test_keeps_every_other_stage_in_the_order_the_reader_left_it(self) -> None:
        """`rule` is LIFTED to just before `memory`; nothing else changes places with anything.

        A move rather than a swap, and the standard order is what settles it: `memory, mcc, rule`
        has to come out as `rule, memory, mcc` — the same list `DEFAULT_STAGE_ORDER` now holds — and
        a swap would have produced `rule, mcc, memory`. Everything the reader arranged around those
        two keeps its relative order.
        """
        from app.services.categorization_governance import promote_rule_above_memory

        result = promote_rule_above_memory(
            ["internal_transfer", "dictionary", "memory", "ml", "rule", "txn_code", "fallback"]
        )
        assert result == [
            "internal_transfer",
            "dictionary",
            "rule",
            "memory",
            "ml",
            "txn_code",
            "fallback",
        ]

    def test_the_shipped_default_is_what_the_old_default_turns_into(self) -> None:
        """The claim that matters for an existing install, stated against the constant itself.

        THE NORMALISER IS PART OF THE CLAIM SINCE 22 SEPTEMBER 2026. `mcc` and `ob_hint` left the
        ladder that day — measured on both ledgers, neither field is present on a single row — and
        an order stored before then still names them. Nothing migrates that column; what happens
        instead is that `normalize_stage_order` drops a stage `ALLOWED_STAGES` no longer knows, on
        every read. So the sentence this test makes is the whole sentence: an order written before
        the reorder, put through the two functions an existing install actually goes through,
        arrives at the shipped default.
        """
        from app.services.categorization_governance import (
            DEFAULT_STAGE_ORDER,
            normalize_stage_order,
            promote_rule_above_memory,
        )

        order_before_the_reorder = [
            "internal_transfer",
            "memory",
            "mcc",
            "rule",
            "ob_hint",
            "dictionary",
            "description",
            "ml",
            "txn_code",
            "fallback",
        ]
        arrived = promote_rule_above_memory(normalize_stage_order(order_before_the_reorder))
        assert arrived == DEFAULT_STAGE_ORDER
        assert "mcc" not in arrived and "ob_hint" not in arrived
