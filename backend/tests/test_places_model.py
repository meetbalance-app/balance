"""#1302: the places model answers only above a threshold calibrated on this install's
dictionary-decided rows (since #1310 the answer is held as a proposal), loads lazily, and stands
behind the reader's own model. NO MODEL SHIPS (backend-architecture.md, "Measured and not shipped"):
these tests run on one built here in the shipped format, and the last one pins that an install
has none (#1971)."""
from __future__ import annotations

import hashlib
import json
import pickle
from datetime import date
from pathlib import Path

import numpy as np
import pytest
from sqlalchemy import select

from app.models.categorization_governance import CategorizationDecision
from app.models.transaction import Transaction
from app.services import categorization, places_model
from app.services.automatic_filing import HELD_OUTSIDE_CUT
from app.services.categorization import _evaluate_ml_fallback
from app.services.places_model import NEVER_AUTO, build_vectorizers, choose_threshold, text_for


def _tiny_model(path: Path) -> None:
    """A two-class model on two words, in the shipped format."""
    from scipy.sparse import hstack
    from sklearn.linear_model import SGDClassifier

    word, char = build_vectorizers()
    texts = [text_for("Bakkerij Zonneschijn", None)] * 40 + [text_for("Kapsalon Knip", None)] * 40
    y = np.array(["cat_groceries"] * 40 + ["cat_personal_care"] * 40)
    X = hstack([word.transform(texts), char.transform(texts)]).tocsr()
    clf = SGDClassifier(loss="log_loss", alpha=1e-4, random_state=1).fit(X, y)
    with open(path, "wb") as fh:
        pickle.dump({"format": places_model.MODEL_FORMAT, "normaliser_version": places_model.NORMALISER_VERSION,
                     "n_features": places_model.N_FEATURES, "classes": list(clf.classes_), "clf": clf, "trained_at": "test", "rows": 80}, fh)


def test_text_for_reads_name_then_description_through_the_normaliser() -> None:
    assert text_for("BEA, Betaalpas | BAKKERIJ ZON 123,PAS301 | NR:1", None) == "bakkerij zon 123"
    assert text_for("C&A", "SEPA iDEAL") == "c en a sepa ideal"
    assert text_for(None, None) == ""


def test_the_threshold_is_the_lowest_confidence_that_is_ninety_eight_percent_right_over_fifty() -> None:
    perfect = [(0.99 - i * 0.001, True) for i in range(60)]
    assert choose_threshold(perfect) == pytest.approx(0.99 - 59 * 0.001)
    spoiled = perfect[:50] + [(0.90, False)] * 3 + [(0.89, True)] * 20
    # one wrong in fifty-one is still 98 %; the second is not — the threshold stops at the first
    assert choose_threshold(spoiled) == pytest.approx(0.90)
    assert choose_threshold(perfect[:30]) == NEVER_AUTO  # too few to say
    assert choose_threshold([(0.9, i % 2 == 0) for i in range(200)]) == NEVER_AUTO


def test_the_model_loads_lazily_and_refuses_another_normaliser(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "places_model.pkl"
    _tiny_model(path)
    monkeypatch.setattr(places_model, "MODEL_PATH", path)
    monkeypatch.setattr(places_model, "MODEL_SHA256", hashlib.sha256(path.read_bytes()).hexdigest())
    monkeypatch.setattr(places_model._model, "available", lambda p=path: p.is_file())
    monkeypatch.setattr(places_model._model, "_load", lambda p=path: places_model._PlacesModel._load(places_model._model, p))
    places_model.forget()
    assert places_model._model._clf is None, "nothing is loaded at import"
    hit = places_model.suggest("Bakkerij Zonneschijn Voorbeeldstad", None)
    assert hit is not None and hit.category_id == "cat_groceries" and hit.confidence > 0.5
    assert places_model._model._clf is not None, "the first row loaded it"
    # a model from another normaliser is not loaded
    with open(path, "rb") as fh:
        data = pickle.load(fh)  # noqa: S301 — a file this test wrote
    data["normaliser_version"] = places_model.NORMALISER_VERSION + 1
    with open(path, "wb") as fh:
        pickle.dump(data, fh)
    # the file is named by its digest, so the normaliser is what refuses it (#1770)
    monkeypatch.setattr(places_model, "MODEL_SHA256", hashlib.sha256(path.read_bytes()).hexdigest())
    places_model.forget()
    assert places_model.suggest("Bakkerij Zonneschijn", None) is None
    places_model.forget()


def _tx(name: str) -> Transaction:
    return Transaction(id="t", account_id=None, booking_date=None, amount=-12.0, currency="EUR", counterparty_name=name, description="BEA")


def test_the_places_model_answers_only_above_its_calibrated_threshold(monkeypatch: pytest.MonkeyPatch) -> None:
    # It ANSWERS here; whether the answer is FILED is the automatic cut's call — the test below.
    monkeypatch.setattr(categorization, "suggest_from_text", lambda *a, **k: [])          # the reader's model has nothing
    monkeypatch.setattr(categorization, "places_suggest", lambda n, d: places_model.PlacesSuggestion("cat_groceries", 0.9))
    monkeypatch.setattr(categorization, "places_auto_threshold", lambda: None)             # never calibrated: suggests, files nothing
    assert not _evaluate_ml_fallback(_tx("Bakkerij X"), ml_enabled=True, ml_confidence_threshold=0.65).matched
    monkeypatch.setattr(categorization, "places_auto_threshold", lambda: 0.95)             # calibrated above this row
    assert not _evaluate_ml_fallback(_tx("Bakkerij X"), ml_enabled=True, ml_confidence_threshold=0.65).matched
    monkeypatch.setattr(categorization, "places_auto_threshold", lambda: 0.85)
    ev = _evaluate_ml_fallback(_tx("Bakkerij X"), ml_enabled=True, ml_confidence_threshold=0.65)
    assert ev.matched and ev.category_id == "cat_groceries" and ev.source == "ml" and ev.detail["model"] == "places"
    # a payment channel without a party never reaches it
    assert not _evaluate_ml_fallback(_tx("AAB RETAIL INZ TIKKIE"), ml_enabled=True, ml_confidence_threshold=0.65).matched


@pytest.mark.asyncio
async def test_a_places_answer_is_held_as_a_proposal_and_never_filed(db_session, monkeypatch: pytest.MonkeyPatch) -> None:
    """ABOVE ITS LINE THE PLACES MODEL ANSWERS; SINCE THE CUT OF #1310 IT NEVER FILES. The test above
    was named "files" and asserted only the stage's `matched`, which stayed true when the automatic
    cut arrived: no trusted pair has the `ml` stage in it, so the row waits in Uncategorized and the
    places answer is the question's proposal. Asserted through `apply_categorization`, where the
    filing happens."""
    # The engine asks both models once for the whole batch (#1533).
    monkeypatch.setattr(categorization, "suggest_many_from_text", lambda rows: [[] for _ in rows])
    monkeypatch.setattr(categorization, "places_suggest_many",
                        lambda rows: [places_model.PlacesSuggestion("cat_groceries", 0.9) for _ in rows])
    monkeypatch.setattr(categorization, "places_auto_threshold", lambda: 0.85)
    tx = Transaction(id="t_places_held", account_id=None, booking_date=date(2026, 5, 1), amount=-12.0,
                     currency="EUR", counterparty_name="Zqxwv", description=None)
    db_session.add(tx)
    await db_session.flush()

    await categorization.apply_categorization(db_session, [tx])
    await db_session.flush()  # the engine adds its decision rows without flushing them

    assert tx.category_id == "cat_uncategorized"
    assert tx.categorization_source is None  # nothing automatic was applied to it
    decision = (
        await db_session.execute(
            select(CategorizationDecision).where(CategorizationDecision.transaction_id == "t_places_held")
        )
    ).scalar_one()
    assert decision.stage_name == "ml"
    assert decision.chosen_category_id == "cat_groceries"  # the proposal survives
    assert decision.explanation_json["held"] == HELD_OUTSIDE_CUT


@pytest.mark.asyncio
async def test_calibrate_writes_the_threshold_beside_the_database(db_session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "places_model.pkl"
    _tiny_model(path)
    monkeypatch.setattr(places_model, "MODEL_PATH", path)
    monkeypatch.setattr(places_model._model, "available", lambda p=path: p.is_file())
    monkeypatch.setattr(places_model._model, "_load", lambda p=path: places_model._PlacesModel._load(places_model._model, p))
    monkeypatch.setattr(places_model._model, "version", lambda p=path: "test-version")
    state = tmp_path / "places_model.state.json"
    monkeypatch.setattr(places_model._model, "state_path", lambda: state)
    places_model.forget()
    out = await places_model.calibrate(db_session)          # no dictionary rows in the test ledger
    assert out["calibrated"] and out["rows"] == 0 and out["threshold"] == NEVER_AUTO
    written = json.loads(state.read_text())
    assert written["model_version"] == "test-version" and written["threshold"] == NEVER_AUTO
    assert places_model.auto_threshold() == NEVER_AUTO
    again = await places_model.calibrate(db_session)        # cheap: the state matches the model
    assert again["calibrated"] and again["threshold"] == NEVER_AUTO
    places_model.forget()


def test_no_model_ships_so_an_install_gets_no_places_answer() -> None:
    """The tests above build their model; an install has none, so the stage answers nothing there.
    The day a model ships this fails, and the tests above move onto it."""
    places_model.forget()
    assert places_model.MODEL_SHA256 is None
    assert places_model.suggest("Bakkerij Zonneschijn Voorbeeldstad", None) is None
    assert places_model.suggest_many([("Kapsalon Knip", None)]) == [None]
    places_model.forget()
