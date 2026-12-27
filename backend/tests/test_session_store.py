"""Coverage for the session_store DB helpers (item 8.2).

Covers load/upsert/remove and the one-way bootstrap order from the
legacy JSON file.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.session_store import (
    bootstrap_sessions_from_file,
    load_sessions_db,
    remove_session_db,
    upsert_session_db,
)


def _session_payload(session_id: str, iban: str) -> dict:
    return {
        "session_id": session_id,
        "status": "AUTHORIZED",
        "authorized": True,
        "aspsp": {"name": "Test Bank", "country": "NL"},
        "access": {"valid_until": "2099-01-01T00:00:00Z"},
        "accounts": [
            {"uid": f"uid-{session_id}", "iban": iban, "name": "Betaal", "currency": "EUR"}
        ],
    }


@pytest.mark.asyncio
async def test_upsert_then_load_roundtrip(db_session: AsyncSession) -> None:
    await upsert_session_db(db_session, _session_payload("sess-1", "NL11RABO0123456789"))
    await db_session.commit()

    sessions = await load_sessions_db(db_session)
    assert len(sessions) == 1
    assert sessions[0]["session_id"] == "sess-1"
    assert sessions[0]["accounts"][0]["iban"] == "NL11RABO0123456789"


@pytest.mark.asyncio
async def test_upsert_is_idempotent_on_session_id(db_session: AsyncSession) -> None:
    await upsert_session_db(db_session, _session_payload("sess-dup", "NL11RABO0123456789"))
    await upsert_session_db(db_session, _session_payload("sess-dup", "NL22INGB0009876543"))
    await db_session.commit()

    sessions = await load_sessions_db(db_session)
    assert len(sessions) == 1
    # The second upsert overwrites the account data.
    assert sessions[0]["accounts"][0]["iban"] == "NL22INGB0009876543"


@pytest.mark.asyncio
async def test_remove_session_db(db_session: AsyncSession) -> None:
    await upsert_session_db(db_session, _session_payload("sess-del", "NL11RABO0123456789"))
    await db_session.commit()

    removed = await remove_session_db(db_session, "sess-del")
    await db_session.commit()
    assert removed is True

    assert await load_sessions_db(db_session) == []
    # The second remove gives False.
    assert await remove_session_db(db_session, "sess-del") is False


@pytest.mark.asyncio
async def test_bootstrap_only_when_db_empty(db_session: AsyncSession, tmp_path: Path) -> None:
    legacy = tmp_path / "eb_session.json"
    legacy.write_text(json.dumps([_session_payload("legacy-1", "NL33ASNB0111222333")]))

    # Empty DB → the bootstrap imports.
    imported = await bootstrap_sessions_from_file(db_session, legacy)
    await db_session.commit()
    assert imported == 1

    # DB no longer empty → the second bootstrap is a no-op (one-way).
    second = await bootstrap_sessions_from_file(db_session, legacy)
    assert second == 0


@pytest.mark.asyncio
async def test_a_disconnect_sticks_because_the_legacy_file_counts_once(
    db_session: AsyncSession, tmp_path: Path
) -> None:
    """#1098: import the file, remove every session, read again -> nothing comes back.

    The file is renamed, not deleted, so what it imported is still on disk under the new name.
    """
    legacy = tmp_path / "eb_session.json"
    legacy.write_text(json.dumps([_session_payload("legacy-1", "NL33ASNB0111222333")]))

    assert await bootstrap_sessions_from_file(db_session, legacy) == 1
    await db_session.commit()
    assert await remove_session_db(db_session, "legacy-1") is True
    await db_session.commit()

    assert await load_sessions_db(db_session, fallback_file=legacy) == []
    assert not legacy.exists()
    renamed = list(tmp_path.glob("eb_session.json.imported-*"))
    assert len(renamed) == 1
    assert json.loads(renamed[0].read_text())[0]["session_id"] == "legacy-1"
