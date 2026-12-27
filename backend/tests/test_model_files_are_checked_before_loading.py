"""#1770: a model file is unpickled only after it has been checked.

The reader's model (`categorization_ml`) is read only when the HMAC written beside it, under a key
derived from SECRET_KEY, matches its bytes. The places model (`places_model`) is read only when its
SHA-256 is the one the code names. A file that does not match is refused: no model, one warning
that names the file and nothing else, nothing unpickled, no exception.

Each "one byte changed" below changes a byte inside a string value, so the file still unpickles and
a refusal here is the check's and not the unpickler's.
"""
from __future__ import annotations

import hashlib
import logging
import os
import pickle
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch

import numpy as np
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.account import Account
from app.models.categorization_governance import CategorizationFeedback
from app.models.transaction import Transaction
from app.services import categorization_ml, places_model
from app.services.categorization_ml import (
    _build_feature_row,
    _build_pipeline,
    _fit_and_persist,
    _ModelCache,
)
from tests.test_places_model import _tiny_model

OWN = {"cat_dining": "Florquist", "cat_transport": "Brandelmoor"}


def _one_byte_changed(path: Path, marker: bytes) -> None:
    """Change the last byte of ``marker`` in the file, which must hold it exactly once."""
    blob = path.read_bytes()
    assert blob.count(marker) == 1, marker
    at = blob.index(marker) + len(marker) - 1
    path.write_bytes(blob[:at] + bytes([blob[at] ^ 0x01]) + blob[at + 1 :])


def _count_unpickling(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    calls: list[str] = []
    real_load, real_loads = pickle.load, pickle.loads

    def load(*args: Any, **kwargs: Any) -> Any:
        calls.append("load")
        return real_load(*args, **kwargs)

    def loads(*args: Any, **kwargs: Any) -> Any:
        calls.append("loads")
        return real_loads(*args, **kwargs)

    monkeypatch.setattr(pickle, "load", load)
    monkeypatch.setattr(pickle, "loads", loads)
    return calls


def _warnings(caplog: pytest.LogCaptureFixture, logger: str) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.name == logger and r.levelno >= logging.WARNING]


# ── the reader's model ────────────────────────────────────────────────────────────────────────────


def _row() -> list[object]:
    return _build_feature_row(
        counterparty_name="Florquist", description="ref 01", amount=-11.0,
        booking_date=date(2026, 5, 2), counterparty_iban=None,
    )


@pytest.fixture
def own_model(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[_ModelCache, Path]:
    """The reader's model as a retrain writes it, and a cache of its own that reads it."""
    labels = sorted(OWN)
    rows: list[list[object]] = []
    classes: list[int] = []
    for index, category in enumerate(labels):
        for i in range(20):
            rows.append(
                _build_feature_row(
                    counterparty_name=OWN[category], description=f"ref {i:02d}", amount=-10.0 - i % 5,
                    booking_date=date(2026, 5, 1 + i % 28), counterparty_iban=None,
                )
            )
            classes.append(index)
    path = tmp_path / "categorization_model.pkl"
    _fit_and_persist(_build_pipeline(), np.array(rows, dtype=object), np.array(classes), labels, path)
    cache = _ModelCache()
    monkeypatch.setattr(cache, "model_path", lambda: path)
    return cache, path


def test_the_model_a_retrain_writes_loads(own_model: tuple[_ModelCache, Path]) -> None:
    cache, path = own_model

    assert categorization_ml.signature_file(path).is_file(), "no signature was written beside the model"
    assert cache._try_load() is True
    assert cache.suggest(_row())[0].category_id == "cat_dining"


def test_a_model_with_one_byte_changed_is_refused(
    own_model: tuple[_ModelCache, Path], monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    cache, path = own_model
    _one_byte_changed(path, b"tabular_v3")
    unpickled = _count_unpickling(monkeypatch)

    with caplog.at_level(logging.WARNING, logger=categorization_ml.logger.name):
        assert cache._try_load() is False
        assert cache.suggest(_row()) == []
        assert cache.auto_threshold() is None

    assert unpickled == [], "a file that did not verify was unpickled"
    assert cache._pipeline is None
    warnings = _warnings(caplog, categorization_ml.logger.name)
    assert len(warnings) == 1, warnings
    assert "categorization_model.pkl" in warnings[0]
    assert str(path.parent) not in warnings[0]
    assert get_settings().SECRET_KEY not in warnings[0]


def test_a_signature_under_another_secret_key_is_refused(
    own_model: tuple[_ModelCache, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    cache, _path = own_model
    monkeypatch.setattr(get_settings(), "SECRET_KEY", "k" * 48)  # another key, of low entropy

    assert cache._try_load() is False


def test_a_signed_model_that_cannot_be_unpickled_is_read_and_said_once(
    own_model: tuple[_ModelCache, Path], monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """#1780: a model with this install's signature that does not unpickle — it names a module the
    code no longer has, as a library upgrade can leave one — is read and said once, not read,
    checked and logged again at every call. The line names the file and not its directory."""
    cache, path = own_model
    blob = b"cmodule_gone_after_an_upgrade\nPipeline\n."
    path.write_bytes(blob)
    categorization_ml.signature_file(path).write_bytes(categorization_ml._signature(blob))
    reads = _reads_of(path, monkeypatch)

    with caplog.at_level(logging.WARNING, logger=categorization_ml.logger.name):
        for _ in range(3):
            assert cache._try_load() is False

    assert len(reads) == 1, "the model that could not be unpickled was read again"
    warnings = _warnings(caplog, categorization_ml.logger.name)
    assert len(warnings) == 1, warnings
    assert "categorization_model.pkl" in warnings[0]
    assert str(path.parent) not in warnings[0]


@pytest.mark.asyncio
async def test_a_model_without_a_signature_is_refused_and_retrained(
    own_model: tuple[_ModelCache, Path], db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A model written before signatures existed has none. It is not loaded, and the retrain gate
    counts it as no model at all, so the next sync or weekly run trains one that is signed."""
    cache, path = own_model
    signed = categorization_ml.signature_file(path).read_bytes()
    categorization_ml.signature_file(path).unlink()
    assert cache._try_load() is False

    # One correction, older than the model file: with a model that verifies, it is not new.
    written = datetime.fromtimestamp(path.stat().st_mtime, tz=UTC).replace(tzinfo=None)
    db_session.add(Account(id="acc_sig", iban="NL00SIG0000000001", name="Signed", balance=0.0,
                           currency="EUR", is_active=True, is_manual=True))
    db_session.add(Transaction(id="t_sig", account_id="acc_sig", booking_date=date(2026, 5, 2),
                               value_date=date(2026, 5, 2), amount=-11.0, currency="EUR",
                               counterparty_name="Florquist", category_id="cat_groceries",
                               is_manual_override=True))  # filed by hand, as the correction does (#1780)
    await db_session.flush()
    db_session.add(CategorizationFeedback(id="fb_sig", transaction_id="t_sig", previous_category_id=None,
                                          corrected_category_id="cat_groceries", feedback_source="user_override",
                                          created_at=written - timedelta(days=1)))
    await db_session.commit()

    monkeypatch.setattr(categorization_ml._cache, "model_path", lambda: path)
    categorization_ml.forget_model()
    retrain = AsyncMock(return_value=40)
    try:
        with patch("app.services.categorization_ml.retrain_model", retrain):
            assert await categorization_ml.retrain_if_new_feedback(db_session, min_new_feedback=1) == 40

            categorization_ml.signature_file(path).write_bytes(signed)
            categorization_ml.forget_model()
            assert await categorization_ml.retrain_if_new_feedback(db_session, min_new_feedback=1) == 0
        assert retrain.await_count == 1, "a model that verifies still gates on the feedback since it"
    finally:
        categorization_ml.forget_model()


# ── the shipped places model ──────────────────────────────────────────────────────────────────────


@pytest.fixture
def places_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    path = tmp_path / "places_model.pkl"
    _tiny_model(path)
    monkeypatch.setattr(places_model, "MODEL_PATH", path)
    monkeypatch.setattr(places_model._model, "_load", lambda p=path: places_model._PlacesModel._load(places_model._model, p))
    monkeypatch.setattr(places_model, "MODEL_SHA256", hashlib.sha256(path.read_bytes()).hexdigest())
    places_model.forget()
    yield path
    places_model.forget()


def test_the_places_model_named_by_its_digest_loads(places_file: Path) -> None:
    hit = places_model.suggest("Bakkerij Zonneschijn", None)

    assert hit is not None and hit.category_id == "cat_groceries"


def test_a_places_model_with_one_byte_changed_is_refused(
    places_file: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _one_byte_changed(places_file, b"\x8c\x04test")
    unpickled = _count_unpickling(monkeypatch)

    with caplog.at_level(logging.WARNING, logger=places_model.logger.name):
        assert places_model.suggest("Bakkerij Zonneschijn", None) is None
        assert places_model.suggest_many([("Kapsalon Knip", None)]) == [None]

    assert unpickled == [], "a file that did not verify was unpickled"
    assert places_model._model._clf is None
    warnings = _warnings(caplog, places_model.logger.name)
    assert len(warnings) == 1, warnings
    assert "places_model.pkl" in warnings[0]
    assert str(places_file.parent) not in warnings[0]


def _reads_of(path: Path, monkeypatch: pytest.MonkeyPatch, error: OSError | None = None) -> list[Path]:
    """Count the reads of ``path``, each one refused with ``error`` when one is given."""
    reads: list[Path] = []
    real = Path.read_bytes

    def read_bytes(self: Path) -> bytes:
        if self == path:
            reads.append(self)
            if error is not None:
                raise error
        return real(self)

    monkeypatch.setattr(Path, "read_bytes", read_bytes)
    return reads


def test_a_refused_places_model_is_read_and_said_once(
    places_file: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """#1780: a file the loader refuses is read once and said once, not 13 MB and one line for every
    row that asks. Refused here for another normaliser, so the digest matches and the refusal comes
    after the read. A new file, under a new mtime, is read afresh."""
    data = pickle.loads(places_file.read_bytes())  # noqa: S301 — a file this test wrote
    data["normaliser_version"] = places_model.NORMALISER_VERSION + 1
    places_file.write_bytes(pickle.dumps(data))
    monkeypatch.setattr(places_model, "MODEL_SHA256", hashlib.sha256(places_file.read_bytes()).hexdigest())
    reads = _reads_of(places_file, monkeypatch)

    with caplog.at_level(logging.WARNING, logger=places_model.logger.name):
        for _ in range(3):
            assert places_model.suggest("Bakkerij Zonneschijn", None) is None

    assert len(reads) == 1, "the refused file was read again"
    assert len(_warnings(caplog, places_model.logger.name)) == 1

    _tiny_model(places_file)
    later = places_file.stat().st_mtime_ns + 1_000_000_000
    os.utime(places_file, ns=(later, later))
    monkeypatch.setattr(places_model, "MODEL_SHA256", hashlib.sha256(places_file.read_bytes()).hexdigest())

    hit = places_model.suggest("Bakkerij Zonneschijn", None)
    assert hit is not None and hit.category_id == "cat_groceries", "the new file was never read"


def test_a_places_model_that_cannot_be_read_is_said_once_and_without_its_path(
    places_file: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """#1780: the text of an OSError names the file by its full path, so the line says the kind of
    error and the file's name alone."""
    reads = _reads_of(places_file, monkeypatch, PermissionError(13, "Permission denied", str(places_file)))

    with caplog.at_level(logging.WARNING, logger=places_model.logger.name):
        assert places_model.suggest("Bakkerij Zonneschijn", None) is None
        assert places_model.suggest("Kapsalon Knip", None) is None

    assert len(reads) == 1, "the file that could not be read was tried again"
    warnings = _warnings(caplog, places_model.logger.name)
    assert len(warnings) == 1, warnings
    assert "places_model.pkl" in warnings[0]
    assert str(places_file.parent) not in warnings[0]


def test_no_places_model_loads_while_the_code_names_no_digest(
    places_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(places_model, "MODEL_SHA256", None)

    assert places_model.suggest("Bakkerij Zonneschijn", None) is None
