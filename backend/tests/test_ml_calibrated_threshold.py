"""#1302 (owner, 22 September 2026): the model's answer counts only where it was measured 98 %
right — a threshold Balance calibrates at every retrain, never a setting. Since the cut of #1310
that answer is never filed: it waits as the question's proposal. The tests were named for filing
until #1971, for a step that files nothing."""
from __future__ import annotations

import pickle
import random
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import numpy as np
import pytest

from app.models.transaction import Transaction
from app.services import categorization, categorization_ml
from app.services.automatic_filing import HELD_OUTSIDE_CUT, held_reason
from app.services.categorization import _evaluate_ml_fallback
from app.services.categorization_ml import (
    CALIBRATION_MIN_ABOVE,
    NEVER_AUTO,
    CategorySuggestion,
    _build_feature_row,
    calibrate_auto_threshold,
)


def _rows(n: int, *, separable: bool) -> tuple[np.ndarray, np.ndarray, list[str]]:
    """``n`` rows over ``n // 3`` counterparties; separable ones carry their class in the text."""
    rng = random.Random(7)
    X, y, groups = [], [], []
    for i in range(n):
        cls = i % 2
        party = f"party{i // 3}"
        word = ("groceries" if cls == 0 else "petrol") if separable else rng.choice(["alpha", "beta", "gamma"])
        X.append(_build_feature_row(counterparty_name=f"{party} {word}", description=f"{word} line", amount=-10.0 - i,
                                    booking_date=None, counterparty_iban=None))
        y.append(cls)
        groups.append(party)
    return np.array(X, dtype=object), np.array(y), groups


def test_a_separable_model_earns_a_threshold_below_one() -> None:
    X, y, groups = _rows(240, separable=True)
    t = calibrate_auto_threshold(X, y, groups)
    assert 0.5 <= t < 1.0, t


def test_a_model_that_guesses_never_answers() -> None:
    X, y, groups = _rows(240, separable=False)
    assert calibrate_auto_threshold(X, y, groups) == NEVER_AUTO


def test_too_few_held_out_predictions_never_answer() -> None:
    X, y, groups = _rows(CALIBRATION_MIN_ABOVE - 5, separable=True)
    assert calibrate_auto_threshold(X, y, groups) == NEVER_AUTO


def _tx() -> Transaction:
    return Transaction(id="t", account_id=None, booking_date=None, amount=-12.0, currency="EUR",
                       counterparty_name="Snackbar De Hoek", description="BEA")


def test_the_model_answers_only_above_the_calibrated_threshold(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(categorization, "suggest_from_text", lambda *a, **k: [CategorySuggestion("cat_dining", 0.99)])
    monkeypatch.setattr(categorization, "ml_auto_threshold", lambda: NEVER_AUTO)
    ev = _evaluate_ml_fallback(_tx(), ml_enabled=True, ml_confidence_threshold=0.65)
    assert not ev.matched and ev.detail["reason"] == "below_threshold" and ev.detail["threshold"] == NEVER_AUTO
    monkeypatch.setattr(categorization, "ml_auto_threshold", lambda: 0.9)
    answer = _evaluate_ml_fallback(_tx(), ml_enabled=True, ml_confidence_threshold=0.65)
    assert answer.matched
    # An answer, not a filing: the cut holds every answer of this stage as a proposal (#1310).
    assert answer.category_id is not None
    assert held_reason(answer.stage_name, answer.detail, None, answer.category_id, None) == HELD_OUTSIDE_CUT
    # the policy's threshold stays the floor under a lower calibration …
    monkeypatch.setattr(categorization, "ml_auto_threshold", lambda: 0.3)
    monkeypatch.setattr(categorization, "suggest_from_text", lambda *a, **k: [CategorySuggestion("cat_dining", 0.5)])
    assert not _evaluate_ml_fallback(_tx(), ml_enabled=True, ml_confidence_threshold=0.65).matched
    # … and an uncalibrated model (an older pickle) answers at the policy's threshold alone
    monkeypatch.setattr(categorization, "ml_auto_threshold", lambda: None)
    monkeypatch.setattr(categorization, "suggest_from_text", lambda *a, **k: [CategorySuggestion("cat_dining", 0.7)])
    assert _evaluate_ml_fallback(_tx(), ml_enabled=True, ml_confidence_threshold=0.65).matched


@pytest.mark.asyncio
async def test_the_retrain_writes_the_threshold_into_the_model_and_the_run(tmp_path: Path) -> None:
    rows = []
    for i in range(120):
        r = MagicMock()
        r.category_id = "cat_groceries" if i % 2 == 0 else "cat_transport"
        r.counterparty_name = f"party{i // 3} {'groceries' if i % 2 == 0 else 'petrol'}"
        r.description = "groceries line" if i % 2 == 0 else "petrol line"
        r.counterparty_iban = None
        r.amount = -10.0 - i
        r.booking_date = None
        rows.append(r)
    session = AsyncMock()
    result = MagicMock()
    result.all.return_value = rows
    session.execute.return_value = result
    model_path = tmp_path / "model.pkl"
    original = categorization_ml._cache.model_path
    categorization_ml._cache.model_path = lambda: model_path
    try:
        n = await categorization_ml.retrain_model(session)
        with open(model_path, "rb") as fh:
            data = pickle.load(fh)  # noqa: S301 — a file this test just wrote
        assert n == 120 and "auto_threshold" in data
        assert 0.5 <= data["auto_threshold"] < 1.0, data["auto_threshold"]
        assert categorization_ml.auto_threshold() == data["auto_threshold"]
        run = next(a.args[0] for a in session.add.call_args_list)
        assert run.metrics_json["auto_threshold"] == data["auto_threshold"]
    finally:
        categorization_ml._cache.model_path = original
        categorization_ml.forget_model()
