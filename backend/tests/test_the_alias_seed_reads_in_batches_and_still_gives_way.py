"""#2314 — `bulk_upsert_aliases` reads and writes a batch of aliases at once, and still gives way.

The seed looked every alias up on its own: two reads and a flush per entry, about 4,200 round trips
for the curated list. It now reads a batch's held aliases and merchants in a few queries and
flushes its new rows together. What the per-entry loop guaranteed has to survive that:

- a name twice in one batch is one alias, and two aliases of one new name share one merchant;
- a `user` alias keeps its category, a held alias keeps its merchant (#2173) and follows a moved
  category;
- no stretch of work between two give-way checks runs much past `HOLD_SECONDS` (#2189), however
  slow the machine: the batch ends where the turn falls due.
"""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.write_turn import HOLD_SECONDS
from app.models.merchant import Merchant, MerchantAlias
from app.services import merchant_lookup
from app.services.merchant_lookup import bulk_upsert_aliases
from tests.conftest import test_engine

pytestmark = pytest.mark.asyncio


async def _aliases(db: AsyncSession) -> dict[str, MerchantAlias]:
    rows = (await db.execute(select(MerchantAlias))).scalars().all()
    return {a.search_string: a for a in rows}


async def _merchants(db: AsyncSession, name: str) -> list[Merchant]:
    return list((await db.execute(select(Merchant).where(Merchant.clean_name == name))).scalars().all())


@contextmanager
def _statements() -> Iterator[list[str]]:
    seen: list[str] = []

    def _on_exec(_conn, _cursor, statement, _params, _context, _many) -> None:
        seen.append(statement)

    event.listen(test_engine.sync_engine, "before_cursor_execute", _on_exec)
    try:
        yield seen
    finally:
        event.remove(test_engine.sync_engine, "before_cursor_execute", _on_exec)


async def test_two_new_aliases_of_one_new_merchant_in_one_batch_share_its_row(
    db_session: AsyncSession,
) -> None:
    entries = [
        ("Bakker Bart", "cat_groceries", "bakker bart", "name"),
        ("Bakker Bart", "cat_groceries", "bakkerbart", "name"),
    ]

    assert await bulk_upsert_aliases(db_session, entries, source="curated") == 2
    await db_session.commit()

    merchants = await _merchants(db_session, "Bakker Bart")
    assert len(merchants) == 1, "one new name in one batch is one merchant row"
    aliases = await _aliases(db_session)
    assert {aliases["bakker bart"].merchant_id, aliases["bakkerbart"].merchant_id} == {merchants[0].id}


async def test_a_name_twice_in_one_batch_is_one_alias_and_the_last_category_wins(
    db_session: AsyncSession,
) -> None:
    """The per-entry loop read with autoflush off, so the second entry did not see the first and
    the insert hit `uq_merchant_aliases_str_type`."""
    entries = [
        ("Kiosk", "cat_groceries", "kiosk", "name"),
        ("Kiosk", "cat_transport", "kiosk", "name"),
    ]

    inserted = await bulk_upsert_aliases(db_session, entries, source="curated")
    await db_session.commit()

    assert inserted == 1

    rows = (await db_session.execute(
        select(MerchantAlias).where(MerchantAlias.search_string == "kiosk")
    )).scalars().all()
    assert len(rows) == 1
    assert rows[0].category_id == "cat_transport"


async def test_small_batches_keep_user_aliases_held_merchants_and_shared_merchants(
    db_session: AsyncSession,
) -> None:
    """commit_every=2 over five entries: the run crosses commits and batch edges."""
    user_m = Merchant(clean_name="Mine", category_id="cat_fixed_costs", source="user")
    held_m = Merchant(clean_name="Held Shop", category_id="cat_groceries", source="builtin")
    db_session.add_all([user_m, held_m])
    await db_session.flush()
    db_session.add_all([
        MerchantAlias(merchant_id=user_m.id, category_id="cat_fixed_costs", search_string="mine",
                      alias_type="name", source="user"),
        MerchantAlias(merchant_id=held_m.id, category_id="cat_groceries", search_string="held shop",
                      alias_type="name", source="curated"),
    ])
    await db_session.commit()

    entries = [
        ("Mine", "cat_groceries", "mine", "name"),
        ("Held Shop", "cat_transport", "held shop", "name"),
        ("Fresh Shop", "cat_groceries", "fresh shop", "name"),
        ("Fresh Shop", "cat_groceries", "freshshop", "name"),
        ("Fresh Shop", "cat_groceries", "fresh shop nl", "name"),
    ]
    inserted = await bulk_upsert_aliases(db_session, entries, source="curated", commit_every=2)
    await db_session.commit()

    assert inserted == 3
    aliases = await _aliases(db_session)
    assert aliases["mine"].category_id == "cat_fixed_costs", "a user alias is never moved"
    assert aliases["mine"].merchant_id == user_m.id
    assert aliases["held shop"].category_id == "cat_transport", "a held curated alias follows the move"
    assert aliases["held shop"].merchant_id == held_m.id, "and stays on its own merchant (#2173)"
    fresh = await _merchants(db_session, "Fresh Shop")
    assert len(fresh) == 1, "one new name is one merchant, across batches too"
    assert {aliases[s].merchant_id for s in ("fresh shop", "freshshop", "fresh shop nl")} == {fresh[0].id}


@pytest.mark.parametrize("commit_every", [None, 50])
async def test_the_seed_reads_per_batch_not_per_entry(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, commit_every: int | None
) -> None:
    """THE POINT OF #2314. Per entry, 200 new aliases took 400 reads. A clock that stands still makes
    every batch a full `commit_every`, so the count does not hang on the box. The inserts stay one
    statement per row (the ORM needs each new merchant's id back), so they are counted apart."""
    monkeypatch.setattr(merchant_lookup, "time", SimpleNamespace(monotonic=lambda: 0.0))
    entries = [(f"Shop {i % 40}", "cat_groceries", f"shop {i}", "name") for i in range(200)]

    with _statements() as seen:
        assert await bulk_upsert_aliases(db_session, entries, source="curated",
                                         commit_every=commit_every) == 200

    batches = 1 if commit_every is None else 200 // commit_every + 1  # the first batch is one entry
    reads = [s for s in seen if s.lstrip().upper().startswith("SELECT")]
    assert len(reads) <= 2 * batches, f"{len(reads)} reads for 200 aliases in {batches} batches"
    # Nothing but the batch reads and one insert per new merchant (40) and alias (200).
    assert len(seen) <= 2 * batches + 40 + 200, f"{len(seen)} statements for 200 aliases"


async def test_no_stretch_between_give_way_checks_outruns_the_hold_on_a_slow_machine(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#2189's bound, on a clock that charges every statement by its size: a batch of 50 costs about
    a second here, four times HOLD_SECONDS. The batch has to end where the turn falls due."""
    now = [0.0]

    def _charge(_conn, _cursor, _statement, params, _context, _many) -> None:
        now[0] += 0.01 + 0.002 * len(params or ())

    clock = SimpleNamespace(monotonic=lambda: now[0])
    monkeypatch.setattr(merchant_lookup, "time", clock)
    stretches: list[float] = []
    holds: list[float] = []
    last_check = [0.0]

    async def _give_way(db: AsyncSession, since: float) -> float:
        stretches.append(now[0] - last_check[0])
        last_check[0] = now[0]
        if now[0] - since < HOLD_SECONDS:
            return since
        holds.append(now[0] - since)
        await db.commit()
        last_check[0] = now[0]
        return now[0]

    monkeypatch.setattr(merchant_lookup, "give_way", _give_way)
    entries = [(f"Shop {i}", "cat_groceries", f"shop {i}", "name") for i in range(300)]

    event.listen(test_engine.sync_engine, "before_cursor_execute", _charge)
    try:
        assert await bulk_upsert_aliases(db_session, entries, source="curated", commit_every=50) == 300
    finally:
        event.remove(test_engine.sync_engine, "before_cursor_execute", _charge)

    assert holds, "the seed gave way at least once"
    assert max(stretches) <= HOLD_SECONDS, f"a stretch of {max(stretches):.3f} s between checks"
    # The old per-entry loop held the writer HOLD_SECONDS plus one entry; a batch of one costs ~0.06 s.
    assert max(holds) <= HOLD_SECONDS + 0.1, f"the writer was held {max(holds):.3f} s"
    print(f"max stretch {max(stretches):.3f} s, max hold {max(holds):.3f} s, {len(stretches)} checks")
    assert len(stretches) < len(entries), "batches of more than one entry still fit inside a turn"
