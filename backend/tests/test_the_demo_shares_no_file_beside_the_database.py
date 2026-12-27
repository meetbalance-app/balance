"""A demo's backend keeps a model and a places marker of its own, never the operator's (#2100).

The categorisation model and the places-fixture marker live beside the database
(`categorization_ml._ModelCache.model_path`, `merchant_fixture.state_path`), and the demo's
databases (`balance_demo.db`, `balance_demo_us.db`) lie beside the operator's `balance.db`. So the
three backends shared one model file and one marker: a reset in the demo deleted the operator's
model, a re-sort there overwrote it under the demo's key (which the operator's backend then
refuses), and the demo's start wrote the operator's marker. Measured here:

- `balance.db` keeps the names it always had, and each demo database has a model and a marker of
  its own beside it;
- forgetting what the demo learned deletes the demo's model and its signature, never the
  operator's; emptying the demo's marker leaves the operator's as it was.

The external model's answers (`model_answers.cache_path`) and the places model's calibrated
threshold (`places_model._PlacesModel.state_path`) spelled `db.parent / name` themselves after that,
so a demo visitor's hard delete of a category rewrote the operator's answers and a demo's
calibration would write the operator's threshold (#2143). Measured here as well.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import MethodType, SimpleNamespace

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.category import Category
from app.services import (
    categorization_ml,
    categorization_reset,
    merchant_fixture,
    model_answers,
    places_model,
)

SQLITE = "sqlite+aiosqlite:///"
DATABASES = ("balance.db", "balance_demo.db", "balance_demo_us.db")

# The method itself, taken when this module is collected: the suite's session fixture
# (`conftest._ml_model_stays_out_of_the_repo`) points it into a temporary directory before any test.
_MODEL_PATH = categorization_ml._ModelCache.model_path


def _on(monkeypatch: pytest.MonkeyPatch, database: Path) -> None:
    """The backend whose `DATABASE_URL` names `database`, with the model where that backend keeps it."""
    assert _MODEL_PATH.__name__ == "model_path", "taken after the suite pointed it elsewhere"
    monkeypatch.setattr(categorization_ml, "get_settings", lambda: SimpleNamespace(DATABASE_URL=f"{SQLITE}{database}"))
    # On the cache itself: a test elsewhere leaves the suite's path on the instance, over the class.
    monkeypatch.setattr(categorization_ml._cache, "model_path", MethodType(_MODEL_PATH, categorization_ml._cache))


def test_the_operators_model_and_marker_keep_their_names(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _on(monkeypatch, tmp_path / "balance.db")
    assert categorization_ml.model_file() == tmp_path / "categorization_model.pkl"
    marker = merchant_fixture.state_path(database_url=f"{SQLITE}{tmp_path / 'balance.db'}")
    assert marker == tmp_path / "places_fixture.state.json"


def test_each_demo_database_has_a_model_of_its_own(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    models = []
    for name in DATABASES:
        _on(monkeypatch, tmp_path / name)
        models.append(categorization_ml.model_file())
    assert len(set(models)) == len(DATABASES), models
    assert {model.parent for model in models} == {tmp_path}
    signatures = {categorization_ml.signature_file(model) for model in models}
    assert len(signatures) == len(DATABASES), signatures


def test_each_demo_database_has_a_places_marker_of_its_own(tmp_path: Path) -> None:
    markers = [merchant_fixture.state_path(database_url=f"{SQLITE}{tmp_path / name}") for name in DATABASES]
    assert len(set(markers)) == len(DATABASES), markers
    assert {marker.parent for marker in markers} == {tmp_path}


@pytest.mark.asyncio
async def test_forgetting_in_the_demo_deletes_the_demos_model_only(
    db_session: AsyncSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _on(monkeypatch, tmp_path / "balance.db")
    operators = categorization_ml.model_file()
    _on(monkeypatch, tmp_path / "balance_demo.db")
    demos = categorization_ml.model_file()
    for model in (operators, demos):
        model.write_bytes(b"a model")
        categorization_ml.signature_file(model).write_bytes(b"0" * 64)

    out = await categorization_reset.forget_learning(db_session)

    assert out["model_removed"] == 1
    assert operators.read_bytes() == b"a model"
    assert categorization_ml.signature_file(operators).exists()
    assert not demos.exists() and not categorization_ml.signature_file(demos).exists()


def test_emptying_the_demos_marker_leaves_the_operators(tmp_path: Path) -> None:
    operators = merchant_fixture.state_path(database_url=f"{SQLITE}{tmp_path / 'balance.db'}")
    state = {"fixture_version": "v1", "countries": ["NL"], "all_countries": True}
    operators.write_text(json.dumps(state), encoding="utf-8")

    merchant_fixture.refill_at_next_start(merchant_fixture.state_path(database_url=f"{SQLITE}{tmp_path / 'balance_demo.db'}"))

    assert json.loads(operators.read_text(encoding="utf-8")) == state


@contextmanager
def _backend(database: Path, *, demo: bool = False) -> Iterator[None]:
    """The backend whose `DATABASE_URL` names `database`, as `main.py` starts the demo's: the flag
    and the marker beside it. Settings are cached, so the cache is dropped on the way in and out."""
    try:
        with pytest.MonkeyPatch.context() as mp:
            mp.setenv("DATABASE_URL", f"{SQLITE}{database}")
            if demo:
                mp.setenv("DEMO_INSTANCE", "true")
                mp.setenv("BALANCE_DEMO_SUBPROCESS", "true")
            get_settings.cache_clear()
            yield
    finally:
        get_settings.cache_clear()


def test_the_model_answers_and_the_places_threshold_each_have_one_per_database(tmp_path: Path) -> None:
    files = {}
    for name in DATABASES:
        with _backend(tmp_path / name):
            files[name] = (model_answers.cache_path(), places_model._model.state_path())
    assert files["balance.db"] == (tmp_path / "model_proposals.json", tmp_path / "places_model.state.json")
    assert files["balance_demo.db"] == (
        tmp_path / "balance_demo.model_proposals.json",
        tmp_path / "balance_demo.places_model.state.json",
    )
    answers, thresholds = zip(*files.values(), strict=True)
    assert len(set(answers)) == len(set(thresholds)) == len(DATABASES), files


@pytest.mark.asyncio
async def test_a_hard_delete_in_the_demo_leaves_the_operators_model_answers(
    client: AsyncClient, db_session: AsyncSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gone = "cat_demo_2143"
    db_session.add(Category(id=gone, name="Demo 2143", color="#5f8068", icon="tag"))
    await db_session.commit()
    certain = {"category_id": gone, "certainty": "certain", "alternatives": []}
    operators = tmp_path / "model_proposals.json"
    held = json.dumps({"answers": {"name:shop": certain}})
    operators.write_text(held, encoding="utf-8")
    demos = tmp_path / "balance_demo.model_proposals.json"
    demos.write_text(held, encoding="utf-8")
    monkeypatch.setattr(model_answers, "_cache", None)

    with _backend(tmp_path / "balance_demo.db", demo=True):
        resp = await client.delete(f"/api/v1/categories/{gone}?hard=true")

    assert resp.status_code == 204, resp.text
    assert operators.read_text(encoding="utf-8") == held
    # The demo's own answers let go of the id, as the operator's do on the operator's delete.
    released = json.loads(demos.read_text(encoding="utf-8"))["answers"]["name:shop"]
    assert (released["category_id"], released["certainty"]) == (None, "doubt")


@pytest.mark.asyncio
async def test_a_calibration_in_the_demo_leaves_the_operators_places_threshold(
    db_session: AsyncSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    operators = tmp_path / "places_model.state.json"
    state = json.dumps({"model_version": "operator", "threshold": 0.93, "rows": 400})
    operators.write_text(state, encoding="utf-8")
    monkeypatch.setattr(places_model._model, "available", lambda: True)
    monkeypatch.setattr(places_model._model, "version", lambda: "demo")

    with _backend(tmp_path / "balance_demo.db", demo=True):
        out = await places_model.calibrate(db_session, force=True)

    assert out["calibrated"], out
    assert operators.read_text(encoding="utf-8") == state
    demos = json.loads((tmp_path / "balance_demo.places_model.state.json").read_text(encoding="utf-8"))
    assert demos["model_version"] == "demo"
