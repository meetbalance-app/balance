"""A restart does not seed a curated list the database already holds (#1528).

The unit runs `scripts.init_db` at every start, and it re-ran the whole curated upsert each time:
on production (25 September 2026) `init_db` took 5.6-9.3 s of a 20 s restart, most of it this seed,
for a list that had not changed. It asks `curated_seed_needed` first now. A second start right
after the first must not call the seed; a database that lacks the list's names (a copy restored
from before the seed, a seed that died mid-way) must.
"""
from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.models.category import Category
from app.models.merchant import MerchantAlias
from app.services import merchant_seed
from scripts import init_db
from tests.schema_template import create_schema


def test_a_second_start_right_after_the_first_does_not_seed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'balance.db'}")

    async def schema() -> None:
        async with engine.begin() as conn:
            await conn.run_sync(create_schema)
        async with AsyncSession(engine) as db:
            db.add_all(
                Category(id=cid, name=cid, monthly_budget=0.0, is_system=True)
                for cid in merchant_seed.load_curated()
            )
            await db.commit()
        await engine.dispose()

    async def lose_the_curated_names() -> None:
        async with AsyncSession(engine) as db:
            await db.execute(delete(MerchantAlias).where(MerchantAlias.source == "curated"))
            await db.commit()
        await engine.dispose()

    seeds: list[int | None] = []
    real_seed = merchant_seed.seed_curated_merchants

    async def counted_seed(db: AsyncSession, *, commit_every: int | None = None) -> int:
        seeds.append(commit_every)
        return await real_seed(db, commit_every=commit_every)

    asyncio.run(schema())
    monkeypatch.setattr(init_db, "engine", engine)
    monkeypatch.setattr(merchant_seed, "seed_curated_merchants", counted_seed)

    asyncio.run(init_db.seed_curated_dictionary())              # the first start seeds
    assert len(seeds) == 1
    assert "Curated merchant dictionary seeded" in capsys.readouterr().out

    asyncio.run(init_db.seed_curated_dictionary())              # the second, right after it
    assert len(seeds) == 1, "a list the database already holds was seeded again"
    assert "nothing to seed" in capsys.readouterr().out

    asyncio.run(lose_the_curated_names())                       # a copy restored from before it
    asyncio.run(init_db.seed_curated_dictionary())
    assert len(seeds) == 2
