"""A command a root run starts as the service user runs off root's terminal (#2733).

`runuser -u` keeps the caller's controlling terminal. A hook or a build script of the service
user's tree, started by the installer or the updater as root, shared root's terminal, and where sudo
has no `use_pty` it could push keystrokes into root's shell with TIOCSTI. Every `runuser -u` of
those root runs now starts behind `setsid -w`, in a session of its own with no controlling
terminal, its input not root's terminal.

The installer's and the updater's own lines run here in a pseudo-terminal, each cut from the script
by its fences as the neighbouring tests do, with a `runuser` first on PATH that runs the command as
the caller and notes, before it does, whether it still has a controlling terminal and whether its
input is a terminal. The run itself notes the same first, so a terminal that did not reach the run
cannot pass for a detached command. A scan holds every other `runuser -u` of the five scripts root
runs behind `setsid -w`.
"""

from __future__ import annotations

import os
import pty
import re
import select
import shutil
import signal
import subprocess
import time
from pathlib import Path

import pytest

from tests.test_install_git_dir_holds_nothing_that_waits import _clone
from tests.test_install_remote_url import INSTALL_SH, _block
from tests.test_update_stops_on_a_branch import APPLY_UPDATE

REPO_ROOT = Path(__file__).resolve().parents[2]
MIGRATE = REPO_ROOT / "scripts" / "migrate_to_hardened_service.sh"
ROOT_RUNS = [
    INSTALL_SH,
    APPLY_UPDATE,
    MIGRATE,
    REPO_ROOT / "scripts" / "restore_pre_update_snapshot.sh",
    REPO_ROOT / "scripts" / "backup_offsite.sh",
]
OWNER_BLOCK = "# AFTER THAT STEP ROOT'S GIT RUNS AS THE TREE'S OWNER (#2220)."
NOTE = (
    '{ if (exec 3</dev/tty) 2>/dev/null; then t=terminal; else t=no-terminal; fi\n'
    '  if [ -t 0 ]; then i=input-terminal; else i=input-other; fi\n'
    '  echo "$t $i"; } >>"$NOTES"\n'
)
DETACHED = "no-terminal input-other"
BOUND = 30

pytestmark = pytest.mark.skipif(
    any(shutil.which(tool) is None for tool in ("git", "setsid", "timeout")),
    reason="needs git, setsid and timeout",
)


def _shims(tmp_path: Path) -> Path:
    """A bin folder whose `runuser` notes how it was started and then runs the command as the caller."""
    folder = tmp_path / "shim-bin"
    folder.mkdir()
    (folder / "runuser").write_text(
        '#!/bin/bash\n[ "$1" = -u ] && [ "$3" = -- ] || exit 2\n' + NOTE + 'shift 3\nexec "$@"\n',
        encoding="utf-8",
    )
    (folder / "runuser").chmod(0o755)
    return folder


def _in_a_terminal(script: str, tmp_path: Path) -> tuple[int, list[str], str]:
    """Run `script` in bash on a pseudo-terminal of its own (its controlling terminal); returns the
    exit status, the notes (the run's own first) and what the terminal showed."""
    notes = tmp_path / "notes"
    notes.write_text("", encoding="utf-8")
    env = {
        "PATH": f"{_shims(tmp_path)}:/usr/local/bin:/usr/bin:/bin",
        "HOME": str(tmp_path),
        "LANG": "C.UTF-8",
        "NOTES": str(notes),
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_TERMINAL_PROMPT": "0",
    }
    pid, fd = pty.fork()
    if pid == 0:  # pragma: no cover - the child
        os.chdir(tmp_path)
        os.execve("/bin/bash", ["bash", "-c", NOTE + script], env)
    shown = b""
    deadline = time.monotonic() + BOUND
    try:
        while time.monotonic() < deadline:
            ready, _, _ = select.select([fd], [], [], 0.5)
            if not ready:
                continue
            try:
                chunk = os.read(fd, 4096)
            except OSError:
                break
            if not chunk:
                break
            shown += chunk
        else:
            os.kill(pid, signal.SIGKILL)
    finally:
        _, status = os.waitpid(pid, 0)
        os.close(fd)
    return os.waitstatus_to_exitcode(status), notes.read_text(encoding="utf-8").splitlines(), shown.decode(errors="replace")


def _assigned(script: Path, name: str) -> str:
    """The lines of `script` that assign the array `name` its service-user command, to the closing `)`."""
    lines = script.read_text(encoding="utf-8").splitlines()
    start = next(i for i, line in enumerate(lines) if re.match(rf"\s*{name}=\((setsid|runuser) ", line))
    end = next(i for i in range(start, len(lines)) if lines[i].rstrip().endswith(")"))
    return "\n".join(lines[start : end + 1]) + "\n"


def _function(script: Path, name: str) -> str:
    lines = script.read_text(encoding="utf-8").splitlines()
    start = lines.index(f"{name}() {{")
    end = next(i for i in range(start + 1, len(lines)) if lines[i] == "}")
    return "\n".join(lines[start : end + 1]) + "\n"


def _assert_detached(status: int, notes: list[str], shown: str, calls: int) -> None:
    assert status == 0, shown
    # The run itself sits on the terminal, so a detached note below is the command's own doing.
    assert notes[:1] == ["terminal input-terminal"], (notes, shown)
    assert len(notes) == 1 + calls, (notes, shown)
    assert notes[1:] == [DETACHED] * calls, (notes, shown)


def test_the_installers_git_as_the_service_user_has_no_terminal(tmp_path: Path) -> None:
    checkout = _clone(tmp_path)
    script = (
        "set -euo pipefail\nSUDO=''\nGIT_CRED_DIR=''\n"
        'id() { if [[ "$*" == "-u balance" ]]; then echo 65534; return 0; fi; command id "$@"; }\n'
        + _block("git_dir_odd() {", "}")
        + _block("repo_git() {", "}")
        + f'repo_git "{checkout}" rev-parse HEAD >/dev/null\n'
    )
    status, notes, shown = _in_a_terminal(script, tmp_path)

    # Its two reads of the repository's configuration, then the call itself.
    _assert_detached(status, notes, shown, 3)


def test_the_installers_git_reads_no_input_of_roots_unless_it_asks(tmp_path: Path) -> None:
    """A loop of root's that reads a list (the release tags) and calls repo_git in its body handed
    that list on to the service user's git, whose commands could eat lines of it. Only the call that
    names REPO_GIT_INPUT=1 (`cat-file --batch`) is fed."""
    checkout = _clone(tmp_path)
    head = _git_head(checkout)
    script = (
        "set -euo pipefail\nSUDO=''\nGIT_CRED_DIR=''\n"
        'id() { if [[ "$*" == "-u balance" ]]; then echo 65534; return 0; fi; command id "$@"; }\n'
        + _block("git_dir_odd() {", "}")
        + _block("repo_git() {", "}")
        + f'printf "root\'s list\\n" | {{ repo_git "{checkout}" cat-file --batch-check; }} >"$NOTES.unfed"\n'
        + f'printf "{head}\\n" | {{ REPO_GIT_INPUT=1 repo_git "{checkout}" cat-file --batch-check; }} >"$NOTES.fed"\n'
    )
    status, _notes, shown = _in_a_terminal(script, tmp_path)

    assert status == 0, shown
    assert (tmp_path / "notes.unfed").read_text(encoding="utf-8") == "", shown
    assert (tmp_path / "notes.fed").read_text(encoding="utf-8").startswith(f"{head} commit "), shown


def _git_head(checkout: Path) -> str:
    return subprocess.run(
        ["git", "-C", str(checkout), "rev-parse", "HEAD"], capture_output=True, text=True, check=True,
        env={"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1", "PATH": os.environ["PATH"]},
    ).stdout.strip()


def test_the_installers_backend_and_build_steps_as_the_service_user_have_no_terminal(tmp_path: Path) -> None:
    (tmp_path / "backend").mkdir()
    (tmp_path / "frontend").mkdir()
    script = (
        f"set -euo pipefail\nSUDO=''\nBACKEND_DIR='{tmp_path}/backend'\nUV_PYTHON='>=3.11'\n"
        f"LENT=('{tmp_path}/frontend')\n"
        + _assigned(INSTALL_SH, "BACKEND_AS")
        + _assigned(INSTALL_SH, "BUILD_AS")
        + _block("owner_output_via_root() {", "}")
        + _block("backend_run() {", "}")
        + _block("backend_build() {", "}")
        + _block("build_as() {", "}")
        + "backend_run true\nbuild_as true\n"
    )
    status, notes, shown = _in_a_terminal(script, tmp_path)

    _assert_detached(status, notes, shown, 2)


def test_the_updaters_commands_as_the_tree_owner_have_no_terminal(tmp_path: Path) -> None:
    """Root's update past the hardening step: root asks, and the service user owns .git."""
    tree = _clone(tmp_path)
    script = (
        "set -Eeuo pipefail\nSERVICE_USER=balance\n"
        f'REPO_ROOT="{tree}"\n'
        'id() { if [ "$*" = "-u" ]; then echo 0; elif [ "$*" = "-u balance" ]; then command id -u; else command id "$@"; fi; }\n'
        + _block_of(APPLY_UPDATE, OWNER_BLOCK, "fi")
        + '"${AS_TREE_OWNER[@]}" git -C "$REPO_ROOT" rev-parse HEAD >/dev/null\n'
        # A command of root's own after the step: its input is not root's terminal either.
        + '[ ! -t 0 ]\n'
    )
    status, notes, shown = _in_a_terminal(script, tmp_path)

    _assert_detached(status, notes, shown, 1)


def test_the_hardening_steps_commands_as_the_service_user_have_no_terminal(tmp_path: Path) -> None:
    script = (
        "set -euo pipefail\nSERVICE_USER=balance\n"
        + _function(MIGRATE, "as_service")
        # Root's runroot runs the command itself; the test's user is no root and has no sudo.
        + 'runroot() { "$@"; }\n'
        + "as_service true\n"
    )
    status, notes, shown = _in_a_terminal(script, tmp_path)

    _assert_detached(status, notes, shown, 1)


def _block_of(script: Path, start_marker: str, end_line: str) -> str:
    lines = script.read_text(encoding="utf-8").splitlines()
    start = next(i for i, line in enumerate(lines) if start_marker in line)
    end = next(i for i in range(start + 1, len(lines)) if lines[i] == end_line)
    return "\n".join(lines[start : end + 1]) + "\n"


def _runuser_calls(script: Path) -> list[tuple[int, str]]:
    """Each line of `script` that runs `runuser -u` (a comment, and a command named inside double
    quotes for the operator to type, run nothing), with the line's text before that word."""
    found = []
    for number, line in enumerate(script.read_text(encoding="utf-8").splitlines(), 1):
        if line.lstrip().startswith("#"):
            continue
        code = re.sub(r'"(?:[^"\\]|\\.)*"', '""', line)
        for match in re.finditer(r"\brunuser -u\b", code):
            found.append((number, code[: match.start()]))
    return found


def test_every_runuser_of_a_root_run_starts_behind_setsid() -> None:
    calls = {script.name: _runuser_calls(script) for script in ROOT_RUNS}
    # install.sh 6, apply_update.sh 2, the hardening step 1, the restore 1, the off-site copy 2.
    assert sum(len(found) for found in calls.values()) >= 12, calls
    for name, found in calls.items():
        for number, before in found:
            # `setsid -w` earlier in the same command: no pipe, list or `&&` between them.
            tail = re.split(r"\|\||&&|[|;&]", before)[-1]
            assert re.search(r"\bsetsid -w\b", tail), f"{name}:{number}: runuser -u without setsid -w before it"
