"""The OSM retirement removes its aliases in chunks and gives the writer a turn between them (#2225, item 1).

`retire_osm_rows` removed every `osm` alias in one DELETE; only the merchants left behind after it
were removed in chunks with `give_way` between them (#2189). On an old install with a large OSM
seed a second writer waited out that one statement. The aliases now go the way
`retire_places_rows` removes the places rows: ids in `_CHUNK` slices, the writer given a turn
between them, and the source judged again per chunk, so a correction made in a turn keeps its name.
"""
from __future__ import annotations

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.category import Category
from app.models.merchant import Merchant, MerchantAlias
from app.services import merchant_fixture as mf
from app.services.merchant_lookup import bulk_upsert_aliases

pytestmark = pytest.mark.asyncio

_NAMES = [f"Tankstation {i:02}" for i in range(8)]


async def _osm_left(db: AsyncSession) -> int:
    return int((await db.execute(
        select(func.count()).select_from(MerchantAlias).where(MerchantAlias.source == "osm"))).scalar_one())


async def test_the_osm_aliases_go_in_chunks_with_a_turn_between_them(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch,
) -> None:
    if await db_session.get(Category, "cat_transport") is None:
        db_session.add(Category(id="cat_transport", name="Transport"))
    await bulk_upsert_aliases(db_session, [(name, "cat_transport", name.lower(), "name") for name in _NAMES],
                              source="osm")
    await db_session.commit()
    corrected = (await db_session.execute(select(MerchantAlias.id).where(
        MerchantAlias.search_string == _NAMES[-1].lower()))).scalar_one()
    real, left_at_each_turn = mf.give_way, []

    async def spy(db: AsyncSession, _since: float) -> float:
        left_at_each_turn.append(await _osm_left(db))
        if len(left_at_each_turn) == 1:   # a correction in the Shops screen, made in the first turn
            await db.execute(update(MerchantAlias).where(MerchantAlias.id == corrected).values(source="user"))
        return await real(db, 0.0)

    monkeypatch.setattr(mf, "_CHUNK", 3)
    monkeypatch.setattr(mf, "give_way", spy)
    aliases, merchants = await mf.retire_osm_rows(db_session)
    await db_session.commit()

    assert [left for left in left_at_each_turn if left] == [5, 1], "a turn after each chunk of the aliases"
    assert (aliases, merchants) == (7, 7), "the counts are of the rows that went"
    kept = (await db_session.execute(select(MerchantAlias.search_string, MerchantAlias.source))).all()
    assert [tuple(row) for row in kept] == [(_NAMES[-1].lower(), "user")], "the correction keeps its name"
    assert int((await db_session.execute(select(func.count()).select_from(Merchant).where(
        Merchant.source == "osm"))).scalar_one()) == 1, "and the merchant it points at"
