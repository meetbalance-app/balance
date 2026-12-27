"""The shipped places model — the long tail of place names as a categoriser (#1302).

WHAT IT KNOWS THAT NOTHING ELSE DOES. The dictionary knows the chains; the reader's own model knows
the reader's corrections. Neither knows the bakery, the hairdresser or the parking garage with a
name of its own — and those are most of the rows a ledger asks the reader about. This model was
trained (`scripts/train_places_model.py`) on some 700k such names with their categories from the
public place data the fixture comes from, written into the shapes banks write them in and read
through the app's own `normalize_name`; chains were left out, which is what makes a ledger's
dictionary-decided rows — chains, every one — lines the model has never seen.

WHERE IT STANDS. Behind the reader's own model in the ML stage: a counterparty the reader's
corrections know is the memory's; a counterparty the reader's model files with calibrated confidence
is that model's; what is left — the fresh install's every row, the seasoned reader's unknown
local business — is this model's to suggest on. It files without asking only above a threshold
CALIBRATED ON THIS INSTALL: the model is run over the rows the dictionary decided here (real bank
lines, labels that are 97.8 % right, counterparties the model never saw), and the threshold is the
lowest confidence above which at least fifty of them were 98 % right — the same rule and the same
floor the reader's model carries (R5). No qualifying confidence, no automatic filing; the
suggestion still stands in the trace. The figure lives in ``places_model.state.json`` beside the
database and is recomputed when the model file or the normaliser changes and after every retrain.

WHAT IT COSTS. Two hashing vectorizers (no vocabulary), one linear layer of 25 classes over 2^17
buckets in float32: ~13 MB on disk, ~30 MB resident. Loaded lazily — the first row that reaches it —
never at import, never at boot, and dropped again by `forget()`; its inference is one sparse dot
product, well under a millisecond. Nothing here runs concurrently with a retrain: the retrain owns
the thread pool while it fits, and this module fits nothing.
"""
from __future__ import annotations

import hashlib
import json
import logging
import pickle
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.services.merchant_lookup import NORMALISER_VERSION, normalize_name

logger = logging.getLogger(__name__)

MODEL_FORMAT = "places_model_v1"
N_FEATURES = 2 ** 16  # per vectorizer; two of them
MODEL_PATH = Path(__file__).resolve().parents[2] / "data" / "places_model.pkl"
# THE ONE FILE THIS CODE UNPICKLES (#1770): the SHA-256 of the shipped model, which
# `scripts/train_places_model.py` prints when it writes one. None while no model ships, and then a
# file at MODEL_PATH is not loaded; a file whose digest differs is refused before it is unpickled.
MODEL_SHA256: str | None = None
AUTO_PRECISION_FLOOR = 0.98
CALIBRATION_MIN_ABOVE = 50
NEVER_AUTO = 2.0
_STAT_THROTTLE_S = 30.0


def build_vectorizers() -> tuple[Any, Any]:
    """The two hashing vectorizers, one definition for the training script and the model alike."""
    from sklearn.feature_extraction.text import HashingVectorizer

    word = HashingVectorizer(analyzer="word", ngram_range=(1, 2), n_features=N_FEATURES, alternate_sign=False, norm="l2")
    char = HashingVectorizer(analyzer="char_wb", ngram_range=(3, 5), n_features=N_FEATURES, alternate_sign=False, norm="l2")
    return word, char


def text_for(counterparty_name: str | None, description: str | None) -> str:
    """What the model reads: the normalised name, then the normalised description — the same
    reading on the training lines and on the ledger's."""
    parts = [normalize_name(counterparty_name), normalize_name(description)]
    return " ".join(p for p in parts if p)


@dataclass(frozen=True)
class PlacesSuggestion:
    category_id: str
    confidence: float


class _PlacesModel:
    def __init__(self) -> None:
        self._clf: Any = None
        self._classes: list[str] = []
        self._vectorizers: tuple[Any, Any] | None = None
        self._loaded_mtime: float = 0.0
        self._last_stat: float = 0.0
        self._threshold: float | None = None
        self._threshold_mtime: float = 0.0
        # The (path, mtime) of the last file refused, so it is not read again until it changes.
        self._refused: tuple[Path, float] | None = None

    def available(self, path: Path = MODEL_PATH) -> bool:
        return path.is_file()

    def _load(self, path: Path = MODEL_PATH) -> bool:
        now = time.monotonic()
        if self._clf is not None and now - self._last_stat < _STAT_THROTTLE_S:
            return True
        self._last_stat = now
        if not path.is_file():
            return False
        mtime = path.stat().st_mtime
        if self._clf is not None and mtime <= self._loaded_mtime:
            return True
        if self._refused == (path, mtime):
            return False
        try:
            blob = path.read_bytes()
            if hashlib.sha256(blob).hexdigest() != MODEL_SHA256:
                return self._refuse(path, mtime, "is not the shipped model (SHA-256 differs)")
            data = pickle.loads(blob)  # noqa: S301 — unpickled only after its SHA-256 matched MODEL_SHA256
            if data.get("format") != MODEL_FORMAT:
                return self._refuse(path, mtime, f"has format {data.get('format')!r}, expected {MODEL_FORMAT!r}")
            if data.get("normaliser_version") != NORMALISER_VERSION:
                return self._refuse(path, mtime, f"was trained with normaliser {data.get('normaliser_version')}, "
                                                 f"the app has {NORMALISER_VERSION}; retrain it")
            self._clf = data["clf"]
            self._classes = [str(c) for c in data["classes"]]
            self._vectorizers = build_vectorizers()
            self._loaded_mtime = mtime
            logger.info("Places model loaded: %d classes, trained %s on %s rows.", len(self._classes), data.get("trained_at"), data.get("rows"))
            return True
        except Exception as exc:  # noqa: BLE001 — a model that cannot load is a model that does not answer
            # The kind of error, not its text: an OSError's text holds the file's full path.
            return self._refuse(path, mtime, f"could not be loaded ({type(exc).__name__})")

    def _refuse(self, path: Path, mtime: float, why: str) -> bool:
        """No model, one line that names the file and not its directory, and this file as it is now
        not read again in this process (#1780)."""
        self.forget()
        self._refused = (path, mtime)
        logger.warning("Places model %s %s; not loaded.", path.name, why)
        return False

    def forget(self) -> None:
        self._clf = None
        self._classes = []
        self._vectorizers = None
        self._loaded_mtime = 0.0
        self._last_stat = 0.0
        self._threshold = None
        self._threshold_mtime = 0.0
        self._refused = None

    def version(self, path: Path = MODEL_PATH) -> str:
        """The file's mtime and size — what the calibration is keyed on."""
        if not path.is_file():
            return ""
        st = path.stat()
        return f"{int(st.st_mtime)}-{st.st_size}-n{NORMALISER_VERSION}"

    def predict_proba(self, texts: list[str]) -> Any | None:
        """Class probabilities per text, or None without a model. numpy and scipy are imported here,
        not at module scope: the engine imports this module and the boot must not carry them."""
        if not self._load() or self._vectorizers is None:
            return None
        from scipy.sparse import hstack

        word, char = self._vectorizers
        X = hstack([word.transform(texts), char.transform(texts)]).tocsr()
        return self._clf.predict_proba(X)

    def suggest(self, counterparty_name: str | None, description: str | None) -> PlacesSuggestion | None:
        text = text_for(counterparty_name, description)
        if not text:
            return None
        proba = self.predict_proba([text])
        if proba is None:
            return None
        idx = int(proba[0].argmax())
        return PlacesSuggestion(category_id=self._classes[idx], confidence=float(proba[0][idx]))

    def suggest_many(self, rows: list[tuple[str | None, str | None]]) -> list[PlacesSuggestion | None]:
        """`suggest` for many ``(counterparty_name, description)`` rows with ONE `predict_proba`
        (#1533). The vectorizers read each text on its own and the layer is a product per row, so
        each row gets the answer `suggest` gives it alone; a row with no text gets none."""
        texts = [text_for(name, description) for name, description in rows]
        answers: list[PlacesSuggestion | None] = [None] * len(rows)
        asked = [i for i, text in enumerate(texts) if text]
        if not asked:
            return answers
        proba = self.predict_proba([texts[i] for i in asked])
        if proba is None:
            return answers
        for k, i in enumerate(asked):
            idx = int(proba[k].argmax())
            answers[i] = PlacesSuggestion(category_id=self._classes[idx], confidence=float(proba[k][idx]))
        return answers

    def state_path(self) -> Path:
        from app.core.config import beside_database, get_settings

        url = get_settings().DATABASE_URL
        if "sqlite" in url and ":memory:" not in url:
            db = Path(url.split("///", 1)[-1].split("?", 1)[0])
            if db.parent.is_dir():
                return beside_database(db, "places_model.state.json")
        return MODEL_PATH.parent / "places_model.state.json"

    def auto_threshold(self) -> float | None:
        """The calibrated threshold for this install, or None when it was never calibrated (the
        model then suggests and never files)."""
        path = self.state_path()
        try:
            mtime = path.stat().st_mtime
        except OSError:
            return None
        if mtime != self._threshold_mtime:
            try:
                state = json.loads(path.read_text(encoding="utf-8"))
                self._threshold = float(state["threshold"]) if state.get("model_version") == self.version() else None
            except (OSError, ValueError, KeyError):
                self._threshold = None
            self._threshold_mtime = mtime
        return self._threshold


_model = _PlacesModel()


def available() -> bool:
    return _model.available()


def suggest(counterparty_name: str | None, description: str | None) -> PlacesSuggestion | None:
    return _model.suggest(counterparty_name, description)


def suggest_many(rows: list[tuple[str | None, str | None]]) -> list[PlacesSuggestion | None]:
    return _model.suggest_many(rows)


def auto_threshold() -> float | None:
    return _model.auto_threshold()


def forget() -> None:
    _model.forget()


def choose_threshold(scored: list[tuple[float, bool]], *, precision_floor: float = AUTO_PRECISION_FLOOR,
                     min_above: int = CALIBRATION_MIN_ABOVE) -> float:
    """The lowest confidence above which at least ``min_above`` predictions were ``precision_floor``
    right — R5's rule — or NEVER_AUTO."""
    if len(scored) < min_above:
        return NEVER_AUTO
    ordered = sorted(scored, key=lambda s: -s[0])
    correct = 0
    best = NEVER_AUTO
    for i, (confidence, ok) in enumerate(ordered, 1):
        correct += int(ok)
        if i >= min_above and correct / i >= precision_floor:
            best = confidence
    return best


def calibration_rows_from(rows: list[tuple[str | None, str | None, str]]) -> list[tuple[float, bool]]:
    """Score the model on ``(counterparty_name, description, category)`` rows — the lines the
    dictionary decided on this install. Empty when the model is not there."""
    texts = [text_for(n, d) for n, d, _c in rows]
    keep = [i for i, t in enumerate(texts) if t]
    if not keep:
        return []
    proba = _model.predict_proba([texts[i] for i in keep])
    if proba is None:
        return []
    top = proba.argmax(axis=1)
    return [(float(proba[k][top[k]]), _model._classes[int(top[k])] == rows[i][2]) for k, i in enumerate(keep)]


async def calibrate(session: Any, *, force: bool = False) -> dict[str, Any]:
    """Measure the model on this install's dictionary-decided rows and write the threshold beside
    the database. Cheap when the state already matches the model file; ``force`` recomputes."""
    from sqlalchemy import select

    from app.models.transaction import Transaction

    out: dict[str, Any] = {"calibrated": False, "threshold": None, "rows": 0}
    if not _model.available():
        return out
    path = _model.state_path()
    version = _model.version()
    try:
        current = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        current = {}
    if not force and current.get("model_version") == version:
        out.update(calibrated=True, threshold=current.get("threshold"), rows=current.get("rows", 0))
        return out
    rows = (await session.execute(
        select(Transaction.counterparty_name, Transaction.description, Transaction.category_id).where(
            Transaction.categorization_source == "dictionary",
            Transaction.is_manual_override.is_(False),
            Transaction.is_internal_transfer.is_(False),
            Transaction.duplicate_of_id.is_(None),
            Transaction.category_id.is_not(None),
        ).limit(20_000)
    )).all()
    scored = calibration_rows_from([(n, d, str(c)) for n, d, c in rows])
    threshold = choose_threshold(scored)
    path.write_text(json.dumps({"model_version": version, "threshold": threshold, "rows": len(scored),
                                "calibrated_at": time.strftime("%Y-%m-%dT%H:%M:%S")}, indent=2), encoding="utf-8")
    _model._threshold_mtime = 0.0
    logger.info("Places model calibrated on %d dictionary-decided rows: files without asking above %s.",
                len(scored), "never" if threshold >= NEVER_AUTO else f"{threshold:.2f}")
    out.update(calibrated=True, threshold=threshold, rows=len(scored))
    return out
