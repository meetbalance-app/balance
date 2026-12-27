"""The net under the sandbox reaches the whole tree, not two named paths (15 September 2026).

The applyscript for #1098 left `tests/fixtures/test_eb_session_runtime.json.imported-<stamp>`
behind — a test wrote into the real tree, outside `backend/data/` and `.env`, and the net that
existed for exactly this class (root-owned files the service cannot prune) never looked there.
Two rules now, both held here:

  A  the tree as git sees it is the same after the session as before — every line of
     `git status --porcelain --untracked-files=all` that appears or vanishes is named;
  B  under `backend/`, every FILE this user wrote since the session began is named — the tool
     caches excepted, and under `data/` directories too, as before.

The first test is the red-first: it puts the remnant where the applyscript left it, asks the
real net, and expects the path back. Against the net as it stood (data/ and .env only) it fails.
"""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from tests import conftest

BACKEND = Path(__file__).resolve().parents[1]


def test_the_net_names_the_remnant_the_applyscript_left() -> None:
    remnant = BACKEND / "tests" / "fixtures" / "test_eb_session_runtime.json.imported-20260915T112610Z"
    assert not remnant.exists()
    remnant.write_text("[]", encoding="utf-8")
    try:
        # `settle=0`: the scan asks twice, and the case for THAT is made below. Paying the default
        # settle here would hold a real path under backend/ for a second and a half, which is
        # exactly the window every other worker — and the child pytest run in
        # `test_travel_to_option.py` — fell into.
        assert str(remnant) in conftest._written_by_this_session(settle=0)
    finally:
        remnant.unlink()


def test_the_second_look_keeps_a_leftover_and_drops_one_that_was_in_flight() -> None:
    """`_still_there` is the difference between a leftover and a file another worker was holding.

    The suite runs on xdist and the test above writes the remnant into the REAL tree for three
    lines. Every other worker's session teardown reads `git status` during those three lines, so a
    correct suite went red on a path that no longer existed — five teardowns in one run on 18
    September 2026. Asking twice separates the two cases without suppressing anything by name.
    """
    # Its own snapshot, passed in: the module-level one is taken at import and `git status` is not
    # readable everywhere (CI's backend shard has no git to ask, and the rule says nothing there
    # rather than guessing). Taking it here keeps the case runnable wherever git IS readable, and
    # the no-git branch is asserted separately below.
    before = conftest._tree_as_git_sees_it()
    leftover = BACKEND / "tests" / "fixtures" / "second-look-probe.json.imported-20260918T000000Z"
    assert not leftover.exists()
    line = f"?? {leftover.relative_to(BACKEND.parent)}"
    if before is None:
        # Rule A is not armed without a snapshot, so there is nothing here to measure. The
        # `snapshot is None` branch returns the list untouched, which is what keeps a real
        # leftover reportable on a box where the second look cannot be taken.
        pytest.skip("git status is not readable here, so rule A says nothing and neither does this")
    leftover.write_text("[]", encoding="utf-8")
    try:
        # It is on disk, so a second look finds it again — a real leftover still fails the net.
        # `settle=0`: the point under test is that it looks TWICE, not how long it waits — and a
        # real-tree file held for the default second and a half is long enough for the child
        # pytest run in `test_travel_to_option` to see it through the mtime net, which has no
        # second look. Measured: five teardowns and one child run red, from this test alone.
        assert conftest._still_there([line], settle=0, before=before) == [line]
    finally:
        leftover.unlink()
    # It is gone, so the same line is dropped — this is the case that was going red.
    assert conftest._still_there([line], settle=0, before=before) == []
    # And an empty list never pays the second look at all.
    assert conftest._still_there([]) == []


def test_the_scan_drops_a_file_that_was_gone_by_the_second_look() -> None:
    """The mtime scan keeps a leftover and drops one another worker was holding.

    Rule A got its second look first; this is the half that was still going red afterwards, and it
    is the half that the child pytest run inside `test_travel_to_option.py` reads.
    """
    probe = BACKEND / "tests" / "fixtures" / "mtime-probe.json.imported-20260918T000000Z"
    assert not probe.exists()
    probe.write_text("[]", encoding="utf-8")
    try:
        assert str(probe) in conftest._written_by_this_session(settle=0)
    finally:
        probe.unlink()
    # Gone before the second look, so it is not reported — even though its mtime is in the window.
    assert str(probe) not in conftest._written_by_this_session(settle=0)


@pytest.mark.wall_clock("the file system stamps each file's mtime with the real clock")
def test_rule_b_names_files_under_backend_and_leaves_the_tool_caches_alone(tmp_path: Path) -> None:
    from tests.conftest import written_under

    since = time.time() - 1
    remnant = tmp_path / "tests" / "fixtures" / "x.json.imported-20260915T112610Z"
    a_backup = tmp_path / "data" / "env-backups"
    for p in (
        remnant,
        tmp_path / ".pytest_cache" / "v" / "cache" / "nodeids",
        tmp_path / "app" / "__pycache__" / "x.cpython-312.pyc",
        tmp_path / ".hypothesis" / "constants" / "a",
        tmp_path / ".mypy_cache" / "3.12" / "x.json",
        tmp_path / ".ruff_cache" / "x",
        tmp_path / ".venv" / "lib" / "site.py",
        tmp_path / ".coverage",
        tmp_path / ".coverage.gw0.12345",
        # mutmut's own files, written where it runs this suite (#1369): the stats, the verdicts it
        # rewrites beside each mutated module after every mutant, and its debug log.
        tmp_path / "mutmut-stats.json",
        tmp_path / "app" / "services" / "fx.py.meta",
        tmp_path / "mutmut-debug.log",
        tmp_path / "data" / "logs" / "app.log",
        tmp_path / "data" / "balance.db",
        tmp_path / "data" / "balance.db-wal",
    ):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("x", encoding="utf-8")
    a_backup.mkdir()

    named = written_under(tmp_path, since=since, uid=os.getuid())

    # The remnant and the root-owned directory under data/; nothing the tools or the service wrote.
    assert named == sorted([str(remnant), str(a_backup)])


def test_rule_b_counts_nothing_that_predates_the_session(tmp_path: Path) -> None:
    from tests.conftest import written_under

    old = tmp_path / "tests" / "fixtures" / "old.json"
    old.parent.mkdir(parents=True)
    old.write_text("x", encoding="utf-8")

    assert written_under(tmp_path, since=time.time() + 60, uid=os.getuid()) == []


def test_rule_a_names_what_appeared_and_what_vanished() -> None:
    from tests.conftest import tree_changes

    before = {" M backend/app/main.py", "?? notes.txt"}
    after = {" M backend/app/main.py", "?? backend/tests/fixtures/x.json.imported-1"}

    assert tree_changes(before, after) == ["?? backend/tests/fixtures/x.json.imported-1", "?? notes.txt"]
    assert tree_changes(before, before) == []
