"""The retrain loads scikit-learn in a worker thread, not on the event loop (#2138).

`_retrain` began with `from sklearn.preprocessing import LabelEncoder` on the event loop, and the
first import in a process loads scikit-learn and SciPy: 0.7-0.9 s on this box with a warm disk
cache, seconds on a cold runner. The first bulk answer of five rows or more in a process schedules a
retrain, so the stall came once per process, right after it: on the isolated E2E stack of 6 October
2026 the first bulk answer took 3.0-5.0 s and seven reads beside it ended together after 3.0-3.9 s.
That is the shape of questions-answer's CI failures — the first attempt's poll got no answer within
10 s, and the retry, in a process that had sklearn loaded, passed. The fit already ran in a thread
(#420); the imports now do too.

What is measured is where the import STATEMENTS run, so the test holds whether or not another test
loaded scikit-learn earlier in this process.
"""
from __future__ import annotations

import builtins
import threading

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.services import categorization_ml

pytestmark = pytest.mark.asyncio

_PIPELINE_MODULES = {
    "sklearn.compose",
    "sklearn.feature_extraction.text",
    "sklearn.linear_model",
    "sklearn.pipeline",
    "sklearn.preprocessing",
}


async def test_the_first_sklearn_import_of_a_retrain_runs_off_the_event_loop(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_import = builtins.__import__
    seen: list[tuple[str, int]] = []

    def spying(name: str, globals_: object = None, locals_: object = None, fromlist: object = (), level: int = 0):  # type: ignore[no-untyped-def]  # builtins.__import__'s own signature
        if level == 0 and name.startswith("sklearn"):
            seen.append((name, threading.get_ident()))
        return real_import(name, globals_, locals_, fromlist, level)  # type: ignore[arg-type]  # passed on as given

    monkeypatch.setattr(builtins, "__import__", spying)
    # An empty ledger: too little training data, so the retrain stops after its imports.
    assert await categorization_ml._retrain(db_session) == 0
    monkeypatch.undo()

    loop = threading.get_ident()
    assert seen, "the retrain imported nothing from scikit-learn"
    first, thread = seen[0]
    assert thread != loop, f"the retrain's first scikit-learn import ({first}) ran on the event loop"
    off_the_loop = {name for name, ident in seen if ident != loop}
    assert off_the_loop >= _PIPELINE_MODULES, (
        f"loaded on the event loop instead: {sorted(_PIPELINE_MODULES - off_the_loop)}"
    )
