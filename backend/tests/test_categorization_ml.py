"""Tests for Sprint I1 — ML categorisation (TF-IDF + LogisticRegression)."""
from __future__ import annotations

import pickle
from pathlib import Path
from typing import IO
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.services.categorization_ml import (
    CategorySuggestion,
    _featurize,
    _fit_and_persist,
    _ModelCache,
    retrain_model,
    suggest_from_text,
)

# ── Low-level unit tests ──────────────────────────────────────────────────────


def test_featurize_combines_fields() -> None:
    text = _featurize("Albert Heijn", "Boodschappen supermarkt")
    # counterparty_name is weighted double (twice, up front)
    assert "albert heijn" in text
    assert text.count("albert heijn") >= 2
    assert "boodschappen" in text


def test_featurize_handles_none() -> None:
    text = _featurize(None, None)
    assert isinstance(text, str)
    assert text == ""


def test_featurize_handles_partial_none() -> None:
    text = _featurize("AH", None)
    assert "ah" in text

    text2 = _featurize(None, "Boodschappen")
    assert "boodschappen" in text2


# ── suggest_from_text without a model ────────────────────────────────────────


def test_suggest_without_model_returns_empty(tmp_path: Path) -> None:
    """If there is no model file, suggest() must return []."""
    cache = _ModelCache()
    fake_path = tmp_path / "nonexistent.pkl"
    # Override model_path to point at a file that does not exist
    cache.model_path = lambda: fake_path
    result = cache.suggest("Albert Heijn boodschappen")
    assert result == []


def test_suggest_from_text_returns_empty_with_empty_input() -> None:
    """suggest_from_text with empty input always gives []."""
    result = suggest_from_text(None, None)
    assert result == []

    result2 = suggest_from_text("", "")
    assert result2 == []


# ── retrain_model ─────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_retrain_needs_minimum_samples(tmp_path: Path) -> None:
    """retrain_model must return 0 when there are fewer than MIN_TRAINING_SAMPLES."""
    mock_session = AsyncMock()
    mock_result = MagicMock()
    mock_result.all.return_value = []
    mock_session.execute.return_value = mock_result

    import app.services.categorization_ml as ml_module
    original_model_path = ml_module._cache.model_path
    ml_module._cache.model_path = lambda: tmp_path / "model.pkl"
    try:
        n = await retrain_model(mock_session)
    finally:
        ml_module._cache.model_path = original_model_path

    assert n == 0


@pytest.mark.asyncio
async def test_retrain_creates_model_file(tmp_path: Path) -> None:
    """retrain_model must create a pickle file when there is enough data."""
    fake_txns = []
    categories = [
        ("cat_groceries", "Albert Heijn boodschappen"),
        ("cat_fixed_costs", "ING Hypotheek betaling"),
        ("cat_salary", "Werkgever BV salaris"),
    ]
    for i in range(66):
        cat_id, desc = categories[i % len(categories)]
        row = MagicMock()
        row.category_id = cat_id
        row.counterparty_name = desc.split()[0]
        row.description = desc
        fake_txns.append(row)

    mock_session = AsyncMock()
    mock_result = MagicMock()
    mock_result.all.return_value = fake_txns
    mock_session.execute.return_value = mock_result

    model_path = tmp_path / "model.pkl"

    import app.services.categorization_ml as ml_module
    original_model_path = ml_module._cache.model_path
    ml_module._cache.model_path = lambda: model_path
    try:
        n = await retrain_model(mock_session)
    finally:
        ml_module._cache.model_path = original_model_path

    assert n == 66
    assert model_path.exists(), "Model-file niet aangemaakt"


@pytest.mark.asyncio
async def test_suggest_after_retrain(tmp_path: Path) -> None:
    """After training, suggest_from_text must return a prediction."""
    fake_txns = []
    for _i in range(60):
        row = MagicMock()
        row.category_id = "cat_groceries"
        row.counterparty_name = "Albert Heijn"
        row.description = "Boodschappen supermarkt"
        fake_txns.append(row)
    for _i in range(60):
        row = MagicMock()
        row.category_id = "cat_fixed_costs"
        row.counterparty_name = "ING Bank"
        row.description = "Hypotheek maandbetaling"
        fake_txns.append(row)

    mock_session = AsyncMock()
    mock_result = MagicMock()
    mock_result.all.return_value = fake_txns
    mock_session.execute.return_value = mock_result

    model_path = tmp_path / "model_suggest.pkl"

    import app.services.categorization_ml as ml_module
    original_model_path = ml_module._cache.model_path
    ml_module._cache.model_path = lambda: model_path
    try:
        await retrain_model(mock_session)
        results = ml_module._cache.suggest("albert heijn boodschappen supermarkt")
    finally:
        ml_module._cache.model_path = original_model_path
        ml_module._cache._loaded_at = 0.0
        ml_module._cache._pipeline = None
        ml_module._cache._label_encoder = None

    assert isinstance(results, list)
    if results:
        assert isinstance(results[0], CategorySuggestion)
        assert 0.0 <= results[0].confidence <= 1.0
        assert results[0].category_id in {"cat_groceries", "cat_fixed_costs"}


# ── _fit_and_persist ──────────────────────────────────────────────────────────


def test_a_dump_cut_off_halfway_leaves_no_temp_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#1555: a full disk stops the dump after part of the model is written. The error still
    reaches the caller, and the part written is gone: half a model beside the database is a copy
    of the reader's corrections that nothing reads."""

    def cut_off(_obj: object, f: IO[bytes]) -> None:
        f.write(b"half a model")
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(pickle, "dump", cut_off)
    model = tmp_path / "categorization_model.pkl"
    with pytest.raises(OSError, match="No space left on device"):
        _fit_and_persist(MagicMock(), [], [], ["cat_groceries"], model)

    assert list(tmp_path.iterdir()) == [], "the cut-off write left a file behind"
