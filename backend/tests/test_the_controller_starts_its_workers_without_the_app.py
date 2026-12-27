"""The xdist controller starts its workers before it imports the app, if at all (#2259).

The controller runs no test, but `tests/conftest.py` imported the app with itself, so in a coverage
shard the controller traced the whole app's import before it started a worker: 61-74 s before the
workers ran on CI, against 20-33 s without coverage. It now imports the app only under coverage,
and only once the workers are started, because its coverage is the one that counts the app's
module-level lines. The controller tells each worker whether it had the app when it started it
(`pytest_configure_node` in `tests/conftest.py`); a run without xdist has no controller, so this
holds in every run: with or without coverage, with or without xdist."""

from __future__ import annotations

import pytest


def test_the_controller_had_not_imported_the_app_when_it_started_this_worker(
    request: pytest.FixtureRequest,
) -> None:
    workerinput = getattr(request.config, "workerinput", None)
    if workerinput is None:
        return
    assert workerinput["controller_had_the_app"] is False, (
        "the xdist controller imported the app before it started its workers"
    )
