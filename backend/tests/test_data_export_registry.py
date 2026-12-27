"""Every model is in exactly one of the export's three lists, and the bundle says what it leaves out (#918).

The fault this guards against: the export carried six of fifty-five models and nothing noticed.
The owner's decision (20 September 2026, B): the SQLite backup is the portable copy; the export
names in `meta.omitted` what it omits and why, and a table added to the metadata without a
place in `EXPORTED`, `OMITTED` or `NOT_PERSONAL` fails here — it cannot go missing quietly.
"""

from __future__ import annotations

import importlib
import pkgutil

import pytest
from httpx import AsyncClient

import app.models as models
from app.models.base import Base
from app.services import data_export


def _registered() -> set[str]:
    """Every table in the metadata, by the name of the class mapped to it.

    Not `app.models.__all__`, which this read until #919: four mapped tables were missing
    from that list, so the test passed while they had no place. Every module of the package is
    imported first, so a model nobody re-exports still puts its table in the metadata."""
    for module in pkgutil.iter_modules(models.__path__):
        importlib.import_module(f"{models.__name__}.{module.name}")
    by_table = {mapper.class_.__tablename__: mapper.class_.__name__ for mapper in Base.registry.mappers}
    unmapped = set(Base.metadata.tables) - set(by_table)
    assert unmapped == set(), f"tables no mapped class stands for, so none can be placed: {sorted(unmapped)}"
    return {by_table[name] for name in Base.metadata.tables}


def test_every_registered_model_has_exactly_one_place() -> None:
    exported = set(data_export.EXPORTED)
    omitted = set(data_export.OMITTED)
    not_personal = set(data_export.NOT_PERSONAL)
    assert not (exported & omitted), exported & omitted
    assert not (exported & not_personal), exported & not_personal
    assert not (omitted & not_personal), omitted & not_personal
    placed = exported | omitted | not_personal
    unplaced = _registered() - placed
    assert unplaced == set(), f"models with no place in the export's lists (say what the export does with them): {sorted(unplaced)}"
    stale = placed - _registered()
    assert stale == set(), f"names in the export's lists that are no longer models: {sorted(stale)}"


def test_every_omission_carries_a_reason() -> None:
    for name, reason in {**data_export.OMITTED, **data_export.NOT_PERSONAL}.items():
        assert reason.strip(), f"{name} is listed without a reason"


@pytest.mark.asyncio
async def test_the_bundle_names_what_it_leaves_out(client: AsyncClient) -> None:
    response = await client.get("/api/v1/system/export/data")
    assert response.status_code == 200, response.text
    meta = response.json()["meta"]
    assert meta["carries"] == sorted(data_export.EXPORTED)
    named = {entry["model"] for entry in meta["omitted"]}
    assert named == set(data_export.OMITTED)
    assert all(entry["reason"] for entry in meta["omitted"])
    assert "/system/backup" in meta["portable_copy"]
