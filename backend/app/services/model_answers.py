"""The external model's answers, one per counterparty, kept beside the database.

The reader opts in (``CATEGORY_PROPOSALS_ENABLED``, off by default); a nightly job asks the model
about each counterparty once (`model_proposals.py`) and writes the answers here. Two readers use
them: the engine, whose automatic filing a CERTAIN answer can veto (`automatic_filing.py`), and the
question screen, where a certain answer is the first proposal.

A FILE AND NOT A TABLE, deliberately, like ``places_model.state.json``: this is a cache of an
outside service's answers, re-derivable by asking again, and nothing of the reader's own work lives
in it. What IS the reader's — an answer to a question, "I don't know" — goes to the database.

One answer is ``{"category_id", "certainty" ("certain" | "likely" | "doubt"), "alternatives"
[category ids], "reason", "asked_at", "prompt_version", "model"}``, keyed by the question key of
``category_memory.question_key``.

Beside the answers, ``failure``: why the last run failed, as one of `FAILURES` and never the error's
text, kept until a proposal succeeds (#1383, her answer B5 of 24 September 2026).
"""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any, Final

logger = logging.getLogger(__name__)

_FILE = "model_proposals.json"
_cache: tuple[float, dict[str, dict[str, Any]]] | None = None
# The reasons a run can fail with, as the settings page names them: the key was refused, the service
# could not be reached, its credit has run out (only when the service says so), or the model gave
# no usable answer. And one that is no run's: this file is there and cannot be read (#1581).
FAILURES: Final = frozenset(
    {"key_refused", "unreachable", "credit_exhausted", "no_answer", "unreadable"}
)


def cache_path() -> Path:
    """Beside the database when it is a file (`config.beside_database`), else in the data directory."""
    from app.core.config import beside_database, data_dir, get_settings

    url = get_settings().DATABASE_URL
    if "sqlite" in url and ":memory:" not in url:
        db = Path(url.split("///", 1)[-1].split("?", 1)[0])
        if db.parent.is_dir():
            return beside_database(db, _FILE)
    return data_dir() / _FILE


def load_answers() -> dict[str, dict[str, Any]]:
    """Every stored answer, keyed by question key; empty when there are none. Re-read only when the
    file changed, so the engine can ask on every batch without paying for it."""
    global _cache
    path = cache_path()
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return {}
    if _cache is not None and _cache[0] == mtime:
        return _cache[1]
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        logger.warning("model answers unreadable, ignored: %s", type(exc).__name__)
        return {}
    answers = data.get("answers") if isinstance(data, dict) else None
    result = answers if isinstance(answers, dict) else {}
    _cache = (mtime, result)
    return result


def load_failure() -> str | None:
    """Why the last run failed, as a reason code; None when it did not fail or never ran.

    A FILE THAT IS THERE AND CANNOT BE READ IS A REASON OF ITS OWN, ``unreadable`` (#1581): not
    JSON, or JSON without its answers. `load_answers` keeps none of them, so nothing is vetoed,
    and None would show the switch and the external services catalogue as working.
    """
    try:
        data = json.loads(cache_path().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return "unreadable"
    if not isinstance(data, dict) or not isinstance(data.get("answers"), dict):
        return "unreadable"
    failure = data.get("failure")
    # Only a code this build knows: the preview's response model would refuse any other.
    return failure if isinstance(failure, str) and failure in FAILURES else None


def save_answers(answers: dict[str, dict[str, Any]], failure: str | None = None) -> None:
    """Write all answers at once, atomically: a reader never sees half a file. The last run's
    failure goes with them, so every write says it anew — None when the run has not failed."""
    global _cache
    path = cache_path()
    tmp = path.with_suffix(".json.tmp")
    body: dict[str, Any] = {"answers": answers}
    if failure:
        body["failure"] = failure
    tmp.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)
    _cache = None


def forget_category(category_id: str) -> None:
    """Take a hard-deleted category's id out of the answers (#1587).

    An answer that named it takes the shape a run gives an id the category list does not have (no
    category, "doubt"): it stops vetoing the engine's filing, and the counterparty is not asked
    again. The id leaves every list of alternatives. Written only when something changed, with the
    last run's failure kept beside the answers.
    """
    changed = False
    kept: dict[str, dict[str, Any]] = {}
    for key, answer in load_answers().items():
        alternatives = answer.get("alternatives") or []
        if answer.get("category_id") != category_id and category_id not in alternatives:
            kept[key] = answer
            continue
        released = {**answer, "alternatives": [a for a in alternatives if a != category_id]}
        if answer.get("category_id") == category_id:
            released.update(category_id=None, certainty="doubt")
        kept[key] = released
        changed = True
    if not changed:
        return
    try:
        save_answers(kept, load_failure())
    except OSError as exc:
        # The delete stands; only the file could not be rewritten.
        logger.warning("model answers not rewritten after a category delete: %s", type(exc).__name__)


def answers_for_veto(enabled: bool) -> dict[str, dict[str, Any]]:
    """What the engine consults: nothing at all unless the reader switched the model on."""
    return load_answers() if enabled else {}
