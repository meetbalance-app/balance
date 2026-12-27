"""A shop name the reader deletes stays deleted, and Forget leaves what the pencil re-pointed (#1967).

`DELETE /system/merchants/aliases/{id}` removed the row and wrote nothing down, so the start's
curated seed saw the name as missing and put it back as curated, and a new places version or the
put-back after a reset did the same for a places name. The owner's decision of 1 October 2026 for
the shipped rules (#1889) holds for the shipped names: a deletion is written down in `app_settings`,
and no start, reset or restore brings the name back.

Forget took every `user` alias, the Shops screen's re-points among them, where the help says those
stay. It now takes what a correction wrote, by the predicate the prune of #1354 already used.
"""
from __future__ import annotations

import asyncio
import pathlib
import sqlite3

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.merchant import Merchant, MerchantAlias
from app.services import categorization_reset as reset
from app.services import merchant_fixture as mf
from app.services.categorization_governance import sorting_overview
from app.services.merchant_lookup import bulk_upsert_aliases, learn_merchant_alias
from app.services.merchant_seed import curated_seed_needed, seed_curated_merchants
from tests.test_merchant_fixture import RECORDS, _lines, _seed_categories
from tests.test_places_loaded_per_country import JUMBO

pytestmark = pytest.mark.asyncio


async def _held(db: AsyncSession, search: str) -> list[tuple[str, str]]:
    """``(source, category)`` of each alias with this search string, read as columns."""
    rows = await db.execute(
        select(MerchantAlias.source, MerchantAlias.category_id).where(MerchantAlias.search_string == search)
    )
    return [(source, category) for source, category in rows.all()]


async def _in_the_shops_screen(client: AsyncClient, db: AsyncSession, search: str, category_id: str | None = None) -> None:
    """Delete the name on the Shops screen, or re-point it with the pencil when a category is given."""
    alias_id = (await db.execute(
        select(MerchantAlias.id).where(MerchantAlias.search_string == search))).scalar_one()
    url = f"/api/v1/system/merchants/aliases/{alias_id}"
    if category_id is None:
        resp = await client.delete(url)
        assert resp.status_code == 204, resp.text
    else:
        resp = await client.patch(url, params={"category_id": category_id})
        assert resp.status_code == 200, resp.text


async def test_a_deleted_shipped_name_is_not_seeded_again(client: AsyncClient, db_session: AsyncSession) -> None:
    """The issue's own case: delete a curated name, and the start neither asks for the seed nor
    gets the name back from a seed that runs anyway."""
    await seed_curated_merchants(db_session)
    await db_session.commit()
    assert await _held(db_session, "albert heijn") == [("curated", "cat_groceries")]
    assert not await curated_seed_needed(db_session)

    await _in_the_shops_screen(client, db_session, "albert heijn")

    assert not await curated_seed_needed(db_session)
    await seed_curated_merchants(db_session)
    await db_session.commit()
    assert await _held(db_session, "albert heijn") == []


async def test_a_deleted_places_name_does_not_come_back_with_the_next_version(
    client: AsyncClient, db_session: AsyncSession, tmp_path: pathlib.Path
) -> None:
    """A new places version replaces the places rows by source, and loaded every name again."""
    await _seed_categories(db_session, "cat_groceries", "cat_health", "cat_pets")
    marker = tmp_path / "marker.json"
    await mf.adopt_places_seed(db_session, fixture=_lines(tmp_path, RECORDS), state=marker)
    await _in_the_shops_screen(client, db_session, "dierenwinkel max")

    result = await mf.adopt_places_seed(db_session, fixture=_lines(tmp_path, [*RECORDS, JUMBO]), state=marker)

    assert result["places_replaced"] > 0
    assert await _held(db_session, "jumbo") == [(mf.SOURCE, "cat_groceries")]
    assert await _held(db_session, "dierenwinkel max") == []


async def test_forgetting_puts_back_no_deleted_shipped_name(
    client: AsyncClient, db_session: AsyncSession, tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Forget puts back the shipped names a correction had taken over, from the curated list and
    from the places fixture with its marker emptied: neither may bring back one the reader deleted."""
    await _seed_categories(db_session, "cat_groceries", "cat_health", "cat_pets")
    ledger = tmp_path / "ledger.db"
    sqlite3.connect(ledger).close()
    marker = mf.state_path(database_url=f"sqlite:///{ledger}")   # beside the ledger, where the reset looks
    fixture = _lines(tmp_path, RECORDS)
    monkeypatch.setattr(mf, "FIXTURE_JSONL", fixture)
    await seed_curated_merchants(db_session)
    await mf.adopt_places_seed(db_session, fixture=fixture, state=marker)
    await _in_the_shops_screen(client, db_session, "albert heijn")       # curated
    await _in_the_shops_screen(client, db_session, "dierenwinkel max")   # places
    await learn_merchant_alias(db_session, "Firma Q", None, "cat_groceries")
    await db_session.commit()

    out = await reset.reset_categorisation(
        db_session, level="learning", database_url=f"sqlite:///{ledger}", copy_first=False
    )

    assert out["aliases_removed"] == 1
    assert await _held(db_session, "albert heijn") == []
    assert await _held(db_session, "dierenwinkel max") == []
    assert await _held(db_session, "kruidvat drogist") == [(mf.SOURCE, "cat_health")]


async def test_forget_takes_what_a_correction_wrote_and_leaves_what_the_pencil_re_pointed(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The pencil marks an alias `user` and sets its category, never its merchant's; a correction
    gives both the same source and category. Forget's dialog names the count that goes."""
    await bulk_upsert_aliases(
        db_session, [("Harlo Brood", "cat_groceries", "harlo brood", "name")], source="curated"
    )
    for name in ("Quibble Vaart", "Zandor Mert"):
        await learn_merchant_alias(db_session, name, None, "cat_groceries")
    await db_session.commit()
    await _in_the_shops_screen(client, db_session, "harlo brood", "cat_dining")
    await _in_the_shops_screen(client, db_session, "zandor mert", "cat_dining")
    named = (await sorting_overview(db_session))["learned"]

    out = await reset.forget_learning(db_session)
    await db_session.commit()

    assert out["aliases_removed"] == 1
    assert named == out["aliases_removed"] + out["memory_removed"]
    assert await _held(db_session, "quibble vaart") == []
    assert await _held(db_session, "harlo brood") == [("user", "cat_dining")]
    assert await _held(db_session, "zandor mert") == [("user", "cat_dining")]


class _ListLock:
    """The list's lock, saying when a writer asks for it. The test's own, because an asyncio lock is
    bound to the first loop it waits on."""

    def __init__(self) -> None:
        self.held = asyncio.Lock()
        self.asked = asyncio.Event()

    async def __aenter__(self) -> None:
        self.asked.set()
        await self.held.acquire()

    async def __aexit__(self, *_exc: object) -> None:
        self.held.release()


async def test_a_delete_waits_for_the_seed_that_holds_the_list(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#2115: the start's seed holds the list's lock, reads the deleted names once and commits every
    fifty names, so a delete between two batches was written over by a later one for good. The
    delete takes the lock too and waits for the seed to end."""
    shop = Merchant(clean_name="Qwyx Markt", category_id="cat_groceries", source="curated")
    db_session.add(shop)
    await db_session.flush()
    alias = MerchantAlias(
        merchant_id=shop.id, category_id="cat_groceries", search_string="qwyx markt", alias_type="name", source="curated"
    )
    db_session.add(alias)
    await db_session.commit()
    lock = _ListLock()
    monkeypatch.setattr(mf, "LIST_WRITER", lock)

    await lock.held.acquire()  # the seed holds the list
    deleting = asyncio.create_task(client.delete(f"/api/v1/system/merchants/aliases/{alias.id}"))
    asking = asyncio.create_task(lock.asked.wait())
    try:
        # No clock: either the delete asks for the list, or it ends without asking.
        done, _pending = await asyncio.wait({deleting, asking}, timeout=30, return_when=asyncio.FIRST_COMPLETED)
        assert deleting not in done, "the delete waits while the seed holds the list"
        assert asking in done, "the delete asks for the list"
    finally:
        lock.held.release()
        asking.cancel()

    resp = await deleting
    assert resp.status_code == 204, resp.text
    assert await _held(db_session, "qwyx markt") == []
