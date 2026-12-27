"""A correction made while the places loader gives way does not fail the load (#2225, item 4).

The loader reads the names already taken once, before its first batch, and adds to that set only
what it wrote itself. Since #2189 it gives the writer a turn between batches, and a correction made
in the Shops screen in such a turn (`learn_merchant_alias` takes no merchant-list lock) could take
a name the next batch carried: its plain INSERT then raised on `uq_merchant_aliases_str_type` and
the whole places job failed until the next start. The aliases now go in with ON CONFLICT DO
NOTHING; a name taken meanwhile is skipped, counted, and leaves no merchant without a name.
"""
from __future__ import annotations

import logging

import pytest
from sqlalchemy import exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.category import Category
from app.models.merchant import Merchant, MerchantAlias
from app.services import merchant_fixture as mf
from app.services.merchant_lookup import bulk_upsert_aliases

pytestmark = pytest.mark.asyncio

_NAMES = ["Bakkerij Jansen", "Slagerij Pietersen", "Visboer Klaas", "Kaashandel Bos", "Groenteboer Vos"]
_TAKEN = "kaashandel bos"


async def test_a_name_taken_between_two_batches_is_skipped_and_the_load_finishes(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    for category in ("cat_groceries", "cat_eating_out"):
        if await db_session.get(Category, category) is None:
            db_session.add(Category(id=category, name=category))
    await db_session.commit()
    real, turns = mf.give_way, 0

    async def a_correction_comes_in(db: AsyncSession, _since: float) -> float:
        nonlocal turns
        turns += 1
        if turns == 1:   # the first batch is in, the one carrying the name not yet
            await bulk_upsert_aliases(db, [("Kaashandel Bos", "cat_eating_out", _TAKEN, "name")], source="user")
            await db.commit()
        return await real(db, 0.0)

    monkeypatch.setattr(mf, "_BATCH", 2)
    monkeypatch.setattr(mf, "give_way", a_correction_comes_in)
    caplog.set_level(logging.INFO, logger=mf.__name__)
    inserted = await mf.seed_places_fixture(db_session, countries={"NL"}, records=[
        {"clean_name": name, "category_id": "cat_groceries", "source": "places", "aliases": [],
         "country_code": "NL", "website": None, "wikidata_id": None} for name in _NAMES])

    assert turns >= 2, "the load gave way between its batches"
    assert inserted == len(_NAMES) - 1, "every name but the one taken meanwhile"
    held = dict((await db_session.execute(select(MerchantAlias.search_string, MerchantAlias.source))).all())
    assert held[_TAKEN] == "user", "the correction keeps its name"
    assert sum(1 for source in held.values() if source == mf.SOURCE) == len(_NAMES) - 1
    nameless = (await db_session.execute(select(func.count()).select_from(Merchant).where(
        Merchant.source == mf.SOURCE,
        ~exists(select(MerchantAlias.id).where(MerchantAlias.merchant_id == Merchant.id))))).scalar_one()
    assert nameless == 0, "the skipped name left no merchant behind"
    assert "NL: 1 names skipped" in caplog.text, "the skipped name is counted"
