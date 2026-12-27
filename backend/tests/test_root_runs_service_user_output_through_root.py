"""The git a root run starts as the service user writes its output through root, not to root's terminal (#2736).

Since #2733 such a command has no controlling terminal and its input is never root's terminal, so
`TIOCSTI` is gone. Its stdout and stderr still were root's terminal, which an interactive shell
opens for reading and writing: through them a process of the service user's could read what root
types while the command runs. The installer's `repo_git` already read git's stdout from a file of
root's; its stderr now goes to a second one, shown after the call. The updater's
`AS_TREE_OWNER_VIA_ROOT` does the same for the rollback's git, the deploy tag, the smoke check and
the removals as the tree's owner; a file root cannot make runs no command.

The short commands followed (#2738). Five kinds of short command still had root's terminal as their
stdout and stderr, through which a process of that user's could read what root types while the
command runs: the installer's passkeys read and pre-upgrade copy, the updater's status writes, its
record of the database copy, its rollback's put-back of the bundle and the landing page and the
database owner's count, and the restore and off-site scripts' `as_owner` (the off-site status
stamp's stdout too). Each now goes through two files of root's, shown after it ends on their own
streams, and a file root cannot make runs no command. The builds keep root's terminal for their live
output (docs/rules/security.md).

The last two groups followed (#2744): install.sh step 4's short `backend_run` commands (the key
heal, the seal of the database's copies, the .env heal, the migrations, the removal of a failed
update's record, the database's init and the categorisation reset) and the hardening step's short
`as_service` commands (the uv check and do_chown's `find` and `chmod`). Each goes the same way and
fails closed the same way; step 4's `uv sync` (backend_build) and the venv's build in the hardening
step (as_service_live) keep root's terminal. Every route through root also closes fd 3 and 4, where
the installer's and the updater's progress display keep root's terminal open for reading and writing.

The scripts' own lines run in a pseudo-terminal, each cut from the script by its fences, with a
`runuser` first on PATH that notes, before it runs the command as the caller, whether its stdout and
stderr are a terminal. The run notes the same first, so a terminal that did not reach the run cannot
pass for a command off it.
"""

from __future__ import annotations

import os
import pty
import re
import select
import shutil
import signal
import sqlite3
import sys
import time
from pathlib import Path

import pytest

from tests.test_install_git_dir_holds_nothing_that_waits import _clone
from tests.test_install_proxy_and_passkeys import INSTALL_SH, _functions
from tests.test_install_remote_url import _block
from tests.test_root_runs_service_user_commands_detached import MIGRATE, _assigned
from tests.test_update_recovers_inside_a_function import SMOKE_STEP, _line, _tree
from tests.test_update_stops_on_a_branch import APPLY_UPDATE
from tests.test_update_stops_on_a_branch import _block as _update_block

OWNER_BLOCK = "# AFTER THAT STEP ROOT'S GIT RUNS AS THE TREE'S OWNER (#2220)."
NOTE = (
    'if [ -t 1 ]; then o=out-terminal; else o=out-other; fi\n'
    'if [ -t 2 ]; then e=err-terminal; else e=err-other; fi\n'
    'echo "$o $e" >>"$NOTES"\n'
)
OFF = "out-other err-other"
BOUND = 30

pytestmark = pytest.mark.skipif(
    any(shutil.which(tool) is None for tool in ("git", "setsid", "timeout")),
    reason="needs git, setsid and timeout",
)


def _in_a_terminal(script: str, tmp_path: Path, runuser: str) -> tuple[int, list[str], str]:
    """Run `script` in bash on a pseudo-terminal of its own, with `runuser` (a shell body after the
    note) first on PATH; returns the exit status, the notes (the run's own first) and what the
    terminal showed."""
    shims = tmp_path / "shim-bin"
    shims.mkdir()
    (shims / "runuser").write_text("#!/bin/bash\n" + NOTE + runuser, encoding="utf-8")
    (shims / "runuser").chmod(0o755)
    notes = tmp_path / "notes"
    notes.write_text("", encoding="utf-8")
    env = {
        "PATH": f"{shims}:/usr/local/bin:/usr/bin:/bin",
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


RUN_AS_CALLER = '[ "$1" = -u ] && [ "$3" = -- ] || exit 2\nshift 3\nexec "$@"\n'


def test_the_installers_git_as_the_service_user_writes_its_errors_through_root(tmp_path: Path) -> None:
    checkout = _clone(tmp_path)
    script = (
        "set -uo pipefail\nSUDO=''\nGIT_CRED_DIR=''\n"
        'id() { if [[ "$*" == "-u balance" ]]; then echo 65534; return 0; fi; command id "$@"; }\n'
        + _block("git_dir_odd() {", "}")
        + _block("repo_git() {", "}")
        + f'repo_git "{checkout}" rev-parse HEAD >"$NOTES.head"\n'
        # A call that fails: git's complaint still reaches root, after the call, on stderr.
        + f'repo_git "{checkout}" rev-parse --verify no-such-ref-2736 2>"$NOTES.err" && exit 9\n'
        + "exit 0\n"
    )
    status, notes, shown = _in_a_terminal(script, tmp_path, RUN_AS_CALLER)

    assert status == 0, shown
    assert notes[:1] == ["out-terminal err-terminal"], (notes, shown)
    # Per call its two reads of the configuration (already off the terminal), then git itself.
    assert notes[1:] == [OFF] * 6, (notes, shown)
    assert re.fullmatch(r"[0-9a-f]{40}\n", (tmp_path / "notes.head").read_text(encoding="utf-8")), shown
    assert "fatal: Needed a single revision" in (tmp_path / "notes.err").read_text(encoding="utf-8"), shown


def test_the_updaters_commands_via_root_write_through_root_on_their_own_streams(tmp_path: Path) -> None:
    """Root's update past the hardening step: root asks, and the service user owns .git."""
    tree = _clone(tmp_path)
    script = (
        "set -Eeuo pipefail\nSERVICE_USER=balance\n"
        f'REPO_ROOT="{tree}"\n'
        'id() { if [ "$*" = "-u" ]; then echo 0; elif [ "$*" = "-u balance" ]; then command id -u; else command id "$@"; fi; }\n'
        + _block_of(APPLY_UPDATE, OWNER_BLOCK, "fi")
        + 'head="$("${AS_TREE_OWNER_VIA_ROOT[@]}" git -C "$REPO_ROOT" rev-parse HEAD)"\n'
        + '[[ "$head" =~ ^[0-9a-f]{40}$ ]] || exit 7\n'
        + '"${AS_TREE_OWNER_VIA_ROOT[@]}" sh -c "echo TO-OUT; echo TO-ERR >&2; exit 3" >"$NOTES.out" 2>"$NOTES.err" && exit 8\n'
        + '[ "$(cat "$NOTES.out")" = TO-OUT ] && [ "$(cat "$NOTES.err")" = TO-ERR ] || exit 6\n'
    )
    status, notes, shown = _in_a_terminal(script, tmp_path, RUN_AS_CALLER)

    assert status == 0, (status, shown)
    assert notes[:1] == ["out-terminal err-terminal"], (notes, shown)
    assert notes[1:] == [OFF] * 2, (notes, shown)


@pytest.mark.parametrize("failing", [1, 2])
def test_a_file_root_cannot_make_runs_no_command_of_the_owners(tmp_path: Path, failing: int) -> None:
    """Fail closed: without its two files of root's the helper runs nothing, rather than the command
    on root's terminal."""
    ran = tmp_path / "ran"
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    count = stubs / "count"
    count.write_text("0", encoding="utf-8")
    real = shutil.which("mktemp")
    (stubs / "mktemp").write_text(
        f'#!/bin/bash\nn=$(( $(cat "{count}") + 1 ))\necho "$n" > "{count}"\n'
        f'[ "$n" = {failing} ] && exit 1\nexec "{real}" "$@"\n',
        encoding="utf-8",
    )
    (stubs / "mktemp").chmod(0o755)
    script = (
        f'set -Eeuo pipefail\nSERVICE_USER=balance\nPATH="{stubs}:$PATH"\n'
        f'REPO_ROOT="{tmp_path}"\n'
        + _block_of(APPLY_UPDATE, OWNER_BLOCK, "fi")
        + f'if owner_output_via_root touch "{ran}"; then exit 9; fi\n'
    )
    status, _notes, shown = _in_a_terminal(script, tmp_path, RUN_AS_CALLER)

    assert status == 0, shown
    assert not ran.exists(), f"the command ran with mktemp failing on call {failing}"
    assert count.read_text(encoding="utf-8").strip() == str(failing), shown


def _block_of(script: Path, start_marker: str, end_line: str) -> str:
    lines = script.read_text(encoding="utf-8").splitlines()
    start = next(i for i, line in enumerate(lines) if start_marker in line)
    end = next(i for i in range(start + 1, len(lines)) if lines[i] == end_line)
    return "\n".join(lines[start : end + 1]) + "\n"


def test_every_git_the_updater_runs_as_the_tree_owner_goes_through_root() -> None:
    text = APPLY_UPDATE.read_text(encoding="utf-8")
    plain = re.findall(r'\$\{AS_TREE_OWNER\[@\]\+"\$\{AS_TREE_OWNER\[@\]\}"(?: env HOME="\$REPO_ROOT")?\}\s+(?:git|rm|bash \S*smoke_check|\S*tag_deployed_main)\b', text)
    assert plain == [], f"git, the smoke check or a removal as the tree's owner on root's terminal: {plain}"
    # The forward path's removals and smoke check (#2735) go through root too, and the rollback's
    # removals of the bundle and the landing page before it moves them back (#2738).
    assert len(re.findall(r'\$\{AS_TREE_OWNER_VIA_ROOT\[@\]\+"\$\{AS_TREE_OWNER_VIA_ROOT\[@\]\}"\}\s+rm\b', text)) == 6
    assert re.search(r'AS_TREE_OWNER_VIA_ROOT\[@\]\}" env HOME="\$REPO_ROOT"\} bash "\$REPO_ROOT/scripts/smoke_check\.sh"', text)
    via_root = re.findall(r'\$\{AS_TREE_OWNER_VIA_ROOT\[@\]\+"\$\{AS_TREE_OWNER_VIA_ROOT\[@\]\}"\}\s+git\b', text)
    # The rollback's rev-parse and reset, and the landing page's commit.
    assert len(via_root) >= 3, via_root


# ── The short commands (#2738) ───────────────────────────────────────────────────────────────────

REPO_ROOT = Path(__file__).resolve().parents[2]
RESTORE = REPO_ROOT / "scripts" / "restore_pre_update_snapshot.sh"
OFFSITE = REPO_ROOT / "scripts" / "backup_offsite.sh"
#: The runuser stand-in: the note, then the command it was given, then that command as the caller.
CALLS = 'c="${*:4}"\necho "$o $e ${c//$\'\\n\'/ }" >>"$NOTES.calls"\n' + RUN_AS_CALLER
#: Root, asking `id -u`; the service user's id is the caller's.
AS_ROOT = 'id() { if [ "$*" = "-u" ]; then echo 0; elif [ "$*" = "-u balance" ]; then command id -u; else command id "$@"; fi; }\n'


def _calls(tmp_path: Path) -> list[tuple[str, str]]:
    """Each command the runuser stand-in ran: (its note, the command)."""
    path = tmp_path / "notes.calls"
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    return [(" ".join(line.split()[:2]), " ".join(line.split()[2:])) for line in lines]


def _venv(backend: Path) -> None:
    (backend / ".venv" / "bin").mkdir(parents=True, exist_ok=True)
    python = backend / ".venv" / "bin" / "python"
    if not python.exists():
        python.symlink_to(sys.executable)


# ── The installer ───────────────────────────────────────────────────────────────────────────────


def test_the_installers_passkeys_read_writes_through_root(tmp_path: Path) -> None:
    backend = tmp_path / "backend"
    _venv(backend)
    (backend / ".env").write_text("SECRET_KEY=x\n", encoding="utf-8")
    (backend / "data").mkdir()
    with sqlite3.connect(backend / "data" / "balance.db") as db:
        db.execute("CREATE TABLE auth_webauthn_credentials (id INTEGER PRIMARY KEY)")
        db.executemany("INSERT INTO auth_webauthn_credentials (id) VALUES (?)", [(1,), (2,)])
    db.close()
    script = (
        f"set -uo pipefail\nSUDO=''\nBACKEND_DIR='{backend}'\n"
        + _functions(INSTALL_SH.read_text(encoding="utf-8"))
        # Straight to root's terminal, as a caller without its own redirect would leave it.
        + 'passkeys_on_record || exit 7\n'
    )
    status, notes, shown = _in_a_terminal(script, tmp_path, CALLS)

    assert status == 0, shown
    assert notes[:1] == ["out-terminal err-terminal"], (notes, shown)
    calls = _calls(tmp_path)
    assert len(calls) == 1 and calls[0][1].endswith(f"python - {backend}"), calls
    assert calls[0][0] == OFF, (calls, shown)
    assert shown.strip().splitlines()[-1] == "2", shown


def test_the_installers_pre_upgrade_copy_writes_through_root(tmp_path: Path) -> None:
    install_dir = tmp_path / "opt-balance"
    data = install_dir / "backend" / "data"
    data.mkdir(parents=True)
    with sqlite3.connect(data / "balance.db") as db:
        db.execute("CREATE TABLE ledger (entry TEXT)")
        db.execute("INSERT INTO ledger VALUES ('the ledger')")
    db.close()
    script = (
        'set -euo pipefail\nSUDO=""\nPRE_UPGRADE_KEEP=5\n'
        + _functions(INSTALL_SH.read_text(encoding="utf-8"))
        + _block("app_database() {", "}")
        # The service user owns backend/; root's run is not that user.
        + 'stat() { if [ "$1 $2" = "-c %U" ]; then echo balance; else command stat "$@"; fi; }\n'
        + f'snapshot_db_before_reset "{install_dir}"\n'
    )
    status, notes, shown = _in_a_terminal(script, tmp_path, CALLS)

    assert status == 0, shown
    assert notes[:1] == ["out-terminal err-terminal"], (notes, shown)
    calls = _calls(tmp_path)
    assert [command.split()[0] for _, command in calls] == ["mkdir", "python3"], calls
    assert {note for note, _ in calls} == {OFF}, (calls, shown)
    copies = list((data / "backups" / "pre-upgrade").glob("balance_*.db"))
    assert len(copies) == 1, shown
    assert "pre-upgrade DB snapshot: " in shown, shown


def test_the_installers_helper_shows_each_stream_on_its_own_after_the_call(tmp_path: Path) -> None:
    """What the command says still reaches root, after it ends: its output on stdout, its
    complaint on stderr, and its exit status."""
    script = (
        "set -uo pipefail\n"
        + _block("owner_output_via_root() {", "}")
        + 'owner_output_via_root sh -c "echo TO-OUT; echo TO-ERR >&2; exit 3" >"$NOTES.out" 2>"$NOTES.err" && exit 8\n'
        + '[ "$(cat "$NOTES.out")" = TO-OUT ] && [ "$(cat "$NOTES.err")" = TO-ERR ] || exit 6\n'
    )
    status, _notes, shown = _in_a_terminal(script, tmp_path, CALLS)

    assert status == 0, (status, shown)


# ── The updater ─────────────────────────────────────────────────────────────────────────────────


def _rollback_script(tmp_path: Path) -> tuple[str, Path]:
    """A legacy root update past its hardening step on the release route whose smoke check fails,
    as test_update_rollback_writes_as_the_tree_owner.py runs it, without the closed folders."""
    tree, before, _after = _tree(tmp_path, "the-new-version")
    (tree / "scripts").mkdir(exist_ok=True)
    for name, body in (("smoke_check.sh", "exit 1\n"), ("install_pdf_renderer_deps.sh",
                       'mkdir -p "$PLAYWRIGHT_BROWSERS_PATH/chromium-1" && touch "$PLAYWRIGHT_BROWSERS_PATH/chromium-1/chrome"\n')):
        (tree / "scripts" / name).write_text("#!/bin/bash\n" + body, encoding="utf-8")
        (tree / "scripts" / name).chmod(0o755)
    (tree / "backend" / "data" / "backups" / "pre-update").mkdir(parents=True)
    for kept in ("frontend/.next/standalone.before-update", "landing/dist.before-update"):
        (tree / kept).mkdir(parents=True)
        (tree / kept / "previous").write_text("the previous release\n", encoding="utf-8")
    for served in ("frontend/.next/standalone", "landing/dist"):
        (tree / served).mkdir(parents=True)
        (tree / served / "new").write_text("the new release\n", encoding="utf-8")
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    for tool in ("uv", "npm"):
        (stubs / tool).write_text("#!/bin/bash\nexit 0\n", encoding="utf-8")
        (stubs / tool).chmod(0o755)
    script = (
        f'PATH="{stubs}:$PATH"\n'
        + _line("set -")
        + _line("SERVICE_USER=")
        + f'REPO_ROOT="{tree}"\ncd "{tree}"\nPREV_COMMIT="{before}"\nSTAMP="20261011T000000Z"\n'
        + 'UPDATE_STATUS_FILE="$REPO_ROOT/backend/data/update_status.json"\nCURRENT_STAGE="harden"\n'
        + "FRONTEND_BUILT_FORWARD=1\nFRONTEND_ROUTE=release\nLANDING_ROUTE=release\n"
        + 'PREBUILT_ROLLBACK_DIR="$REPO_ROOT/frontend/.next/standalone.before-update"\n'
        + 'LANDING_ROLLBACK_DIR="$REPO_ROOT/landing/dist.before-update"\n'
        + 'PRE_UPDATE_DIR="$REPO_ROOT/backend/data/backups/pre-update"\nRESTORE_POINT="$PRE_UPDATE_DIR/copy.db"\n'
        + 'DB_PATH="$REPO_ROOT/backend/data/balance.db"\n'
        + 'restart_services() { echo "RESTARTED"; }\nrestore_units() { :; }\n'
        + _update_block("json_escape() {", "}")
        + _update_block("write_status() {", "}")
        + _update_block("step_done() {", "}")
        + _update_block("update_step() {", "}")
        + _update_block("ensure_playwright_browser() {", "}")
        + _update_block("recover_to_previous() {", "}")
        + _update_block("on_error() {", "}")
        + _line("trap 'on_error")
        + AS_ROOT
        + _block_of(APPLY_UPDATE, OWNER_BLOCK, "fi")
        + _update_block(SMOKE_STEP, "fi")
    )
    return script, tree


def test_the_updaters_status_record_and_put_back_write_through_root(tmp_path: Path) -> None:
    script, tree = _rollback_script(tmp_path)
    status, notes, shown = _in_a_terminal(script, tmp_path, CALLS)

    assert status == 1 and "RESTARTED" in shown, (status, shown)
    assert notes[:1] == ["out-terminal err-terminal"], (notes, shown)
    calls = _calls(tmp_path)
    short = [(note, command) for note, command in calls if command.split()[0] in ("bash", "rm", "mv")]
    # Two status writes or more, the record, and per bundle its removal and its move back.
    assert sum(command.startswith("bash -c") for _, command in short) >= 3, calls
    assert sum("last-failed-update" in command for _, command in short) == 1, calls
    assert [command.split()[0] for _, command in short if command.split()[0] in ("rm", "mv")] == ["rm", "mv", "rm", "mv"], calls
    assert [call for call in short if call[0] != OFF] == [], calls
    status_file = (tree / "backend" / "data" / "update_status.json").read_text(encoding="utf-8")
    assert '"stage":"rolled-back"' in status_file and '"status":"failed"' in status_file, status_file
    record = (tree / "backend" / "data" / "backups" / "pre-update" / "last-failed-update").read_text(encoding="utf-8")
    assert record.splitlines()[0] == str(tree / "backend" / "data" / "backups" / "pre-update" / "copy.db")
    assert (tree / "frontend" / ".next" / "standalone" / "previous").is_file(), shown
    assert (tree / "landing" / "dist" / "previous").is_file(), shown


def test_only_the_builds_run_as_the_tree_owner_on_roots_terminal() -> None:
    """A scan of every plain owner prefix left: what follows it is a build (`uv`, `npm`, the PDF
    browser's helper, which takes the prefix as its arguments), and the database owner's count goes
    through root too."""
    text = APPLY_UPDATE.read_text(encoding="utf-8")
    after = re.findall(r'\$\{(?:as_owner|AS_TREE_OWNER)\[@\]\+"\$\{(?:as_owner|AS_TREE_OWNER)\[@\]\}"\}\s*(\S+)', text)
    assert after, "the scan finds no owner prefix"
    assert set(after) <= {"uv", "npm", "||"}, after
    assert "ensure_playwright_browser ${as_owner[@]+\"${as_owner[@]}\"} ||" in text
    assert 'as_db_owner=(owner_output_via_root setsid -w runuser -u "$db_owner" --)' in text


# ── The restore and the off-site copy ───────────────────────────────────────────────────────────

AS_OWNER_CALL = (
    # Straight to root's terminal first, then each stream to a file of the caller's.
    'as_owner sh -c "echo TO-OUT; echo TO-ERR >&2; exit 3" && exit 8\n'
    'as_owner sh -c "echo TO-OUT; echo TO-ERR >&2; exit 3" >"$NOTES.out" 2>"$NOTES.err" && exit 8\n'
    '[ "$(cat "$NOTES.out")" = TO-OUT ] && [ "$(cat "$NOTES.err")" = TO-ERR ] || exit 6\n'
)


def _as_owner_script(script: Path, tmp_path: Path) -> str:
    """The script's `as_owner`, as root, over a tree `stat` says the service user owns."""
    return (
        f'set -euo pipefail\nROOT_DIR="{tmp_path}"\nowner=balance:balance\n'
        + 'id() { if [ "$*" = "-u" ]; then echo 0; else command id "$@"; fi; }\n'
        + 'stat() { echo balance; }\n'
        + _block_of(script, "as_owner() {", "}")
    )


@pytest.mark.parametrize("script", [RESTORE, OFFSITE], ids=["restore", "offsite"])
def test_the_restore_and_offsite_copies_write_through_root(tmp_path: Path, script: Path) -> None:
    status, notes, shown = _in_a_terminal(_as_owner_script(script, tmp_path) + AS_OWNER_CALL, tmp_path, CALLS)

    assert status == 0, (status, shown)
    assert notes[:1] == ["out-terminal err-terminal"], (notes, shown)
    command = "env -i PATH=/usr/bin:/bin LANG=C.UTF-8 sh -c echo TO-OUT; echo TO-ERR >&2; exit 3"
    assert _calls(tmp_path) == [(OFF, command)] * 2, (_calls(tmp_path), shown)
    assert "TO-OUT" in shown and "TO-ERR" in shown, shown


@pytest.mark.parametrize("failing", [1, 2])
@pytest.mark.parametrize("script", [RESTORE, OFFSITE], ids=["restore", "offsite"])
def test_a_file_root_cannot_make_runs_no_copy_of_the_owners(tmp_path: Path, script: Path, failing: int) -> None:
    """Fail closed: without its two files of root's `as_owner` runs nothing, rather than the command
    on root's terminal."""
    ran = tmp_path / "ran"
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    count = stubs / "count"
    count.write_text("0", encoding="utf-8")
    real = shutil.which("mktemp")
    (stubs / "mktemp").write_text(
        f'#!/bin/bash\nn=$(( $(cat "{count}") + 1 ))\necho "$n" > "{count}"\n'
        f'[ "$n" = {failing} ] && exit 1\nexec "{real}" "$@"\n',
        encoding="utf-8",
    )
    (stubs / "mktemp").chmod(0o755)
    body = f'PATH="{stubs}:$PATH"\n' + _as_owner_script(script, tmp_path) + f'if as_owner touch "{ran}"; then exit 9; fi\n'
    status, _notes, shown = _in_a_terminal(body, tmp_path, CALLS)

    assert status == 0, shown
    assert not ran.exists(), f"the command ran with mktemp failing on call {failing}"
    assert _calls(tmp_path) == [], shown
    assert count.read_text(encoding="utf-8").strip() == str(failing), shown


def test_the_offsite_status_stamp_writes_nothing_to_roots_terminal(tmp_path: Path) -> None:
    stamp = tmp_path / "backend" / "data" / "backups" / ".offsite_last_run.json"
    body = (
        f'set -euo pipefail\nROOT_DIR="{tmp_path}"\nSTAMP="{stamp}"\n'
        + 'id() { if [ "$*" = "-u" ]; then echo 0; else command id "$@"; fi; }\n'
        + 'stat() { echo balance; }\n'
        + _block_of(OFFSITE, "stamp_run() {", "}")
        + "stamp_run ok balance_1.db\n"
    )
    status, notes, shown = _in_a_terminal(body, tmp_path, CALLS)

    assert status == 0, (status, shown)
    assert notes[:1] == ["out-terminal err-terminal"], (notes, shown)
    calls = _calls(tmp_path)
    assert len(calls) == 1 and calls[0][1].startswith("env -i ") and calls[0][0] == OFF, (calls, shown)
    assert '"status": "ok"' in stamp.read_text(encoding="utf-8")


# ── Step 4's short commands and the hardening step's (#2744) ────────────────────────────────────

#: The uv stand-in: a line on each stream, so what reaches root after the call can be read.
UV = '#!/bin/bash\necho "UV-OUT $*"\necho "UV-ERR $*" >&2\n'
STEP_4_SHORT = [
    "uv run python -m scripts.rotate_secret --auto",
    "uv run python -m scripts.backup_copy seal",
    "uv run python -m scripts.heal_env_defaults --auto",
    "uv run alembic upgrade head",
    "rm -f data/backups/pre-update/last-failed-update data/update_status.json",
    "uv run python -m scripts.init_db",
    "env RESETCAT_YES=1 uv run python -m scripts.reset_categorisation",
]


def _install_function(name: str) -> str:
    """A function of install.sh, verbatim; "" for an installer without it, which then fails on what
    the test asserts."""
    return _block(f"{name}() {{", "}") if f"\n{name}() {{\n" in INSTALL_SH.read_text(encoding="utf-8") else ""


def _step_4_after_the_sync() -> str:
    """Step 4 from the key heal to the end of the optional categorisation reset, as written."""
    lines = INSTALL_SH.read_text(encoding="utf-8").splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith('log_step "Heal a placeholder SECRET_KEY'))
    reset = next(i for i in range(start, len(lines)) if "scripts.reset_categorisation" in lines[i])
    end = next(i for i in range(reset, len(lines)) if lines[i] == "fi")
    return "\n".join(lines[start : end + 1]) + "\n"


def _step_4_script(backend: Path, stubs: Path) -> str:
    """Step 4 as the service user (BACKEND_AS as install.sh sets it), its helpers as written."""
    return (
        f"set -euo pipefail\nSUDO=''\nBACKEND_DIR='{backend}'\nUV_PYTHON='>=3.11,<3.15'\n"
        f'PATH="{stubs}:$PATH"\nBALANCE_RESETCAT=1\nlog_step() {{ :; }}\n'
        + _assigned(INSTALL_SH, "BACKEND_AS")
        + _install_function("owner_output_via_root")
        + _install_function("backend_run")
        + _install_function("backend_build")
    )


def test_step_4s_short_commands_as_the_service_user_write_through_root(tmp_path: Path) -> None:
    """The key heal, the seal, the .env heal, the migrations, the removal of the failed update's
    record, the database's init and the categorisation reset: each off root's terminal, what it
    said shown after it; `uv sync` alone keeps root's terminal for its live output."""
    backend = tmp_path / "backend"
    (backend / "data" / "backups" / "pre-update").mkdir(parents=True)
    record = backend / "data" / "backups" / "pre-update" / "last-failed-update"
    record.write_text("x\n", encoding="utf-8")
    (backend / "data" / "update_status.json").write_text("{}\n", encoding="utf-8")
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    (stubs / "uv").write_text(UV, encoding="utf-8")
    (stubs / "uv").chmod(0o755)
    sync = re.findall(r"^backend_\w+ uv sync --frozen$", INSTALL_SH.read_text(encoding="utf-8"), re.M)
    assert len(sync) == 1, sync
    script = _step_4_script(backend, stubs) + sync[0] + "\n" + _step_4_after_the_sync()
    status, notes, shown = _in_a_terminal(script, tmp_path, CALLS)

    assert status == 0, shown
    assert notes[:1] == ["out-terminal err-terminal"], (notes, shown)
    calls = _calls(tmp_path)
    assert len(calls) == 1 + len(STEP_4_SHORT), (calls, shown)
    assert calls[0][0] == "out-terminal err-terminal" and calls[0][1].endswith(" uv sync --frozen"), calls
    for (note, command), expected in zip(calls[1:], STEP_4_SHORT, strict=True):
        assert expected in command, (command, expected)
        assert note == OFF, (command, note, shown)
    assert "UV-OUT run alembic upgrade head" in shown and "UV-ERR run python -m scripts.init_db" in shown, shown
    assert not record.exists() and not (backend / "data" / "update_status.json").exists(), shown


@pytest.mark.parametrize("failing", [1, 2])
def test_a_file_root_cannot_make_runs_no_command_of_step_4s(tmp_path: Path, failing: int) -> None:
    """Fail closed: without its two files of root's backend_run runs nothing as the service user,
    rather than the command on root's terminal."""
    ran = tmp_path / "ran"
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    count = stubs / "count"
    count.write_text("0", encoding="utf-8")
    real = shutil.which("mktemp")
    (stubs / "mktemp").write_text(
        f'#!/bin/bash\nn=$(( $(cat "{count}") + 1 ))\necho "$n" > "{count}"\n'
        f'[ "$n" = {failing} ] && exit 1\nexec "{real}" "$@"\n',
        encoding="utf-8",
    )
    (stubs / "mktemp").chmod(0o755)
    (tmp_path / "backend").mkdir()
    script = _step_4_script(tmp_path / "backend", stubs) + f'if backend_run touch "{ran}"; then exit 9; fi\n'
    status, _notes, shown = _in_a_terminal(script, tmp_path, CALLS)

    assert status == 0, shown
    assert not ran.exists(), f"the command ran with mktemp failing on call {failing}"
    assert _calls(tmp_path) == [], shown
    assert count.read_text(encoding="utf-8").strip() == str(failing), shown


def _hardening(app: Path) -> str:
    """The hardening step's as_service, as root (runroot runs the command itself) with a chown that
    gives nothing away."""
    hardlinks = app.parent / "protected_hardlinks"
    hardlinks.write_text("1\n", encoding="utf-8")
    return (
        f'set -euo pipefail\nAPP_DIR="{app}"\nSERVICE_USER=balance\nSERVICE_GROUP=balance\n'
        f'PROTECTED_HARDLINKS="{hardlinks}"\n'
        'log() { echo "[harden] $*"; }\nrunroot() { "$@"; }\nchown() { :; }\n'
        + _block_of(MIGRATE, "as_service() {", "}")
    )


def test_the_hardening_steps_short_commands_write_through_root(tmp_path: Path) -> None:
    """The uv check and every find and chmod of do_chown: each off root's terminal, every mode
    still set."""
    app = tmp_path / "app"
    for folder in ("backend/data/certs", "backend/.env-backups"):
        (app / folder).mkdir(parents=True)
    for name in ("backend/data/balance.db", "backend/.env", "backend/.env-backups/env.1", "backend/data/certs/k.pem"):
        (app / name).write_text("x\n", encoding="utf-8")
        (app / name).chmod(0o644)
    uv = tmp_path / "uv"
    uv.write_text("#!/bin/sh\n", encoding="utf-8")
    uv.chmod(0o755)
    script = (
        _hardening(app)
        + _block_of(MIGRATE, "do_chown() {", "}")
        + f'uv_bin="{uv}"\n'
        + _block_of(MIGRATE, '  if ! as_service test -x "$uv_bin"; then', "  fi")
        + "do_chown\n"
        # What the command says still reaches root, after it ends, on its own stream.
        + 'as_service sh -c "echo TO-OUT; echo TO-ERR >&2; exit 3" >"$NOTES.out" 2>"$NOTES.err" && exit 8\n'
        + '[ "$(cat "$NOTES.out")" = TO-OUT ] && [ "$(cat "$NOTES.err")" = TO-ERR ] || exit 6\n'
    )
    status, notes, shown = _in_a_terminal(script, tmp_path, CALLS)

    assert status == 0, (status, shown)
    assert notes[:1] == ["out-terminal err-terminal"], (notes, shown)
    calls = _calls(tmp_path)
    assert [command.split()[0] for _, command in calls] == ["test", "find", "find", "chmod", "chmod", "find", "chmod", "sh"], calls
    assert {note for note, _ in calls} == {OFF}, (calls, shown)
    assert (app / "backend" / "data").stat().st_mode & 0o777 == 0o700
    for name in ("backend/data/balance.db", "backend/.env", "backend/.env-backups/env.1", "backend/data/certs/k.pem"):
        assert (app / name).stat().st_mode & 0o777 == 0o600, name


@pytest.mark.parametrize("failing", [1, 2])
def test_a_file_root_cannot_make_runs_no_command_of_the_hardening_steps(tmp_path: Path, failing: int) -> None:
    """Fail closed: without its two files of root's as_service runs nothing, rather than the command
    on root's terminal."""
    ran = tmp_path / "ran"
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    count = stubs / "count"
    count.write_text("0", encoding="utf-8")
    real = shutil.which("mktemp")
    (stubs / "mktemp").write_text(
        f'#!/bin/bash\nn=$(( $(cat "{count}") + 1 ))\necho "$n" > "{count}"\n'
        f'[ "$n" = {failing} ] && exit 1\nexec "{real}" "$@"\n',
        encoding="utf-8",
    )
    (stubs / "mktemp").chmod(0o755)
    script = f'PATH="{stubs}:$PATH"\n' + _hardening(tmp_path / "app") + f'if as_service touch "{ran}"; then exit 9; fi\n'
    status, _notes, shown = _in_a_terminal(script, tmp_path, CALLS)

    assert status == 0, shown
    assert not ran.exists(), f"the command ran with mktemp failing on call {failing}"
    assert _calls(tmp_path) == [], shown
    assert count.read_text(encoding="utf-8").strip() == str(failing), shown


def test_only_the_builds_keep_roots_terminal_in_step_4_and_the_hardening_step() -> None:
    """A scan of the two live prefixes: step 4's backend_build runs `uv sync` alone, and the
    hardening step's as_service_live the venv's two uv builds alone."""
    install = INSTALL_SH.read_text(encoding="utf-8")
    builds = [call for call in re.findall(r"^\s*backend_build (.*)$", install, re.M) if call != '"$@"']
    assert builds == ["uv sync --frozen"], builds
    assert re.findall(r"^\s*backend_run (?:env RESETCAT_YES=1 )?uv sync\b", install, re.M) == []
    migrate = MIGRATE.read_text(encoding="utf-8")
    live = re.findall(r"^\s*as_service_live (.*)$", migrate, re.M)
    assert len(live) == 2 and all(re.match(r'"\$\{uv_env\[@\]\}" "\$VENV_UV" (venv|sync) ', call) for call in live), live
    assert re.findall(r'^\s*as_service "\$\{uv_env', migrate, re.M) == []


# ── Fd 3 and 4 (#2744) ──────────────────────────────────────────────────────────────────────────

#: The runuser stand-in: whether fd 3 and 4 reached it, then the command as the caller.
FDS = (
    '{ : >&3; } 2>/dev/null && f3=fd3-open || f3=fd3-closed\n'
    '{ : >&4; } 2>/dev/null && f4=fd4-open || f4=fd4-closed\n'
    'echo "$f3 $f4" >>"$NOTES.fds"\n' + RUN_AS_CALLER
)
#: What the installer's ui_init and the updater's progress display do before any step runs.
ROOTS_TERMINAL_ON_3_AND_4 = "exec 3>&1 4>&2\n"


def _route(route: str, tmp_path: Path) -> str:
    if route == "install-backend-run":
        (tmp_path / "backend").mkdir()
        (tmp_path / "stubs").mkdir()
        return _step_4_script(tmp_path / "backend", tmp_path / "stubs") + ROOTS_TERMINAL_ON_3_AND_4 + "backend_run true\n"
    if route == "install-repo-git":
        checkout = _clone(tmp_path)
        return (
            "set -uo pipefail\nSUDO=''\nGIT_CRED_DIR=''\n"
            'id() { if [[ "$*" == "-u balance" ]]; then echo 65534; return 0; fi; command id "$@"; }\n'
            + _block("git_dir_odd() {", "}")
            + _block("repo_git() {", "}")
            + ROOTS_TERMINAL_ON_3_AND_4
            + f'repo_git "{checkout}" rev-parse HEAD >/dev/null || exit 7\n'
        )
    if route == "hardening-as-service":
        return _hardening(tmp_path / "app") + ROOTS_TERMINAL_ON_3_AND_4 + "as_service true\n"
    if route == "updater-via-root":
        tree = _clone(tmp_path)
        return (
            f'set -Eeuo pipefail\nSERVICE_USER=balance\nREPO_ROOT="{tree}"\n'
            + AS_ROOT
            + _block_of(APPLY_UPDATE, OWNER_BLOCK, "fi")
            + ROOTS_TERMINAL_ON_3_AND_4
            + '"${AS_TREE_OWNER_VIA_ROOT[@]}" true\n'
        )
    if route == "offsite-stamp":
        return (
            f'set -euo pipefail\nROOT_DIR="{tmp_path}"\nSTAMP="{tmp_path / "backend" / "data" / "backups" / ".offsite_last_run.json"}"\n'
            + 'id() { if [ "$*" = "-u" ]; then echo 0; else command id "$@"; fi; }\n'
            + 'stat() { echo balance; }\n'
            + _block_of(OFFSITE, "stamp_run() {", "}")
            + ROOTS_TERMINAL_ON_3_AND_4
            + "stamp_run ok balance_1.db\n"
        )
    script = RESTORE if route == "restore-as-owner" else OFFSITE
    return _as_owner_script(script, tmp_path) + ROOTS_TERMINAL_ON_3_AND_4 + "as_owner true\n"


@pytest.mark.parametrize(
    "route",
    [
        "install-backend-run",
        "install-repo-git",
        "hardening-as-service",
        "updater-via-root",
        "restore-as-owner",
        "offsite-as-owner",
        "offsite-stamp",
    ],
)
def test_no_command_through_root_holds_roots_terminal_on_fd_3_or_4(tmp_path: Path, route: str) -> None:
    """The installer's ui_init keeps root's terminal on fd 3 and 4, open for reading and writing, and
    so does the updater's progress display; a command through root gets neither."""
    status, notes, shown = _in_a_terminal(_route(route, tmp_path), tmp_path, FDS)

    assert status == 0, (status, shown)
    assert notes[:1] == ["out-terminal err-terminal"], (notes, shown)
    fds = (tmp_path / "notes.fds").read_text(encoding="utf-8").splitlines()
    assert fds and set(fds) == {"fd3-closed fd4-closed"}, (fds, shown)


#: The runuser stand-in: whether fd 3 and 4 reached it and the command it was given, then that command.
FD_CALLS = (
    '{ : >&3; } 2>/dev/null && f3=fd3-open || f3=fd3-closed\n'
    '{ : >&4; } 2>/dev/null && f4=fd4-open || f4=fd4-closed\n'
    'c="${*:4}"\necho "$f3 $f4 ${c//$\'\\n\'/ }" >>"$NOTES.fdcalls"\n' + RUN_AS_CALLER
)


def _fd_calls(tmp_path: Path) -> list[tuple[str, str]]:
    path = tmp_path / "notes.fdcalls"
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    return [(" ".join(line.split()[:2]), " ".join(line.split()[2:])) for line in lines]


def test_the_rollbacks_short_commands_get_no_fd_3_or_4(tmp_path: Path) -> None:
    """The updater's rollback after a failed smoke check, its progress display holding root's terminal
    on fd 3 and 4: only the builds (`uv sync`, and the PDF browser's helper with its check of the
    browser, which takes the owner prefix as its arguments) get them; the git, the status writes, the
    put-back, the database's revision read and the record do not."""
    script, _tree_path = _rollback_script(tmp_path)
    status, _notes, shown = _in_a_terminal(ROOTS_TERMINAL_ON_3_AND_4 + script, tmp_path, FD_CALLS)

    assert status == 1 and "RESTARTED" in shown, (status, shown)
    calls = _fd_calls(tmp_path)
    builds = [command for _, command in calls if re.search(r" uv sync |/install_pdf_renderer_deps\.sh| node -e ", command)]
    short = [(fds, command) for fds, command in calls if command not in builds]
    assert len(builds) == 3 and any(" uv run python -c import sqlite3" in command for _, command in short), calls
    assert {fds for fds, _ in short} == {"fd3-closed fd4-closed"}, calls


def test_a_trap_of_the_installers_keeps_fd_3_and_4_while_a_command_runs_through_root(tmp_path: Path) -> None:
    """The close is the command's alone: a signal that reaches the installer during step 4 runs its
    trap, whose error box and cursor go to fd 3, with fd 3 and 4 still root's terminal."""
    (tmp_path / "backend").mkdir()
    (tmp_path / "stubs").mkdir()
    script = (
        _step_4_script(tmp_path / "backend", tmp_path / "stubs")
        + ROOTS_TERMINAL_ON_3_AND_4
        + "trap 'echo TRAPPED-ON-3 >&3' USR1\n"
        + 'backend_run sh -c \'kill -USR1 "$1"\' sh "$$"\n'
    )
    status, _notes, shown = _in_a_terminal(script, tmp_path, FD_CALLS)

    assert status == 0, (status, shown)
    assert [fds for fds, _ in _fd_calls(tmp_path)] == ["fd3-closed fd4-closed"], (_fd_calls(tmp_path), shown)
    assert "TRAPPED-ON-3" in shown, shown
