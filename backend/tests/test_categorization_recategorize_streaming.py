from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import date

import pytest
from sqlalchemy import delete, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.categorization_governance import CategorizationFeedback
from app.models.category_memory import CategoryMemory
from app.models.merchant import Merchant, MerchantAlias
from app.models.transaction import Transaction
from app.services.categorization import recategorize_all


@pytest.mark.asyncio
async def test_recategorize_all_streams_in_keyset_batches(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    transactions = [
        Transaction(
            id=f"tx_{index:04d}",
            account_id=None,
            booking_date=date(2026, 1, 1),
            amount=-10.0,
            currency="EUR",
            is_manual_override=False,
            is_locked_by_user=False,
            is_internal_transfer=False,
        )
        for index in range(2_505)
    ]
    db_session.add_all(transactions)
    await db_session.commit()

    batch_sizes: list[int] = []
    caches: list[dict[str, bool] | None] = []
    run_caches: list[tuple[object, object]] = []

    async def _fake_apply(
        _session: AsyncSession,
        batch: list[Transaction],
        *,
        shared_iban_cache: dict[str, bool] | None = None,
        memory_index: object = None,
        merchant_cache: object = None,
    ) -> int:
        batch_sizes.append(len(batch))
        caches.append(shared_iban_cache)
        run_caches.append((memory_index, merchant_cache))
        return 0

    monkeypatch.setattr("app.services.categorization.apply_categorization", _fake_apply)

    changed = await recategorize_all(db_session)

    assert changed == 0
    assert batch_sizes == [1000, 1000, 505]
    # ONE SHARED-IBAN VERDICT MAP FOR THE RUN (#1378): a map per batch counted every IBAN again in
    # every batch that held it, a full scan of `transactions` each time.
    assert caches[0] is not None and all(cache is caches[0] for cache in caches)
    # THE DICTIONARY'S ANSWERS AND THE MEMORY TOO (#1533): the dictionary cache per batch looked a
    # counterparty up again in every batch that held it, 11,740 alias queries in one re-sort.
    memory, merchants = run_caches[0]
    assert memory is not None and merchants is not None
    assert all(m is memory and c is merchants for m, c in run_caches)


@pytest.mark.asyncio
async def test_a_correction_during_the_run_is_read_by_the_next_batch(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The memory and the dictionary's answers last the run (#1533), but a correction the reader makes
    while it runs writes the memory and a learned name beside its feedback row, and the next batch
    reads both again (#1971: what changed, not a count of feedback rows). Without that, a later
    batch filed a corrected row back under the memory from before the correction."""
    db_session.add_all(
        Transaction(
            id=f"tx_{index:04d}",
            account_id=None,
            booking_date=date(2026, 1, 1),
            amount=-10.0,
            currency="EUR",
            is_manual_override=False,
            is_locked_by_user=False,
            is_internal_transfer=False,
        )
        for index in range(2_505)
    )
    await db_session.commit()

    run_caches: list[tuple[object, object]] = []

    async def _fake_apply(
        session: AsyncSession,
        batch: list[Transaction],
        *,
        shared_iban_cache: dict[str, bool] | None = None,
        memory_index: object = None,
        merchant_cache: object = None,
    ) -> int:
        run_caches.append((memory_index, merchant_cache))
        if len(run_caches) == 1:  # the reader corrects a row while the first batch is filed
            merchant = Merchant(clean_name="Bakkerij Zon", category_id="cat_groceries", source="user")
            session.add(merchant)
            await session.flush()
            session.add_all(
                [
                    CategorizationFeedback(
                        id="fb_during_the_run",
                        transaction_id="tx_0000",
                        corrected_category_id="cat_groceries",
                        feedback_source="user_override",
                    ),
                    CategoryMemory(key_kind="name", key_value="bakkerijzon", category_id="cat_groceries"),
                    MerchantAlias(
                        merchant_id=merchant.id,
                        category_id="cat_groceries",
                        search_string="bakkerij zon",
                        alias_type="name",
                        source="user",
                    ),
                ]
            )
        return 0

    monkeypatch.setattr("app.services.categorization.apply_categorization", _fake_apply)

    await recategorize_all(db_session, refresh_subscriptions=False)

    (first_memory, first_merchants), (second_memory, second_merchants), third = run_caches
    assert second_memory is not first_memory and second_merchants is not first_merchants
    assert third == (second_memory, second_merchants)


async def _caches_around_a_change(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    change: Callable[[AsyncSession], Awaitable[None]],
) -> list[tuple[object, object]]:
    """The memory and the dictionary cache each of three batches was filed with, `change` made by
    another hand while the first batch is filed."""
    db_session.add_all(
        Transaction(
            id=f"tx_{index:04d}",
            account_id=None,
            booking_date=date(2026, 1, 1),
            amount=-10.0,
            currency="EUR",
            is_manual_override=False,
            is_locked_by_user=False,
            is_internal_transfer=False,
        )
        for index in range(2_505)
    )
    await db_session.commit()
    run_caches: list[tuple[object, object]] = []

    async def _fake_apply(
        session: AsyncSession,
        batch: list[Transaction],
        *,
        shared_iban_cache: dict[str, bool] | None = None,
        memory_index: object = None,
        merchant_cache: object = None,
    ) -> int:
        run_caches.append((memory_index, merchant_cache))
        if len(run_caches) == 1:
            await change(session)
        return 0

    monkeypatch.setattr("app.services.categorization.apply_categorization", _fake_apply)
    await recategorize_all(db_session, refresh_subscriptions=False)
    return run_caches


@pytest.mark.asyncio
async def test_a_memory_forgotten_during_the_run_is_read_by_the_next_batch(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """"Back to automatic" forgets the memory and writes no feedback row (#1971): the count of
    feedback rows stayed the same, so the later batches filed by the memory from before it."""
    db_session.add(CategoryMemory(key_kind="name", key_value="bakkerijzon", category_id="cat_groceries"))
    await db_session.commit()

    async def forget(session: AsyncSession) -> None:
        await session.execute(delete(CategoryMemory))

    (first_memory, _), (second_memory, _), third = await _caches_around_a_change(db_session, monkeypatch, forget)

    assert first_memory == {("name", "bakkerijzon"): "cat_groceries"}
    assert second_memory == {}
    assert third[0] is second_memory


@pytest.mark.asyncio
async def test_a_learned_name_refiled_during_the_run_is_read_by_the_next_batch(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A learned name filed under another category in the shop list writes no feedback row (#1971):
    the dictionary's cached answers stood for the rest of the run. The memory did not change and is
    not read again."""
    merchant = Merchant(clean_name="Bakkerij Zon", category_id="cat_groceries", source="user")
    db_session.add(merchant)
    await db_session.flush()
    db_session.add(
        MerchantAlias(
            merchant_id=merchant.id,
            category_id="cat_groceries",
            search_string="bakkerij zon",
            alias_type="name",
            source="user",
        )
    )
    await db_session.commit()

    async def refile(session: AsyncSession) -> None:
        await session.execute(update(MerchantAlias).values(category_id="cat_dining"))

    (first_memory, first_names), (second_memory, second_names), third = await _caches_around_a_change(
        db_session, monkeypatch, refile
    )

    assert second_names is not first_names
    assert second_memory is first_memory
    assert third == (second_memory, second_names)
