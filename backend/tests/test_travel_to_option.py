"""`--travel-to` is a mechanism that moves the clock, and a mechanism nobody guards is the kind of
thing that goes quiet a year later (#770). This file is the guard: it drives pytest in a child
process with and without the flag and reads what the clock said there.

Three things it holds, and each one is a way the option could silently stop being what it is:

  * the flag exists — a child run with `--travel-to` exits 0 rather than "unrecognized arguments";
  * the flag moves the clock — the probe below, run under `--travel-to 2026-01-01`, reads that day
    from `today_local()` and the session header says so;
  * the probe reads the moved clock and not its own expectation — under the flag but told to expect
    another day, the probe FAILS. Without that third leg the first two would pass on a probe that
    asserts nothing.

The probe is an ordinary test with an ordinary assertion when nothing drives it: `today_local()`
agrees with the wall clock in Europe/Amsterdam. Only the driver's environment variable sharpens it
to a named day.

And a fourth: a test marked `wall_clock`, which reads a clock the flag does not move, is skipped
under the flag with its reason, runs without it, and cannot be marked without a reason (#1929).
"""

from __future__ import annotations

import os
import subprocess
import sys
from datetime import date, datetime
from pathlib import Path

import pytest

from app.core.timezone import local_tz, today_local

PROBE_ENV = "BALANCE_TRAVEL_PROBE_EXPECTS"
BACKEND = Path(__file__).resolve().parents[1]


def test_probe_reads_the_clock() -> None:
    """Reads the day the process clock says; sharpened to a named day by the driver below."""
    expected = os.environ.get(PROBE_ENV)
    seen = today_local()
    if expected is not None:
        assert seen == date.fromisoformat(expected), f"the clock reads {seen}, the driver expected {expected}"
    else:
        assert seen == datetime.now(local_tz()).date()


@pytest.mark.wall_clock("the file system stamps a file with the real clock")
def test_wall_clock_probe(tmp_path: Path) -> None:
    """Reads the file system's clock beside the process clock, so it fails wherever only one moves."""
    stamp = tmp_path / "stamp"
    stamp.write_text("now", encoding="utf-8")
    assert datetime.fromtimestamp(stamp.stat().st_mtime, local_tz()).date() == today_local()


def _child(*args: str, expects: str, probe: str = "test_probe_reads_the_clock") -> subprocess.CompletedProcess[str]:
    env = {**os.environ, PROBE_ENV: expects}
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            # NOT `-q`: the session header line this file reads is suppressed under quiet.
            "-p",
            "no:cacheprovider",
            "-o",
            "addopts=",
            *args,
            "tests/test_travel_to_option.py",
            "-k",
            probe,
        ],
        cwd=BACKEND,
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )


def test_travel_to_moves_the_whole_session_to_the_named_day() -> None:
    run = _child("--travel-to", "2026-01-01", expects="2026-01-01")
    assert run.returncode == 0, run.stdout + run.stderr
    assert "clock travelled to 2026-01-01 12:00 Europe/Amsterdam" in run.stdout, run.stdout


@pytest.mark.wall_clock("the child runs on the real clock, the parent's today_local() travelled")
def test_without_the_flag_the_clock_is_the_wall_clock() -> None:
    run = _child(expects=today_local().isoformat())
    assert run.returncode == 0, run.stdout + run.stderr
    assert "clock travelled" not in run.stdout, run.stdout


def test_the_probe_reads_the_clock_and_not_its_own_expectation() -> None:
    """THE INSTRUMENT: under the flag but expecting another day, the probe must fail — otherwise
    the two tests above would pass on a probe that asserts nothing."""
    run = _child("--travel-to", "2026-01-01", expects="2026-03-01")
    assert run.returncode != 0, "the probe passed while the clock and its expectation disagreed"
    assert "the driver expected 2026-03-01" in run.stdout, run.stdout


def test_a_wall_clock_test_is_skipped_under_the_flag_and_says_why() -> None:
    """Under the flag the probe above would fail (the file is stamped today, the clock reads
    1 January 2026); its mark skips it instead, and the skip names the clock it reads."""
    run = _child("--travel-to", "2026-01-01", "-rs", expects="2026-01-01", probe="test_wall_clock_probe")
    assert run.returncode == 0, run.stdout + run.stderr
    assert "1 skipped" in run.stdout, run.stdout
    assert "the file system stamps a file with the real clock" in run.stdout, run.stdout


def test_without_the_flag_a_wall_clock_test_runs() -> None:
    run = _child(expects="unused", probe="test_wall_clock_probe")
    assert run.returncode == 0, run.stdout + run.stderr
    assert "1 passed" in run.stdout, run.stdout


def test_a_wall_clock_mark_without_a_reason_is_refused() -> None:
    """Every skip says which clock it reads, so a mark that names none stops the session."""
    from tests.conftest import wall_clock_reason

    assert wall_clock_reason(pytest.mark.wall_clock("SQLite's func.now()").mark, "t") == "SQLite's func.now()"
    assert wall_clock_reason(pytest.mark.wall_clock(reason="a file's mtime").mark, "t") == "a file's mtime"
    with pytest.raises(pytest.UsageError, match="needs a reason"):
        wall_clock_reason(pytest.mark.wall_clock.mark, "tests/test_x.py::test_y")
