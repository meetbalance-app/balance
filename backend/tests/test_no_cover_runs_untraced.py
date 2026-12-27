"""A `no_cover` test runs with no coverage measuring it, in an xdist worker too (#2259).

pytest-cov starts a second, never-saved `Coverage` in every xdist worker; when `no_cover` paused
the real one, that one took over, so the static CI-tooling tests ran fully traced in the coverage
shards. `tests/conftest.py` stops it. Without `--cov` nothing runs either, so this holds in every
run: with or without coverage, with or without xdist."""

from __future__ import annotations

import sys

import pytest


@pytest.mark.no_cover
def test_a_no_cover_test_runs_with_no_coverage_running() -> None:
    coverage = sys.modules.get("coverage")
    running = coverage.Coverage.current() if coverage is not None else None
    assert running is None, f"a Coverage still measures a no_cover test: {running!r}"
