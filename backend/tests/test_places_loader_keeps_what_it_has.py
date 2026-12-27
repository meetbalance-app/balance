"""The places loader keeps what it has when its file is gone, and trusts the ledger over its marker (#1383).

Its own file rather than the end of `test_merchant_fixture.py`, whose helpers it borrows, so a
second change that appends there does not collide with this one.
"""
from __future__ import annotations

import gzip
import logging
import pathlib

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.merchant import Merchant, MerchantAlias
from app.services import merchant_fixture as mf
from tests.test_merchant_fixture import RECORDS, _fixture, _seed_categories


@pytest.mark.asyncio
async def test_a_missing_or_broken_fixture_keeps_the_places_already_loaded(
    db_session: AsyncSession, tmp_path: pathlib.Path
) -> None:
    """#1383: a missing file fingerprinted as "", which differed from the marker's version, so every
    places row was retired and nothing loaded in its place — logged at INFO. Now nothing is touched."""
    await _seed_categories(db_session, "cat_groceries", "cat_health", "cat_pets")
    fixture = _fixture(tmp_path, RECORDS)
    marker = tmp_path / "marker.json"
    await mf.adopt_places_seed(db_session, fixture=fixture, state=marker)
    before = await mf.count_by_source(db_session, mf.SOURCE)
    assert before > 0

    missing = tmp_path / "gone" / "merchant_fixture.json.gz"
    result = await mf.adopt_places_seed(db_session, fixture=missing, state=marker)
    assert result["places_replaced"] == 0
    assert await mf.count_by_source(db_session, mf.SOURCE) == before

    broken = tmp_path / "broken" / "merchant_fixture.json.gz"
    broken.parent.mkdir()
    broken.write_bytes(b"not a gzip file")
    result = await mf.adopt_places_seed(db_session, fixture=broken, state=marker)
    assert result["places_replaced"] == 0
    assert await mf.count_by_source(db_session, mf.SOURCE) == before


@pytest.mark.asyncio
async def test_a_database_without_the_places_reloads_whatever_the_marker_says(
    db_session: AsyncSession, tmp_path: pathlib.Path
) -> None:
    """#1383: the marker lives beside the database, so a restored or a demo database met a marker
    saying "done" and never loaded. The marker is checked against the ledger now."""
    await _seed_categories(db_session, "cat_groceries", "cat_health", "cat_pets")
    fixture = _fixture(tmp_path, RECORDS)
    marker = tmp_path / "marker.json"
    await mf.adopt_places_seed(db_session, fixture=fixture, state=marker)
    await db_session.execute(MerchantAlias.__table__.delete().where(MerchantAlias.source == mf.SOURCE))
    await db_session.execute(Merchant.__table__.delete().where(Merchant.source == mf.SOURCE))
    again = await mf.adopt_places_seed(db_session, fixture=fixture, state=marker)
    assert again["skipped"] == 0 and again["places_inserted"] > 0


@pytest.mark.asyncio
@pytest.mark.parametrize("content", [b"", gzip.compress(b"")], ids=["zero-bytes", "zero-lines"])
async def test_an_empty_fixture_keeps_the_places_already_loaded_and_health_says_so(
    content: bytes, client: AsyncClient, db_session: AsyncSession, tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    """#1383: an empty file fingerprints as a new version and reads without an error, so every
    places row was retired and nothing loaded in their place — the loss of a missing file, by
    another door. It is read as unreadable now, and `/health` says what the last start found."""
    monkeypatch.setattr(mf, "fixture_state", "pending")
    await _seed_categories(db_session, "cat_groceries", "cat_health", "cat_pets")
    marker = tmp_path / "marker.json"
    await mf.adopt_places_seed(db_session, fixture=_fixture(tmp_path, RECORDS), state=marker)
    before = await mf.count_by_source(db_session, mf.SOURCE)
    assert before > 0
    assert (await client.get("/health")).json()["places"] == {"fixture": "ok"}

    empty = tmp_path / "empty" / "merchant_fixture.jsonl.gz"
    empty.parent.mkdir()
    empty.write_bytes(content)
    with caplog.at_level(logging.WARNING, logger=mf.logger.name):
        result = await mf.adopt_places_seed(db_session, fixture=empty, state=marker)
    assert result["places_replaced"] == 0
    assert await mf.count_by_source(db_session, mf.SOURCE) == before
    assert "could not be read" in caplog.text
    assert (await client.get("/health")).json()["places"] == {"fixture": "unreadable"}


@pytest.mark.asyncio
async def test_health_says_the_fixture_is_missing(
    client: AsyncClient, db_session: AsyncSession, tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    """#1383: a missing fixture keeps the list, and a WARNING alone said so — in a journal a monitor
    does not read. `/health` carries it; before the first adoption since start it says "pending"
    (#1887), never `null`, which read as a fault."""
    monkeypatch.setattr(mf, "fixture_state", "pending")
    assert (await client.get("/health")).json()["places"] == {"fixture": "pending"}
    with caplog.at_level(logging.WARNING, logger=mf.logger.name):
        await mf.adopt_places_seed(
            db_session, fixture=tmp_path / "gone" / "merchant_fixture.jsonl.gz", state=tmp_path / "marker.json"
        )
    assert "is not installed" in caplog.text
    assert (await client.get("/health")).json()["places"] == {"fixture": "missing"}
