"""
TF-IDF + tabular LogisticRegression categorisation suggestions (Layer B).

Works fully local-first: trains on the own categorised transactions
and stores the model beside the database (``config.beside_database``). No external calls.

Usage:
    suggestions = await get_suggestions(session, counterparty, description)
    # → [(cat_id, confidence), ...]  sorted by confidence DESC

Retraining:
    n = await retrain_model(session)
    # → number of training samples, or 0 if there is too little data

The model is automatically reloaded when the .pkl file is newer than the
in-memory version. It is unpickled only when the HMAC written beside it
(``categorization_model.pkl.hmac``) matches its bytes; see ``_verified_model_bytes``.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import logging
import os
import pickle
import time
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import beside_database, get_settings
from app.core.security import ml_model_signature_key
from app.core.timezone import now_utc
from app.models.transaction import Transaction

logger = logging.getLogger(__name__)

# Minimum number of training samples before we store a model. Twenty, not fifty (#1297): a reader
# sees the model generalise in the first week rather than the second month. The set is the reader's
# own corrections, nothing else, so the number is corrections.
MIN_TRAINING_SAMPLES = 20

# How many top suggestions we return.
TOP_N = 3

# THE MODEL FILES AUTOMATICALLY ONLY WHERE IT IS RIGHT 98 TIMES IN A HUNDRED. The threshold is not a
# setting: at every retrain the model is measured on its own training rows in group folds by
# counterparty — the cold case, since a counterparty the reader corrected is answered by the memory
# before the model is asked — and the threshold is the lowest confidence above which at least
# CALIBRATION_MIN_ABOVE held-out predictions were AUTO_PRECISION_FLOOR precise. When no confidence
# qualifies the threshold is NEVER_AUTO: the model still suggests, in the trace and to the screens
# that ask it, and files nothing until the reader's corrections have taught it enough: a model of
# one reader's exceptions knows none of the ordinary shops.
AUTO_PRECISION_FLOOR = 0.98
# Fifty held-out predictions, not twenty: 20 of 20 right is 98 % observed and 83 % at the low end
# of its interval; 49 of 50 is 98 % observed and about 90 %.
CALIBRATION_MIN_ABOVE = 50
CALIBRATION_FOLDS = 3
NEVER_AUTO = 2.0

# Config: categories that are never offered as ML suggestions (already
# caught by hardcoded layers higher in the pipeline).
_SKIP_CATEGORIES = {"cat_uncategorized", "cat_internal"}


@dataclass
class CategorySuggestion:
    category_id: str
    confidence: float



# THE MODEL IS UNPICKLED ONLY WHEN IT CARRIES THIS INSTALL'S SIGNATURE (#1770). `_fit_and_persist`
# writes an HMAC-SHA256 of the model's bytes beside it, under a key derived from SECRET_KEY for this
# purpose alone (`security.ml_model_signature_key`), and the loader reads the bytes, checks them
# against it, and unpickles those same bytes only when they match. A model without one (written
# before signatures existed) or under another key (a SECRET_KEY since rotated) is refused like a
# changed one, and the retrain gate counts it as no model, so the next sync or weekly run replaces
# it with a signed one.
def signature_file(model_path: Path) -> Path:
    """Where the model's signature lives: beside it, under its name plus ``.hmac``."""
    return model_path.with_name(model_path.name + ".hmac")


def _signature(blob: bytes) -> bytes:
    """The hex HMAC-SHA256 of ``blob`` under the model-signing key."""
    return hmac.new(ml_model_signature_key(), blob, hashlib.sha256).hexdigest().encode("ascii")


def _verified_model_bytes(model_path: Path) -> bytes | None:
    """The model file's bytes when the signature beside it matches them, else None."""
    try:
        blob = model_path.read_bytes()
        signature = signature_file(model_path).read_bytes()
    except OSError:
        return None
    return blob if hmac.compare_digest(signature.strip(), _signature(blob)) else None



class _ModelCache:
    def __init__(self) -> None:
        self._pipeline: object | None = None
        self._label_encoder: object | None = None
        self._loaded_at: float = 0.0
        self._feature_mode: str = "tabular_v2"
        self._last_stat_check: float = 0.0
        self._auto_threshold: float | None = None
        # The path and (model, signature) mtimes of the last file refused, so it is not read again
        # until one of them changes.
        self._refused: tuple[Path, float, float | None] | None = None

    def model_path(self) -> Path:
        settings = get_settings()
        db_path = Path(settings.DATABASE_URL.replace("sqlite+aiosqlite:///", ""))
        return beside_database(db_path, "categorization_model.pkl")

    def forget(self) -> None:
        """Drop the loaded model: a reset deleted the file, and the next suggestion must say nothing
        rather than answer from memory for the rest of the stat-throttle window."""
        self._pipeline = None
        self._label_encoder = None
        self._loaded_at = 0.0
        self._last_stat_check = 0.0
        self._auto_threshold = None
        self._refused = None

    def auto_threshold(self) -> float | None:
        """The confidence above which the loaded model may file without asking — calibrated at its
        retrain — or None for a model that was never calibrated (an older pickle), which then
        answers at the policy's threshold as before."""
        if not self._try_load():
            return None
        return self._auto_threshold

    # Throttle the per-call disk stat: the model only changes on retrain, so
    # re-checking mtime at most once every few seconds keeps retrains picked up
    # promptly without a stat() syscall on every suggest() call.
    _STAT_THROTTLE_S = 5.0

    def _try_load(self) -> bool:
        """Load model from disk if the file is newer than the in-memory version."""
        now = time.monotonic()
        if self._pipeline is not None and (now - self._last_stat_check) < self._STAT_THROTTLE_S:
            return True
        self._last_stat_check = now

        path = self.model_path()
        if not path.exists():
            return False
        mtime = path.stat().st_mtime
        if mtime <= self._loaded_at:
            return self._pipeline is not None
        try:
            signed_at: float | None = signature_file(path).stat().st_mtime
        except OSError:
            signed_at = None
        if self._refused == (path, mtime, signed_at):
            return False
        try:
            blob = _verified_model_bytes(path)
            if blob is None:
                return self._refuse(path, mtime, signed_at, "does not match its signature")
            data = pickle.loads(blob)  # noqa: S301 — unpickled only after its HMAC under this install's key matched
            self._pipeline = data["pipeline"]
            self._label_encoder = data["labels"]
            self._feature_mode = str(data.get("feature_mode", "legacy_text"))
            raw_threshold = data.get("auto_threshold")
            self._auto_threshold = float(raw_threshold) if raw_threshold is not None else None
            self._loaded_at = mtime
            logger.info("ML categorisation model loaded: %d classes", len(self._label_encoder))  # type: ignore[arg-type]
            return True
        except Exception as exc:  # noqa: BLE001 — a model that cannot load is refused, never a crash; _refuse logs it
            # The kind of error, not its text, which is the unpickler's and can hold anything.
            return self._refuse(path, mtime, signed_at, f"could not be loaded ({type(exc).__name__})")

    def _refuse(self, path: Path, mtime: float, signed_at: float | None, why: str) -> bool:
        """No model, one line that names the file and not its directory, and this file with this
        signature not read again in this process (#1770). A signed model that did not unpickle — a
        library upgrade can leave one — was read, checked and logged again at every call (#1780)."""
        self.forget()
        self._refused = (path, mtime, signed_at)
        logger.warning("ML categorisation model %s %s; not loaded.", path.name, why)
        return False

    def suggest(self, features: list[object] | tuple[object, ...] | str) -> list[CategorySuggestion]:
        if not self._try_load():
            return []
        if self._pipeline is None or self._label_encoder is None:
            return []

        import numpy as np  # here, not at the start: a start asks no model (#2291)

        feature_row = _normalize_feature_input(features)
        text_fallback = str(feature_row[0]).strip() if feature_row else ""
        if not text_fallback:
            return []

        try:
            try:
                proba = self._pipeline.predict_proba(
                    np.array([feature_row], dtype=object)
                )[0]
            except Exception:  # noqa: BLE001 — an older text-only pickle rejects the feature row; retried in its own shape, and a second failure reaches the outer handler, which logs it
                proba = self._pipeline.predict_proba([text_fallback])[0]

            return self._top(proba)
        except Exception as exc:
            logger.warning("ML model predict error: %s", exc)
            return []

    def suggest_many(self, rows: list[list[object]]) -> list[list[CategorySuggestion]]:
        """`suggest` for many feature rows with ONE `predict_proba` (#1533).

        Every step of the pipeline reads a row on its own — each vectorizer, the scaler, the
        encoders, the linear layer and its softmax — so each row gets the answer `suggest` gives
        it alone. A row with no text is not sent, as `suggest` sends none. A batch the model
        refuses is asked again row by row, so one row it cannot read never silences the others.
        """
        feature_rows = [_normalize_feature_input(row) for row in rows]
        answers: list[list[CategorySuggestion]] = [[] for _ in feature_rows]
        asked = [i for i, row in enumerate(feature_rows) if row and str(row[0]).strip()]
        if not asked or not self._try_load() or self._pipeline is None or self._label_encoder is None:
            return answers
        import numpy as np

        try:
            try:
                proba = self._pipeline.predict_proba(
                    np.array([feature_rows[i] for i in asked], dtype=object)
                )
            except Exception:  # noqa: BLE001 — as in `suggest`: an older text-only pickle rejects the feature rows and is asked in its own shape
                proba = self._pipeline.predict_proba([str(feature_rows[i][0]).strip() for i in asked])
            for k, i in enumerate(asked):
                answers[i] = self._top(proba[k])
        except Exception:  # noqa: BLE001 — a batch the model refuses is asked row by row, where `suggest` logs each row's own failure
            for i in asked:
                answers[i] = self.suggest(feature_rows[i])
        return answers

    def _top(self, proba: Any) -> list[CategorySuggestion]:
        """One row's TOP_N categories above 5 %, the internal ones left out."""
        top_indices = proba.argsort()[::-1][:TOP_N]
        results = []
        for idx in top_indices:
            cat_id = str(self._label_encoder[int(idx)])  # type: ignore[index]
            conf = float(proba[idx])
            if conf < 0.05:
                break
            if cat_id in _SKIP_CATEGORIES:
                continue
            results.append(CategorySuggestion(category_id=cat_id, confidence=conf))
        return results


_cache = _ModelCache()


def model_file() -> Path:
    """Where the trained model lives — beside the database."""
    return _cache.model_path()


def forget_model() -> None:
    """See `_ModelCache.forget`; the reset calls this after deleting the file."""
    _cache.forget()


def auto_threshold() -> float | None:
    """See `_ModelCache.auto_threshold`."""
    return _cache.auto_threshold()



import re as _re

# BEA/PIN terminal format: "BEA, Apple Pay | CCV*MERCHANT NAME,PAS301 | NR:..."
#                       or "BEA, Betaalpas | MERCHANT NAME,PAS301 | NR:..."
_BEA_MERCHANT_RE = _re.compile(
    # Non-backtracking: `[^|]*+` consumes to the first pipe deterministically (vs the ambiguous
    # `.*?\|`) and the surrounding whitespace is possessive (`\s*+`), so a crafted run of spaces
    # cannot cause polynomial backtracking (CodeQL py/polynomial-redos). Match is unchanged.
    r"^BEA[,\s][^|]*+\|\s*+(?:CCV\*)?([^,|]+?)(?:,PAS\d+)?\s*+\|",
    _re.IGNORECASE,
)


def extract_bea_merchant(name: str | None) -> str | None:
    """Extract the real store name from a BEA/PIN terminal description.

    "BEA, Apple Pay | CCV*MIJNHART HORECA EX,PAS301 | NR:..."
    → "MIJNHART HORECA EX"
    """
    if not name:
        return None
    m = _BEA_MERCHANT_RE.match(name.strip()[:_MAX_MATCH_LEN])
    if m:
        merchant = m.group(1).strip()
        if len(merchant) >= 3 and merchant.upper() not in {"BEA", "BETAALPAS", "APPLE PAY"}:
            return merchant
    return None


# Strip trailing store/terminal numbers, e.g. "ALBERT HEIJN 1234" → "ALBERT HEIJN"
# Possessive `\s++` removes the space-run backtracking (CodeQL py/polynomial-redos); the
# leading input cap below bounds the remaining unanchored-scan cost. Match is unchanged.
_TRAILING_DIGITS_RE = _re.compile(r"\s++\d{3,}$")
# Strip internal long numeric IDs (4+ digits) that look like terminal codes
_INTERNAL_ID_RE = _re.compile(r"\s++\d{4,}\b")

# Counterparty/merchant names are short; bank remittance text that reaches these extractors is
# attacker-influenceable (SEPA remittance / import), and the patterns above are super-linear on
# pathological input (runs of spaces). Bound the text every regex sees so a crafted value cannot
# cause catastrophic backtracking (CodeQL py/polynomial-redos). Real names are far shorter.
_MAX_MATCH_LEN = 256


def _normalize_counterparty(name: str) -> str:
    """Remove store/terminal numbers from a counterparty name.

    "ALBERT HEIJN 1234" → "ALBERT HEIJN"
    "SHELL 9876" → "SHELL"
    "GOOGLE *YOUTUBE 12345" → "GOOGLE *YOUTUBE"
    """
    name = _TRAILING_DIGITS_RE.sub("", name.strip()[:_MAX_MATCH_LEN])
    name = _INTERNAL_ID_RE.sub("", name)
    return name.strip()


def _extract_bank_code(iban: str | None) -> str:
    """Extract the bank code from an IBAN (position 4-8, without spaces).

    "NL98INGB0123456789" → "INGB"
    "NL44RABO0123456789" → "RABO"
    Returns empty string when IBAN is absent or too short.
    """
    if not iban:
        return ""
    normalized = iban.replace(" ", "").upper()
    if len(normalized) >= 8:
        return normalized[4:8]
    return ""


def _featurize(counterparty_name: str | None, description: str | None) -> str:
    """Combine counterparty + description into a single feature string.

    A payment channel's name is not a feature (R6, 22 September 2026): for a Tikkie, a Mollie
    collection or a PayPal payment the text is the party the description names, or the
    description alone when it names none — never the rail, which is the same on every such row
    and would teach the model that "Tikkie" means whatever most Tikkies were.
    """
    from app.services.merchant_lookup import channel_party, is_payment_channel

    parts = []
    if is_payment_channel(counterparty_name):
        counterparty_name = channel_party(counterparty_name, description)
    # For BEA/PIN transactions: use the extracted store name as the primary feature
    merchant = extract_bea_merchant(counterparty_name)
    effective_name = merchant if merchant else counterparty_name
    if effective_name:
        # Deduplicate store/terminal numbers for better generalisation
        normalized = _normalize_counterparty(effective_name)
        # Give the counterparty double weight by including it twice
        parts.append(normalized.lower())
        parts.append(normalized.lower())
    if description:
        parts.append(description.lower().strip())
    return " ".join(parts)


def _coerce_amount(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _coerce_booking_date(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return None


def _build_feature_row(
    *,
    counterparty_name: str | None,
    description: str | None,
    amount: float | None,
    booking_date: date | datetime | None,
    counterparty_iban: str | None = None,
) -> list[object]:
    text = _featurize(counterparty_name, description)
    amount_value = _coerce_amount(amount)
    amount_abs = abs(amount_value)
    amount_sign = 1.0 if amount_value > 0 else -1.0 if amount_value < 0 else 0.0

    booking = _coerce_booking_date(booking_date)
    day_of_month = float(booking.day) if booking else 1.0
    day_of_week = int(booking.weekday()) if booking else 0

    bank_code = _extract_bank_code(counterparty_iban)

    # Feature schema: [text, amount_abs, amount_sign, day_of_month, day_of_week, bank_code]
    return [text, amount_abs, amount_sign, day_of_month, day_of_week, bank_code]


def _normalize_feature_input(
    features: list[object] | tuple[object, ...] | str,
) -> list[object]:
    if isinstance(features, str):
        # Compatibility path for existing unit tests and older call sites.
        return [features, 0.0, 0.0, 1.0, 0, ""]
    row = list(features)
    # Pad to 6 elements if an older 5-element row is passed (backwards compat).
    if len(row) == 5:  # noqa: PLR2004
        row.append("")
    return row



def suggest_from_text(
    counterparty_name: str | None,
    description: str | None,
    *,
    amount: float | None = None,
    booking_date: date | datetime | None = None,
    counterparty_iban: str | None = None,
) -> list[CategorySuggestion]:
    """
    Returns ML suggestions for the given counterparty + description.
    Returns an empty list if no model is available.
    """
    feature_row = _build_feature_row(
        counterparty_name=counterparty_name,
        description=description,
        amount=amount,
        booking_date=booking_date,
        counterparty_iban=counterparty_iban,
    )
    if not str(feature_row[0]).strip():
        return []
    return _cache.suggest(feature_row)


def suggest_many_from_text(
    rows: list[tuple[str | None, str | None, float | None, date | datetime | None, str | None]],
) -> list[list[CategorySuggestion]]:
    """`suggest_from_text` for many rows with one `predict_proba` for all of them (#1533). A row is
    ``(counterparty_name, description, amount, booking_date, counterparty_iban)``, and each gets
    the answer `suggest_from_text` gives it alone."""
    return _cache.suggest_many(
        [
            _build_feature_row(
                counterparty_name=name,
                description=description,
                amount=amount,
                booking_date=booking_date,
                counterparty_iban=iban,
            )
            for name, description, amount, booking_date, iban in rows
        ]
    )


def _fit_and_persist(
    pipeline: Any,
    X: Any,
    y: Any,
    labels: list[Any],
    model_path: Path,
    auto_threshold: float = NEVER_AUTO,
) -> None:
    """Train and write the model atomically. SYNCHRONOUS AND SESSIONLESS by contract.

    Runs in a worker thread (`asyncio.to_thread`), so it must not touch the AsyncSession or any
    ORM instance loaded from it — everything it needs is already materialized in `X`, `y` and
    `labels`. Keep it that way: an async session used off the loop is undefined behaviour, and
    `test_retrain_off_the_event_loop` fails if a session parameter is ever added.
    """
    pipeline.fit(X, y)
    model_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = model_path.with_suffix(".tmp")
    signature = signature_file(model_path)
    signature_tmp = signature.with_name(signature.name + ".tmp")
    try:
        with open(tmp, "wb") as f:
            pickle.dump(
                {
                    "pipeline": pipeline,
                    "labels": labels,
                    "trained_at": now_utc().isoformat(),  # naive UTC, the stamp convention (#1799)
                    "feature_mode": "tabular_v3",
                    "auto_threshold": float(auto_threshold),
                    "feature_schema": [
                        "text",
                        "amount_abs",
                        "amount_sign",
                        "day_of_month",
                        "day_of_week",
                        "bank_code",
                    ],
                },
                f,
            )
        # The signature is in place before the model it signs, so a load between the two replaces
        # sees the old model beside the new signature and refuses it until the model arrives.
        signature_tmp.write_bytes(_signature(tmp.read_bytes()))
        os.replace(signature_tmp, signature)
        os.replace(tmp, model_path)
    except BaseException:
        # A dump cut off halfway (a full disk) must not leave part of a model trained on the
        # reader's own corrections beside the database, where nothing reads it (#1555).
        tmp.unlink(missing_ok=True)
        signature_tmp.unlink(missing_ok=True)
        raise


# Only retrain when at least this many feedback rows arrived since the model was written: a
# fit over the whole table costs a minute and a half on 20,000 rows, and a sync that merely
# categorised new rows has taught the model nothing (#1188).
RETRAIN_MIN_NEW_FEEDBACK = 20

# ONLY WHAT THE READER FILED BY HAND. `is_manual_override` is the one column that says a person
# chose this category; a row the dictionary, a rule or this model filed is not a label. The rows
# `_retrain` reads, and the rows the gate in `retrain_if_new_feedback` counts (#1780).
_TRAINING_ROWS = (
    Transaction.is_manual_override.is_(True),
    Transaction.category_id.is_not(None),
    Transaction.category_id.notin_(list(_SKIP_CATEGORIES)),
    Transaction.duplicate_of_id.is_(None),
    # Not a row filed with "don't remember" (#1354): the owner's decision of 24 September
    # 2026 holds for the model as for the memory, because the reader said it is no lesson.
    Transaction.memory_declined.is_(False),
)


async def retrain_if_new_feedback(
    session: AsyncSession,
    *,
    min_new_feedback: int = RETRAIN_MIN_NEW_FEEDBACK,
) -> int:
    """Retrain when enough rows the training reads got feedback since the model file was written.

    The model file's mtime stands for the last retrain; the count is of the rows filed by hand
    (`_TRAINING_ROWS`) with a `CategorizationFeedback` row created after it (all of them when
    there is no model yet, or when the loader refuses the one there, #1770). Below the threshold
    this is a no-op that says so. Shared by the weekly job and the sync's post-phase, so both
    answer the question the `ML_AUTO_RETRAIN` setting asks — "new manually categorised
    transactions" — rather than "did the uncategorised count drop", which every new row makes
    true (#1188).

    THE GATE COUNTS WHAT THE TRAINING READS (#1780). It counted feedback rows: a row corrected
    twice counted twice, and a row no longer filed by hand counted at all, so 20 of them beside
    fewer than `MIN_TRAINING_SAMPLES` rows to learn from opened it at every sync — for a fit that
    trained nothing and was still written down as a run. Each row counted now is one the fit
    reads, so the default threshold opens only on a set it can train.

    Returns the number of training samples, or 0 when nothing was trained.
    """
    from sqlalchemy import func

    from app.models.categorization_governance import CategorizationFeedback

    model_path = _cache.model_path()
    cutoff: datetime | None = None
    if _cache._try_load():
        cutoff = datetime.fromtimestamp(model_path.stat().st_mtime, tz=UTC).replace(tzinfo=None)

    q = (
        select(func.count(func.distinct(CategorizationFeedback.transaction_id)))
        .join(Transaction, Transaction.id == CategorizationFeedback.transaction_id)
        .where(*_TRAINING_ROWS)
    )
    if cutoff is not None:
        q = q.where(CategorizationFeedback.created_at >= cutoff)
    new_count: int = (await session.execute(q)).scalar_one()
    if new_count < min_new_feedback:
        logger.info(
            "Skipping ML retrain — only %d hand-filed rows with new feedback (threshold: %d).",
            new_count,
            min_new_feedback,
        )
        return 0

    trained = await retrain_model(session)
    if trained:
        logger.info(
            "ML retrain complete — %d training samples, triggered by %d hand-filed rows with new feedback.",
            trained,
            new_count,
        )
    return trained


# HOW MANY RETRAINS RUN NOW (#1454) — the account menu's activity row says *Retraining* while one
# does. A retrain is one opaque call with no counter, and nothing outside it could tell that it
# was going; the weekly job, a sync's post-phase, a bulk assign's debounced retrain and the re-sort
# all reach it through the function below. A count and not a flag: two of those can overlap, and
# the first to finish must not say the other has.
_retrains_running = 0


def retrain_running() -> bool:
    """Whether a retrain is running in this process now — read by `GET /activity/recent`."""
    return _retrains_running > 0


async def retrain_model(session: AsyncSession) -> int:
    """
    Retrain on the reader's own choices — the rows filed by hand — and on nothing else.

    THE READER'S CHOICE IS THE ONLY TRAINING DATA. Trained on every categorised row, the model
    learns mostly from the dictionary and from its own earlier verdicts, and files new
    counterparties with confidence that it gets wrong; trained on corrections alone it files fewer
    of them and is right far more often.

    Every run is written down as a `ModelTrainingRun` — sample count, outcome, when — whichever
    door started it, and the row is committed here so a caller that never commits (a debounced
    retrain after a bulk assign) still leaves the record. Stores the model beside the database
    when at least MIN_TRAINING_SAMPLES corrections exist; too few is a finished run that trained
    nothing, not a failure.

    Returns:
        Number of training samples used, or 0 when there is too little data.
    """
    from app.core.redaction import redact_sensitive_text
    from app.core.timezone import now_utc
    from app.models.categorization_governance import ModelTrainingRun

    run = ModelTrainingRun(
        id=f"mlrun_{now_utc().strftime('%Y%m%d%H%M%S%f')}",
        model_name="categorization_tfidf_lr",
        model_version=f"v{now_utc().strftime('%Y%m%d%H%M%S')}",
        dataset_size=0,
        metrics_json={},
        status="running",
    )
    global _retrains_running
    session.add(run)
    _retrains_running += 1
    try:
        trained = await _retrain(session)
    except Exception as exc:
        run.status = "failed"
        run.finished_at = now_utc()
        run.metrics_json = {"error": redact_sensitive_text(str(exc), max_length=200)}
        await session.commit()
        raise
    finally:
        _retrains_running -= 1
    run.dataset_size = int(trained)
    run.status = "completed"
    run.finished_at = now_utc()
    run.metrics_json = {
        "training_samples": int(trained),
        "model_updated": bool(trained),
        "auto_threshold": _last_auto_threshold if trained else None,
    }
    await session.commit()
    if trained:
        # the shipped places model's own threshold moves with the ledger too (R9): the dictionary
        # rows it is measured on grow with every sync, so it is re-read after every retrain
        from app.services import places_model

        try:
            await places_model.calibrate(session, force=True)
        except Exception:  # noqa: BLE001 — a calibration that fails leaves the previous threshold standing
            logger.warning("Places model calibration after the retrain failed.", exc_info=True)
    return trained


# The threshold the most recent `_retrain` calibrated, for the run record; NEVER_AUTO until then.
_last_auto_threshold: float = NEVER_AUTO


def _build_pipeline() -> Any:
    """The model: word + character TF-IDF over the text, the scaled amount features, one-hot day
    of week and bank code, a balanced logistic regression on top. One definition, used by the
    retrain, by the calibration folds and by the gate (scripts/measure_categorisation.py), so
    what is measured is what ships."""
    from sklearn.compose import ColumnTransformer
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import OneHotEncoder, StandardScaler

    preprocessor = ColumnTransformer(
        transformers=[
            (
                "text_word",
                TfidfVectorizer(
                    analyzer="word",
                    ngram_range=(1, 3),
                    min_df=1,
                    max_features=30_000,
                    sublinear_tf=True,
                ),
                0,
            ),
            (
                "text_char",
                TfidfVectorizer(
                    analyzer="char_wb",
                    ngram_range=(3, 5),
                    min_df=2,
                    max_features=15_000,
                    sublinear_tf=True,
                ),
                0,
            ),
            (
                "numeric",
                Pipeline(
                    steps=[
                        ("scaler", StandardScaler()),
                    ]
                ),
                [1, 2, 3],
            ),
            (
                "day_of_week",
                OneHotEncoder(handle_unknown="ignore"),
                [4],
            ),
            (
                "bank_code",
                OneHotEncoder(handle_unknown="ignore"),
                [5],
            ),
        ],
        remainder="drop",
    )
    return Pipeline(
        [
            ("features", preprocessor),
            (
                "clf",
                LogisticRegression(
                    max_iter=1000,
                    C=3.0,
                    solver="lbfgs",
                    class_weight="balanced",
                ),
            ),
        ]
    )


def _fold_of(group: str, folds: int) -> int:
    import hashlib

    # sha256 for a bucket: the input is a counterparty name, and a weak digest over one is a
    # finding whatever it is used for. Which fold a group lands in has no meaning beyond "the same
    # every run", and every other hash in this tree is sha256 too.
    return int(hashlib.sha256(group.encode()).hexdigest(), 16) % folds


def calibrate_auto_threshold(
    X: Any,
    y: Any,
    groups: list[str],
    *,
    folds: int = CALIBRATION_FOLDS,
    precision_floor: float = AUTO_PRECISION_FLOOR,
    min_above: int = CALIBRATION_MIN_ABOVE,
) -> float:
    """The lowest confidence above which the model, measured cold on its own training rows, was
    right ``precision_floor`` of the time over at least ``min_above`` predictions; NEVER_AUTO when
    no confidence qualifies. SYNCHRONOUS AND SESSIONLESS, like `_fit_and_persist`: it runs in a
    worker thread.

    Cold means group folds on the counterparty: the rows of one counterparty are all held out
    together, because a counterparty the reader corrected is answered by the memory before the
    model is ever asked — what the model contributes is the counterparty it has not seen. Fewer
    than two classes in a fold's training half, or a fold with nothing to test, is skipped.
    """
    import numpy as np

    y_arr = np.asarray(y)
    bucket = np.array([_fold_of(g, folds) for g in groups])
    scored: list[tuple[float, bool]] = []
    for f in range(folds):
        test = bucket == f
        train = ~test
        if not test.any() or len(set(y_arr[train].tolist())) < 2:
            continue
        pipeline = _build_pipeline()
        pipeline.fit(X[train], y_arr[train])
        proba = pipeline.predict_proba(X[test])
        top = proba.argmax(axis=1)
        predicted = pipeline.classes_[top]
        scored.extend(zip(proba.max(axis=1).tolist(), (predicted == y_arr[test]).tolist(), strict=True))
    if len(scored) < min_above:
        return NEVER_AUTO
    scored.sort(key=lambda s: -s[0])
    # Walk down from the most confident prediction; the threshold is the confidence of the LAST
    # prediction at which everything above it is still precise enough and numerous enough.
    correct = 0
    best = NEVER_AUTO
    for i, (confidence, ok) in enumerate(scored, 1):
        correct += int(ok)
        if i >= min_above and correct / i >= precision_floor:
            best = confidence
    return best


async def _retrain(session: AsyncSession) -> int:
    """The training itself; `retrain_model` wraps it in the run record."""
    global _last_auto_threshold

    def load_sklearn() -> None:
        for module in ("sklearn.preprocessing", "sklearn.compose", "sklearn.feature_extraction.text",
                       "sklearn.linear_model", "sklearn.pipeline"):
            __import__(module)

    try:
        # In a worker thread, as the fit (#420): the first import in a process loads scikit-learn
        # and SciPy, seconds on a cold runner, and on the event loop no request moved (#2138).
        await asyncio.to_thread(load_sklearn)
        from sklearn.preprocessing import LabelEncoder
    except ImportError:
        logger.error("scikit-learn not installed; ML layer disabled.")
        return 0
    import numpy as np

    # ONLY WHAT THE READER FILED BY HAND: `_TRAINING_ROWS`.
    result = await session.execute(
        select(
            Transaction.counterparty_name,
            Transaction.description,
            Transaction.amount,
            Transaction.booking_date,
            Transaction.category_id,
            Transaction.counterparty_iban,
        ).where(*_TRAINING_ROWS)
    )
    rows = result.all()

    if len(rows) < MIN_TRAINING_SAMPLES:
        logger.info(
            "Too little training data for ML model (%d < %d).",
            len(rows),
            MIN_TRAINING_SAMPLES,
        )
        return 0

    # ONE CATEGORY IS NOTHING TO TELL APART: the logistic regression refuses a fit of one class,
    # and raised from here it would stop the whole re-sort before the transfers and the categories.
    # Like too few rows, a run that trains nothing.
    if len({str(getattr(r, "category_id", "")) for r in rows}) < 2:
        logger.info("Too little training data for ML model (%d rows, one category).", len(rows))
        return 0

    X = np.array(
        [
            _build_feature_row(
                counterparty_name=getattr(r, "counterparty_name", None),
                description=getattr(r, "description", None),
                amount=_coerce_amount(getattr(r, "amount", 0.0)),
                booking_date=_coerce_booking_date(getattr(r, "booking_date", None)),
                counterparty_iban=getattr(r, "counterparty_iban", None),
            )
            for r in rows
        ],
        dtype=object,
    )
    y_raw = [str(getattr(r, "category_id", "")) for r in rows]

    le = LabelEncoder()
    y = le.fit_transform(y_raw)

    # The calibration groups: the counterparty, keyed the way the memory keys it.
    from app.services.category_memory import derive_keys

    groups: list[str] = []
    for r in rows:
        keys = derive_keys(getattr(r, "counterparty_iban", None), getattr(r, "counterparty_name", None),
                           getattr(r, "description", None))
        names = [v for k, v in keys if k == "name"]
        groups.append(names[0] if names else (keys[0][1] if keys else f"row:{len(groups)}"))

    pipeline = _build_pipeline()
    # OFF THE EVENT LOOP (#420): `pipeline.fit` is pure CPU, growing with the transaction count,
    # and on the loop it froze every other request for the whole training. The fit and the two
    # file operations move as ONE unit, or a second `retrain_model` would race this one for the
    # temp path; the body touches no session and no ORM instance (pinned by a test). The
    # calibration folds run in the same thread pool first, for the same reason.
    model_path = _cache.model_path()
    threshold = await asyncio.to_thread(calibrate_auto_threshold, X, y, groups)
    _last_auto_threshold = float(threshold)
    await asyncio.to_thread(_fit_and_persist, pipeline, X, y, list(le.classes_), model_path, threshold)

    # Invalidate cache so the new version is picked up
    _cache._loaded_at = 0.0

    logger.info(
        "ML categorisation model trained: %d samples, %d classes, files without asking above %s → %s",
        len(X),
        len(le.classes_),
        "never" if threshold >= NEVER_AUTO else f"{threshold:.2f}",
        model_path,
    )
    return len(X)
