"""The error box says what happened to the data, not what usually happens (#1894).

Two runs the box described wrongly. A legacy layout (the install directory holds a database and
no .git, and there is no balance.service unit; the database alone makes the run an update, see
test_installer_detects_an_update.py) stops in step 3,
where the wipe guard refuses to delete that database; the box said "Your data: None yet: this is
a new installation." right above the guard's own lines in the log, the BALANCE_FORCE_WIPE
override among them. And an update that migrated the database with no copy made first said
"Your data: Untouched.".

These run install.sh's real `main` through installer_screen_harness.py, as
test_installer_screen.py does; the first runs the real step 3 too, pointed at a directory of the
test's own.
"""

from __future__ import annotations

import re
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests import installer_screen_harness as h


@pytest.fixture
def tmp() -> Iterator[Path]:
    """A short directory, so the log's path is as long as the real one (/var/log/balance/…)."""
    with tempfile.TemporaryDirectory(prefix="b", dir="/tmp") as d:
        yield Path(d)


def _box(screen: h.Screen) -> str:
    """The last box on the terminal as one line: no frame, every run of spaces one space."""
    rows = screen.text()
    top = max(i for i, row in enumerate(rows) if row.startswith(("╭", "+-")))
    bottom = max(i for i, row in enumerate(rows) if row.startswith(("╰", "+-")))
    return re.sub(r"\s+", " ", re.sub(r"[│|]", " ", "\n".join(rows[top : bottom + 1])))


def test_a_refused_wipe_says_the_database_is_there_and_left_alone(tmp: Path) -> None:
    install_dir = tmp / "opt-balance"
    db = install_dir / "backend" / "data" / "balance.db"
    db.parent.mkdir(parents=True)
    db.write_bytes(b"SQLite format 3\x00")
    text = h.INSTALL_SH.read_text(encoding="utf-8")
    text = text.replace('INSTALL_DIR="/opt/balance"', f'INSTALL_DIR="{install_dir}"').replace("${SUDO} mkdir -p /opt\n", "")
    steps = h.STEPS_INSTALL.replace("step_download() {", "step_download_stand_in() {")
    script, env = h.prepare(tmp, steps, script_text=text)
    # The safe.directory lines answer as on a fresh box; a clone would mean the guard let it pass.
    git = tmp / "stubs" / "git"
    git.write_text(
        "#!/bin/bash\n"
        'case "$*" in\n'
        '  config*) [[ "$*" == *--get-all* ]] && exit 1; exit 0 ;;\n'
        '  clone*) echo "the guard let a clone through" >&2; exit 99 ;;\n'
        "esac\n"
        "exit 0\n"
    )
    git.chmod(0o755)
    code, out = h.run_pty(script, env, rows=60)
    screen = h.Screen(60, 80)
    screen.feed(out)
    box = _box(screen)
    assert code == 1, box
    assert db.exists()
    assert "refusing to delete" in box, "the guard's own lines are the last lines of the log"
    assert f"There is already a database in {install_dir}, so this run stopped instead of installing over it." in box, box
    assert f"Your data Untouched. This run changed nothing in {install_dir}." in box, box
    assert "Balance now As it was before this run." in box, box
    assert "None yet" not in box and "new installation" not in box, box
    assert "Not installed yet" not in box, box
    assert "stopped (exit code" not in box, box


def test_an_update_that_migrated_without_a_copy_does_not_call_the_data_untouched(tmp: Path) -> None:
    """Step 3 made no copy (no database under backend/data, or a tree on no branch), step 4 ran
    the migrations, and step 5 failed."""
    steps = h.STEPS_UPDATE + (
        '\nstep_download() { echo "Fetching origin"; INSTALLED_VERSION=0.3.1; }\n'
        'step_build() { echo "> next build"; exit 1; }\n'
    )
    run = h.run(tmp, steps, tty=True, rows=60, update=True)
    assert run.code == 1
    assert run.screen is not None
    box = _box(run.screen)
    assert "Step 5 stopped (exit code 1)." in box, box
    assert "Your data Moved to the new version by this run. No copy was made first." in box, box
    assert "Untouched" not in box, box
