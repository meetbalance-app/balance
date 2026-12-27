"""#2170 item 4 — a live update keeps its status file's time moving, and says that it does.

GET /system/update/status called a run dead only an hour after its start: the status file changes
at a step's begin and end, and a build runs for minutes in between, so its silence said nothing. A
run killed by the out-of-memory killer or a reboot showed "Updating" with no button for that hour.
apply_update.sh now moves the file's time at every beat of its spinner or heartbeat and writes
`"heartbeat": true` into it, and the reader calls a beating run whose file stopped moving for three
minutes failed (test_update_status_endpoint.py). These tests run apply_update.sh's own status writer
and progress section, as test_progress_during_long_steps.py does, with a beat every second.
"""

from __future__ import annotations

import json
import subprocess
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests import installer_screen_harness as h
from tests.test_progress_during_long_steps import _update_script, _update_tree

# The file's time once the step began, and again after a few beats.
STEPS = (
    'update_step "Building frontend" frontend_build\n'
    'stat -c %Y "$UPDATE_STATUS_FILE" > "$REPO_ROOT/moved-at-begin"\n'
    "sleep 3.5\n"
    'stat -c %Y "$UPDATE_STATUS_FILE" > "$REPO_ROOT/moved-later"\n'
    "step_done\n"
)


@pytest.fixture
def tmp() -> Iterator[Path]:
    with tempfile.TemporaryDirectory(prefix="b", dir="/tmp") as d:
        yield Path(d)


def _moved(tree: Path) -> tuple[int, int]:
    return int((tree / "moved-at-begin").read_text()), int((tree / "moved-later").read_text())


def _status(tree: Path) -> dict[str, object]:
    return json.loads((tree / "backend" / "data" / "update_status.json").read_text(encoding="utf-8"))


def test_the_heartbeat_without_a_terminal_moves_the_status_file(tmp: Path) -> None:
    """The button's run: no terminal, the heartbeat line every beat, and the file's time with it."""
    tree = _update_tree(tmp)
    proc = subprocess.run(["bash", str(_update_script(tree, STEPS))], cwd=tree, capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    begin, later = _moved(tree)
    assert later >= begin + 2, (begin, later)
    assert _status(tree)["heartbeat"] is True


def test_the_spinner_in_a_terminal_moves_the_status_file(tmp: Path) -> None:
    tree = _update_tree(tmp)
    env = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": str(tmp), "LANG": "C.UTF-8", "TERM": "xterm-256color"}
    code, out = h.run_pty(_update_script(tree, STEPS), env, rows=24)
    assert code == 0, out
    begin, later = _moved(tree)
    assert later >= begin + 2, (begin, later)
    assert _status(tree)["heartbeat"] is True


def test_a_tree_without_the_progress_block_says_it_does_not_beat(tmp: Path) -> None:
    """Without install.sh's block nothing moves the file between steps, and the file says so: the
    reader then keeps the hour."""
    tree = _update_tree(tmp)
    (tree / "install.sh").write_text("# no progress block here\n", encoding="utf-8")
    proc = subprocess.run(["bash", str(_update_script(tree, STEPS))], cwd=tree, capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert _status(tree)["heartbeat"] is False
