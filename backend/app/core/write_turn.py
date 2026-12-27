"""A batched job gives the single SQLite writer a turn (#2189).

Apart from `app.core.database`, which builds the engine from the settings when it is imported: the
merchant lists import this, and so does everything that imports them, the demo seeder's tree check
among them, which runs without settings.
"""

from __future__ import annotations

import asyncio
import time

from sqlalchemy.ext.asyncio import AsyncSession

#: How long a batched job holds the single SQLite writer before it gives way (#2189).
HOLD_SECONDS = 0.25
#: Longer than the busy handler's longest sleep (100 ms), so a waiting writer's next try lands in the gap.
GIVE_WAY_SECONDS = 0.15


async def give_way(db: AsyncSession, since: float) -> float:
    """Commit and pause once the job has held the writer `HOLD_SECONDS` since `since`; returns the new
    `since`. A bare commit freed the lock for no moment a writer polling every 100 ms saw (#2189)."""
    if time.monotonic() - since < HOLD_SECONDS:
        return since
    await db.commit()
    await asyncio.sleep(GIVE_WAY_SECONDS)
    return time.monotonic()
