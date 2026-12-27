"""#1533: a full re-sort asks each model once per batch and reads the dictionary and the memory once
per run, and files every row exactly as the row-by-row engine did.

Both models read every row on its own, so asking them for a batch cannot move a row's answer; these
tests hold that to the row, with models trained here on made-up names that no dictionary, word list
or rule knows.
"""
from __future__ import annotations

import hashlib
import json
import pickle
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.categorization_governance import CategorizationDecision
from app.models.rule import Rule
from app.models.transaction import Transaction
from app.services import categorization, categorization_ml, places_model
from app.services.categorization import recategorize_all
from app.services.categorization_ml import (
    _build_feature_row,
    _build_pipeline,
    _fit_and_persist,
    _ModelCache,
)
from app.services.category_memory import remember_override
from app.services.places_model import build_vectorizers, text_for
from tests.test_merchant_lookup import _seed as _seed_alias

# A made-up name per category for the reader's model, and two for the places model. No two share a
# word or a three-letter piece, so each model is sure of its own names and of nothing else.
OWN = {
    "cat_dining": "Florquist",
    "cat_entertainment": "Wobbelink",
    "cat_home": "Hampertoft",
    "cat_transport": "Brandelmoor",
}
PLACES = {"cat_groceries": "Zqxwv Jyk", "cat_personal_care": "Uzhgy Pfetz"}


def _write_own_model(path: Path) -> None:
    """The reader's model in the shipped pipeline and format, calibrated at 0.5 (the policy's 0.65
    stays the floor). The statement lines are the same for every category: they say nothing, and
    they widen the vocabulary so the stacked features stay sparse whatever the batch, as they are
    on a real ledger. A tiny vocabulary can tip one row dense and a batch sparse, and the two
    products round differently in the last bit."""
    labels = sorted(OWN)
    rows: list[list[object]] = []
    classes: list[int] = []
    for index, category in enumerate(labels):
        for i in range(30):
            rows.append(
                _build_feature_row(
                    counterparty_name=OWN[category],
                    description=f"ref {i:02d}",
                    amount=-10.0 - i % 5,
                    booking_date=date(2026, 5, 1 + i % 28),
                    counterparty_iban=None,
                )
            )
            classes.append(index)
    _fit_and_persist(
        _build_pipeline(), np.array(rows, dtype=object), np.array(classes), labels, path, auto_threshold=0.5
    )


def _write_places_model(path: Path) -> None:
    """The places model in the shipped format, as `test_places_model._tiny_model` writes one."""
    from scipy.sparse import hstack
    from sklearn.linear_model import SGDClassifier

    word, char = build_vectorizers()
    texts = [text_for(name, None) for name in PLACES.values() for _ in range(40)]
    y = np.array([category for category in PLACES for _ in range(40)])
    X = hstack([word.transform(texts), char.transform(texts)]).tocsr()
    clf = SGDClassifier(loss="log_loss", alpha=1e-4, random_state=1).fit(X, y)
    with open(path, "wb") as fh:
        pickle.dump(
            {"format": places_model.MODEL_FORMAT, "normaliser_version": places_model.NORMALISER_VERSION,
             "n_features": places_model.N_FEATURES, "classes": list(clf.classes_), "clf": clf,
             "trained_at": "test", "rows": len(texts)},
            fh,
        )


@pytest.fixture
def two_models(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Both models on disk in a temporary directory, the places model calibrated at 0.7."""
    own = tmp_path / "categorization_model.pkl"
    _write_own_model(own)
    monkeypatch.setattr(categorization_ml._cache, "model_path", lambda: own)
    places = tmp_path / "places_model.pkl"
    _write_places_model(places)
    monkeypatch.setattr(places_model, "MODEL_SHA256", hashlib.sha256(places.read_bytes()).hexdigest())
    state = tmp_path / "places_model.state.json"
    state.write_text(json.dumps({"model_version": "test-version", "threshold": 0.7}), encoding="utf-8")
    monkeypatch.setattr(places_model, "MODEL_PATH", places)
    monkeypatch.setattr(places_model._model, "available", lambda p=places: p.is_file())
    monkeypatch.setattr(places_model._model, "_load", lambda p=places: places_model._PlacesModel._load(places_model._model, p))
    monkeypatch.setattr(places_model._model, "version", lambda p=places: "test-version")
    monkeypatch.setattr(places_model._model, "state_path", lambda: state)
    categorization_ml.forget_model()
    places_model.forget()
    yield
    categorization_ml.forget_model()
    places_model.forget()


# ── each model: a batch answers every row as the row alone ───────────────────────────────────────

ROWS: list[tuple[str | None, str | None, float]] = [
    ("Florquist", None, -12.0),
    ("Brandelmoor", "Kaartje", -40.0),
    ("Zqxwv Jyk", None, -9.0),  # a name the reader's model never saw: every class unsure
    (None, None, -1.0),  # nothing to read: no answer, and not sent to the model
    ("Wobbelink", "BEA", 20.0),
    ("Hampertoft 1234", None, -3.0),
]


def _feature_rows() -> list[list[object]]:
    return [
        _build_feature_row(counterparty_name=name, description=description, amount=amount,
                           booking_date=date(2026, 5, 3), counterparty_iban=None)
        for name, description, amount in ROWS
    ]


def _answers(rows: list[list[Any]]) -> tuple[list[list[str]], list[float]]:
    """Each row's categories in order, and every confidence in one list."""
    return [[s.category_id for s in row] for row in rows], [s.confidence for row in rows for s in row]


def _trained_cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _ModelCache:
    path = tmp_path / "model.pkl"
    _write_own_model(path)
    cache = _ModelCache()
    monkeypatch.setattr(cache, "model_path", lambda: path)
    return cache


def test_the_readers_model_answers_a_batch_as_it_answers_each_row(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cache = _trained_cache(tmp_path, monkeypatch)
    rows = _feature_rows()
    alone = [cache.suggest(row) for row in rows]
    real = cache._pipeline.predict_proba
    calls: list[int] = []

    def counting(X: Any) -> Any:
        calls.append(len(X))
        return real(X)

    monkeypatch.setattr(cache._pipeline, "predict_proba", counting)

    together = cache.suggest_many(rows)

    assert calls == [5], "one predict_proba for the five rows with something to read"
    ids, confidences = _answers(together)
    assert ids == _answers(alone)[0]
    assert confidences == pytest.approx(_answers(alone)[1])
    assert ids[0][0] == "cat_dining" and ids[3] == []  # it does answer: not two empty lists agreeing


def test_an_older_text_only_model_answers_a_batch_as_it_answers_each_row(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A pickle from before the tabular features refuses the feature rows and is asked in its own
    shape, for a batch as for a row."""
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import Pipeline

    labels = sorted(OWN)
    texts = [f"{OWN[c].lower()} {OWN[c].lower()} ref {i:02d}" for c in labels for i in range(10)]
    y = [index for index in range(len(labels)) for _ in range(10)]
    pipeline = Pipeline([("tfidf", TfidfVectorizer()), ("clf", LogisticRegression())]).fit(texts, y)
    path = tmp_path / "legacy.pkl"
    with open(path, "wb") as fh:
        pickle.dump({"pipeline": pipeline, "labels": labels}, fh)
    # signed as this install signs a model (#1770): the older shape is about the features, not the file
    categorization_ml.signature_file(path).write_bytes(categorization_ml._signature(path.read_bytes()))
    cache = _ModelCache()
    monkeypatch.setattr(cache, "model_path", lambda: path)
    rows = _feature_rows()
    alone = [cache.suggest(row) for row in rows]

    together = cache.suggest_many(rows)

    ids, confidences = _answers(together)
    assert ids == _answers(alone)[0]
    assert confidences == pytest.approx(_answers(alone)[1])
    assert ids[0][0] == "cat_dining"


def test_a_batch_the_model_refuses_is_asked_row_by_row(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cache = _trained_cache(tmp_path, monkeypatch)
    rows = _feature_rows()
    alone = [cache.suggest(row) for row in rows]
    real = cache._pipeline.predict_proba

    def one_at_a_time(X: Any) -> Any:
        if len(X) > 1:
            raise ValueError("this model reads one row at a time")
        return real(X)

    monkeypatch.setattr(cache._pipeline, "predict_proba", one_at_a_time)

    together = cache.suggest_many(rows)

    ids, confidences = _answers(together)
    assert ids == _answers(alone)[0] and ids[0][0] == "cat_dining"
    assert confidences == pytest.approx(_answers(alone)[1])


def test_the_places_model_answers_a_batch_as_it_answers_each_row(
    two_models: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    rows = [("Zqxwv Jyk", None), ("Uzhgy Pfetz", "BEA 12:01"), (None, None), ("Onbekend Plopper", None)]
    alone = [places_model.suggest(name, description) for name, description in rows]
    real = places_model._model.predict_proba
    calls: list[int] = []

    def counting(texts: list[str]) -> Any:
        calls.append(len(texts))
        return real(texts)

    monkeypatch.setattr(places_model._model, "predict_proba", counting)

    together = places_model.suggest_many(rows)

    assert calls == [3], "one predict_proba for the three rows with something to read"
    assert [a and a.category_id for a in together] == [a and a.category_id for a in alone]
    assert [a.confidence for a in together if a] == pytest.approx([a.confidence for a in alone if a])
    assert together[0] is not None and together[0].category_id == "cat_groceries" and together[2] is None


# ── the engine: a full re-sort files every row as the row-by-row engine did ────────────────────────

# One row for every stage, and the same counterparties again in later batches of four.
LEDGER: list[tuple[str, str | None, str | None, float, dict[str, Any]]] = [
    ("t01", "Eigen Spaarrekening", None, -100.0, {"is_internal_transfer": True}),
    ("t02", "Maple Vendel", None, -29.0, {"is_manual_override": True, "category_id": "cat_education"}),
    ("t03", "Grolsch Kwak", None, -20.0, {}),  # the rule
    ("t04", "Maple Vendel", None, -30.0, {}),  # the memory t02 taught
    ("t05", "Kwebbel Kadootjes", None, -15.0, {}),  # the dictionary
    ("t06", "Tandarts Smit", None, -80.0, {}),  # the type-of-business word
    ("t07", "Xerbo Tlim", None, 2500.0, {"raw_payload": {"bank_transaction_code": {"subfamily": "SALA"}}}),
    ("t08", "Florquist", None, -12.0, {}),  # the reader's model
    ("t09", "Brandelmoor", None, -40.0, {}),
    ("t10", "Zqxwv Jyk", None, -9.0, {}),  # the places model
    ("t11", "Uzhgy Pfetz", None, -25.0, {}),
    ("t12", "AAB RETAIL INZ TIKKIE", "SEPA iDEAL", -5.0, {}),  # a channel without a party: never asked
    ("t13", "Onbekend Plopper", None, 50.0, {}),  # nothing knows it
    ("t14", "Kwebbel Kadootjes", None, -16.0, {}),
    ("t15", "Maple Vendel", None, -31.0, {}),
    ("t16", "Florquist", None, -13.0, {}),
    ("t17", "Zqxwv Jyk", None, -8.0, {}),
]


async def _seed_ledger(db: AsyncSession) -> None:
    rows: dict[str, Transaction] = {}
    for tid, name, description, amount, extra in LEDGER:
        flags = {"is_manual_override": False, "is_locked_by_user": False, "is_internal_transfer": False, **extra}
        rows[tid] = Transaction(id=tid, account_id=None, booking_date=date(2026, 5, 3), amount=amount,
                                currency="EUR", counterparty_name=name, description=description, **flags)
    db.add_all(rows.values())
    db.add(Rule(pattern="grolsch kwak", match_field="counterparty_name", category_id="cat_sport", priority=5))
    await db.flush()
    await _seed_alias(db, "kwebbel kadootjes", "cat_shopping")
    await remember_override(db, rows["t02"], "cat_education")
    await db.commit()


async def _file_row_by_row(db: AsyncSession) -> None:
    """One row per call, so the models once per row and the dictionary and the memory read afresh
    for every row: the engine as it was before #1533, at its most row-by-row."""
    for tx in (await db.execute(select(Transaction).order_by(Transaction.id))).scalars().all():
        await categorization.apply_categorization(db, [tx])
    await db.commit()


async def _forget_the_filing(db: AsyncSession) -> None:
    await db.execute(delete(CategorizationDecision).execution_options(synchronize_session=False))
    await db.execute(
        update(Transaction)
        .where(Transaction.is_manual_override.is_(False))
        .values(category_id=None, categorization_source=None, default_category_id=None,
                categorization_confidence=None)
        .execution_options(synchronize_session=False)
    )
    await db.commit()
    db.expire_all()


async def _outcome(db: AsyncSession) -> tuple[dict[str, tuple[Any, ...]], dict[str, float | None]]:
    """Per row: the category, the source, the default and the decision's stage, answer and hold;
    and, apart, the confidence."""
    db.expire_all()
    rows = (await db.execute(select(Transaction))).scalars().all()
    decisions = {d.transaction_id: d for d in (await db.execute(select(CategorizationDecision))).scalars().all()}
    filed: dict[str, tuple[Any, ...]] = {}
    confidence: dict[str, float | None] = {}
    for tx in rows:
        decision = decisions.get(tx.id)
        filed[tx.id] = (
            tx.category_id,
            tx.categorization_source,
            tx.default_category_id,
            decision.stage_name if decision else None,
            decision.chosen_category_id if decision else None,
            decision.explanation_json.get("held") if decision else None,
        )
        confidence[tx.id] = tx.categorization_confidence
    return filed, confidence


@pytest.mark.asyncio
async def test_a_full_resort_files_every_row_as_the_row_by_row_engine_did(
    db_session: AsyncSession, two_models: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _seed_ledger(db_session)
    assert categorization_ml._cache._try_load()
    pipeline = categorization_ml._cache._pipeline
    real_predict = pipeline.predict_proba
    own_calls: list[int] = []

    def counting(X: Any) -> Any:
        own_calls.append(len(X))
        return real_predict(X)

    monkeypatch.setattr(pipeline, "predict_proba", counting)

    # BEFORE: no batch's answers, so every row asks the models itself.
    real_batch = categorization._predict_batch
    monkeypatch.setattr(categorization, "_predict_batch", lambda rows: [None] * len(rows))
    await _file_row_by_row(db_session)
    before, before_confidence = await _outcome(db_session)
    asked_alone = len(own_calls)

    # NOW: a full re-sort in batches of four, the models once per batch, the caches once per run.
    await _forget_the_filing(db_session)
    own_calls.clear()
    batches: list[int] = []

    def counting_batch(rows: list[Transaction]) -> Any:
        batches.append(len(rows))
        return real_batch(rows)

    monkeypatch.setattr(categorization, "_predict_batch", counting_batch)
    monkeypatch.setattr(categorization, "_RECATEGORIZE_BATCH_SIZE", 4)
    await recategorize_all(db_session, refresh_subscriptions=False)
    now, now_confidence = await _outcome(db_session)

    differs = {tid: (before[tid], now[tid]) for tid in before if before[tid] != now[tid]}
    assert not differs, differs
    for tid, value in before_confidence.items():
        assert now_confidence[tid] == (None if value is None else pytest.approx(value)), tid
    # Every stage decided a row, so every stage was compared.
    stages = {filed[3] for filed in now.values()}
    assert {"internal_transfer", "rule", "memory", "dictionary", "description", "txn_code", "ml", "fallback"} <= stages, stages
    # The same rows reached the model; it was asked once per batch that had any, not once per row.
    assert sum(batches) == asked_alone
    assert len(own_calls) == len([size for size in batches if size]) < asked_alone
