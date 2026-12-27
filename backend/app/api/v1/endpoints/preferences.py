"""Reader-level preferences — the choices that belong to the reader rather than to one browser.

See `app/models/reader_preference.py` for where the line runs and why it is drawn there.

The whole set is small (~1.4 kB) and every screen wants all of it at first paint, so the read is
ONE request returning everything rather than a lookup per key: eight round trips before the board
can be laid out would put the split-second the layout is wrong back, which is the thing this
exists to remove.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db
from app.models.reader_preference import (
    READER_PREFERENCE_KEYS,
    READER_PREFERENCE_MAX_BYTES,
    ReaderPreference,
)
from app.schemas.reader_preference import ReaderPreferences, ReaderPreferenceWrite

router = APIRouter(prefix="/preferences", tags=["preferences"])


def _known(key: str) -> None:
    """Refuse a key that is not on the allowlist.

    404 rather than 422: from the caller's side an unknown key is a preference that does not
    exist, and the allowlist is the list of the ones that do.
    """
    if key not in READER_PREFERENCE_KEYS:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Unknown preference key: {key}",
        )


@router.get("", response_model=ReaderPreferences)
async def read_preferences(db: AsyncSession = Depends(get_db)) -> ReaderPreferences:
    """Every stored preference, as one map.

    A key that has never been written is simply ABSENT rather than present-and-empty, because the
    two mean different things to the browser: absent means "this reader has never chosen, so keep
    what you have and offer it up", empty would mean "chosen, and it is nothing".
    """
    rows = (await db.execute(select(ReaderPreference))).scalars().all()
    return ReaderPreferences(
        items={row.key: row.value for row in rows if row.key in READER_PREFERENCE_KEYS}
    )


@router.put("/{key}", response_model=ReaderPreferences, status_code=status.HTTP_200_OK)
async def write_preference(
    key: str,
    body: ReaderPreferenceWrite,
    db: AsyncSession = Depends(get_db),
) -> ReaderPreferences:
    """Store one preference and return the whole set.

    Returning everything, not just the one written, so a browser that has been away cannot end up
    believing its own stale copy of the other seven: the reply is always the complete truth.
    """
    _known(key)
    if len(body.value.encode("utf-8")) > READER_PREFERENCE_MAX_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"Preference exceeds {READER_PREFERENCE_MAX_BYTES} bytes.",
        )
    existing = await db.get(ReaderPreference, key)
    if existing is None:
        db.add(ReaderPreference(key=key, value=body.value))
    else:
        existing.value = body.value
    await db.commit()
    return await read_preferences(db)


@router.delete("/{key}", response_model=ReaderPreferences)
async def clear_preference(key: str, db: AsyncSession = Depends(get_db)) -> ReaderPreferences:
    """Forget one preference, so the reader is back to the default rather than to an old choice."""
    _known(key)
    existing = await db.get(ReaderPreference, key)
    if existing is not None:
        await db.delete(existing)
        await db.commit()
    return await read_preferences(db)
