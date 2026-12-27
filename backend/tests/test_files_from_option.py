"""`--files-from` (tests/conftest.py) is how CI's backend shards name their files, so a quiet fault in
it would run less than the shard claims. This file is the guard: it drives pytest in a child process
and reads what the child collected.

  * a list collects exactly the tests its files hold, the same node ids as naming the files;
  * every way a list can be wrong stops the session (exit 4 or worse): an empty list, a name that
    is no file, a name `python_files` would not collect, a file or node id as the argument instead
    of a directory, a listed file the walk never reaches;
  * `-n auto` counts the list as the files it names: one or two run in process.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests import conftest

BACKEND = Path(__file__).resolve().parents[1]
LISTED = ["tests/test_travel_to_option.py", "tests/test_files_from_option.py"]


def _collect(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "-o", "addopts=", "--co", "-q", *args],
        cwd=BACKEND,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )


def _node_ids(run: subprocess.CompletedProcess[str]) -> list[str]:
    return sorted(line for line in run.stdout.splitlines() if "::" in line)


def _listing(tmp_path: Path, names: list[str]) -> str:
    listing = tmp_path / "files.txt"
    listing.write_text("".join(f"{name}\n" for name in names), encoding="utf-8")
    return str(listing)


def test_a_list_collects_what_naming_its_files_collects(tmp_path: Path) -> None:
    by_list = _collect(f"--files-from={_listing(tmp_path, LISTED)}", "tests")
    by_name = _collect(*LISTED)
    assert by_list.returncode == 0, by_list.stdout + by_list.stderr
    assert by_name.returncode == 0, by_name.stdout + by_name.stderr
    assert _node_ids(by_list), by_list.stdout
    assert _node_ids(by_list) == _node_ids(by_name)
    assert {node.split("::", 1)[0] for node in _node_ids(by_list)} == set(LISTED)


@pytest.mark.parametrize(
    ("names", "extra", "expect"),
    [
        ([], ["tests"], "the list names no file"),
        (["tests/test_no_such_file.py"], ["tests"], "is no file"),
        (["tests/conftest.py"], ["tests"], "does not match python_files"),
        (LISTED, [LISTED[0]], "takes the directories to walk"),
        (LISTED, [f"--ignore={LISTED[0]}", "tests"], "never reached"),
    ],
    ids=["empty", "missing", "not-a-test-file", "file-argument", "never-reached"],
)
def test_a_wrong_list_stops_the_session(tmp_path: Path, names: list[str], extra: list[str], expect: str) -> None:
    run = _collect(f"--files-from={_listing(tmp_path, names)}", *extra)
    assert run.returncode not in (0, 5), run.stdout + run.stderr
    assert expect in run.stdout + run.stderr, run.stdout + run.stderr


@pytest.mark.parametrize(("names", "workers"), [(LISTED[:1], 0), (LISTED, 0), ([*LISTED, "tests/conftest.py"], None)])
def test_auto_workers_count_the_listed_files(tmp_path: Path, names: list[str], workers: int | None) -> None:
    config = SimpleNamespace(
        getoption=lambda name: _listing(tmp_path, names) if name == "--files-from" else None,
        args=["tests"],
        invocation_params=SimpleNamespace(dir=BACKEND),
    )
    assert conftest.pytest_xdist_auto_num_workers(config) == workers
