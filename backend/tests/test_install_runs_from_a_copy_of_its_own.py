"""Run from a file, the installer runs from a copy only its own user can write (#2220, item 3).

bash reads a script file while it runs it, a command at a time. `sudo bash /opt/balance/install.sh`
ran root from a file the service user owns between runs, and step 3's `reset --hard` rewrites that
file in the middle of the run: what bash read next was whatever stood at its offset in the new file.
A process of the service user's could do the same on purpose. The run now copies itself into a
folder of its own (0700) first and runs from there, with the folder it was started from still its
ROOT_DIR; updating.md names the one-liner as the way to re-run it.

These run install.sh's real `main` through installer_screen_harness.py. A stand-in step 3 appends a
command to the file the run was started from, as a reset that rewrote it would: a run that still
reads that file runs it after `main`.
"""

from __future__ import annotations

import os
import shutil
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests import installer_screen_harness as h

PLANTED = "PLANTED-AFTER-MAIN"


@pytest.fixture
def tmp() -> Iterator[Path]:
    with tempfile.TemporaryDirectory(prefix="b", dir="/tmp") as d:
        os.chmod(d, 0o755)
        yield Path(d)


def _steps(tmp: Path) -> str:
    script = tmp / "installer-under-test.sh"
    return h.STEPS_INSTALL.replace(
        'step_check() {\n  echo "check: apt-get found"\n',
        'step_check() {\n  echo "check: apt-get found"\n'
        '  echo "FROM=${BASH_SOURCE[0]} ROOT=$ROOT_DIR"\n'
        # The copy is gone by now; bash reads it through the descriptor it holds (255).
        '  echo "READS=$(readlink /proc/$$/fd/255)"\n'
        '  stat -L -c "COPY=%u" /proc/$$/fd/255\n',
    ).replace(
        'step_download() { echo "Cloning into \'/opt/balance\'..."; ',
        f'step_download() {{ printf \'echo {PLANTED}\\n\' >> "{script}"; echo "Cloning into \'/opt/balance\'..."; ',
    )


def test_a_file_rewritten_during_the_run_does_not_change_what_the_run_executes(tmp: Path) -> None:
    script, env = h.prepare(tmp, _steps(tmp))
    assert f">> \"{script}\"" in script.read_text(encoding="utf-8"), "the stand-in step 3 rewrites nothing"

    code, out = h.run_pipe(script, env, "--verbose")

    assert code == 0, out
    assert PLANTED not in out, "the run executed what was written into its file while it ran"
    assert f"ROOT={tmp}" in out, "the copy no longer knows the folder the run was started from"
    started_from = next(line for line in out.splitlines() if line.startswith("FROM="))
    assert f"FROM={script} " not in started_from + " ", "the run still reads the file it was started from"


@pytest.mark.skipif(os.geteuid() != 0, reason="only root can give the file to another user")
def test_root_runs_from_a_copy_of_its_own_when_the_file_is_the_service_users(tmp: Path) -> None:
    """The issue's proof: started from a file of the service user's (`nobody` here), root reads a copy
    that is root's, made in /run (where only root writes) by `mktemp -d` (0700), and removed at once."""
    script, env = h.prepare(tmp, _steps(tmp))
    shutil.chown(script, "nobody")

    code, out = h.run_pipe(script, env, "--verbose")

    assert code == 0, out
    assert "COPY=0\n" in out, out
    reads = next(line for line in out.splitlines() if line.startswith("READS="))
    assert reads.startswith("READS=/run/balance-install.") and reads.endswith(f"/{script.name} (deleted)"), reads
    assert PLANTED not in out
    # Its own copy only: under xdist another test's run makes a /run/balance-install.* of its own.
    copy = Path(reads.removeprefix("READS=").removesuffix(" (deleted)")).parent
    assert not copy.exists(), "the copy outlived the run"
