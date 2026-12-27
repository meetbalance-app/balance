"""#2084 — a spinner and the elapsed time during every long step of an install and an update.

The owner's wish of 5 October 2026: nobody should think a step hangs. Four gaps, each tested here
against the real code. install.sh put step 5's four long jobs (the dashboard's packages, the PDF
renderer, the landing page, the dashboard build) under one line, and without a terminal (a pipe, CI,
TERM=dumb) printed nothing between a step's begin and its end. scripts/apply_update.sh, which the
in-app button starts, printed a heading per step and nothing else: no time, no spinner, no sign of
life during a build of minutes.

install.sh runs here as in test_installer_screen.py (installer_screen_harness.py: the real `main`,
the screen and the log, stand-ins for the steps, or the real step 5 with its commands stubbed).
apply_update.sh runs as its other tests run it: its own blocks, cut out by their fences, in a
sandbox tree that holds a copy of install.sh, because the update reads its spinner from there.
The heartbeat's half minute is set to one second in the copy under test, so a step of a few
seconds outlasts two heartbeats.
"""

from __future__ import annotations

import http.server
import json
import os
import pty
import re
import select
import signal
import subprocess
import tempfile
import threading
import time
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests import installer_screen_harness as h
from tests.test_update_stops_on_a_branch import APPLY_UPDATE, _block

INSTALL_TEXT = h.INSTALL_SH.read_text(encoding="utf-8")
UPDATE_TEXT = APPLY_UPDATE.read_text(encoding="utf-8")
EVERY = "PROGRESS_BEAT_EVERY=30"
PROGRESS_SECTION = "# PROGRESS ON SCREEN (#2084)."
JOBS = ["Dashboard packages", "PDF renderer", "Landing page", "Dashboard build"]
BRAILLE = set("⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏")
INSTALL_BEAT = re.compile(r"^\[5/6\] Building the dashboard … still running \((\d+)s\)$", re.M)
UPDATE_BEAT = re.compile(r"^\[update\] Building frontend… still running \((\d+)s\)$", re.M)


@pytest.fixture
def tmp() -> Iterator[Path]:
    """A short directory, as test_installer_screen.py uses: the log's path as long as the real one."""
    with tempfile.TemporaryDirectory(prefix="b", dir="/tmp") as d:
        yield Path(d)


def _rising(times: list[str]) -> bool:
    seconds = [int(t) for t in times]
    return all(a < b for a, b in zip(seconds, seconds[1:], strict=False))


# ── install.sh: a heartbeat without a terminal ────────────────────────────────────────────────────


@pytest.mark.parametrize("tty", [False, True], ids=["pipe", "term-dumb"])
def test_install_without_a_terminal_says_every_beat_that_the_step_still_runs(tmp: Path, tty: bool) -> None:
    """A stand-in step 5 of four and a half seconds, a heartbeat every second: on the screen and in
    the log, at least two lines, the time rising. TERM=dumb in a terminal is the same line form."""
    steps = h.STEPS_INSTALL + '\nstep_build() { echo "> next build"; sleep 4.5; }\n'
    script, env = h.prepare(tmp, steps, script_text=INSTALL_TEXT.replace(EVERY, "PROGRESS_BEAT_EVERY=1"))
    if tty:
        env["TERM"] = "dumb"
        code, out = h.run_pty(script, env, rows=40)
    else:
        code, out = h.run_pipe(script, env)
    assert code == 0, out
    on_screen = INSTALL_BEAT.findall(out.replace("\r", ""))
    assert len(on_screen) >= 2 and _rising(on_screen), out
    in_log = INSTALL_BEAT.findall(h.Run(0, "", tmp / "log", tmp).log)
    assert len(in_log) >= 2 and _rising(in_log), "the heartbeat is in the log too"
    assert "\x1b" not in out
    # A slow box beats in an earlier step too, so the beat looked for is the first one after step 5 began.
    begin = out.index("[5/6] Building the dashboard ...")
    assert begin < out.index("still running", begin) < out.index(
        "[5/6] Building the dashboard: done"), "between the step's begin and its end"


def test_install_in_a_terminal_draws_no_heartbeat_line(tmp: Path) -> None:
    """Where the board is redrawn in place, the spinner carries the time and no line is added."""
    steps = h.STEPS_INSTALL + '\nstep_build() { sleep 2.5; }\n'
    script, env = h.prepare(tmp, steps, script_text=INSTALL_TEXT.replace(EVERY, "PROGRESS_BEAT_EVERY=1"))
    code, out = h.run_pty(script, env, rows=40)
    assert code == 0, out
    assert "still running" not in out


# ── install.sh: step 5's four jobs, each a line of its own ────────────────────────────────────────


def _real_step_5(tmp: Path) -> tuple[Path, dict[str, str]]:
    """The installer with its real step 5: npm, the PDF renderer's script and Scalar's are stubs that
    take a moment, in a tree of the directories the step changes into."""
    steps = h.STEPS_INSTALL.replace("step_build() {", "step_build_stand_in() {")
    script, env = h.prepare(tmp, steps)
    # The landing is a job only where the app serves it (#2085).
    with (tmp / "backend" / ".env").open("a", encoding="utf-8") as env_file:
        env_file.write("LANDING_PAGE=true\n")
    for folder in ("frontend", "landing", "scripts", "backend/scripts"):
        (tmp / folder).mkdir(parents=True, exist_ok=True)
    (tmp / "frontend" / ".env.local.example").write_text("NEXT_PUBLIC_API_URL=\n", encoding="utf-8")
    for stub in (tmp / "scripts" / "install_pdf_renderer_deps.sh", tmp / "backend" / "scripts" / "install_scalar_assets.sh"):
        stub.write_text('sleep 0.5\necho "stub $0"\n', encoding="utf-8")
    npm = tmp / "stubs" / "npm"
    npm.write_text('#!/bin/bash\nsleep 0.5\necho "npm $*"\n', encoding="utf-8")
    npm.chmod(0o755)
    return script, env


def test_step_5_shows_its_four_jobs_as_four_lines_in_a_terminal(tmp: Path) -> None:
    script, env = _real_step_5(tmp)
    code, out = h.run_pty(script, env, rows=40)
    screen = h.Screen(40, 80)
    screen.feed(out)
    rows = screen.text()
    assert code == 0, "\n".join(rows)
    step = next(i for i, row in enumerate(rows) if "✓  Building the dashboard" in row)
    lines = [next((row for row in rows[step + 1 : step + 6] if f"✓  {job}" in row), "") for job in JOBS]
    assert all(re.fullmatch(rf"\s+✓  {re.escape(job)}\s+\d+s", line) for job, line in zip(JOBS, lines, strict=True)), rows
    assert rows.index(lines[0]) < rows.index(lines[1]) < rows.index(lines[2]) < rows.index(lines[3])
    assert "Securing and starting Balance" in rows[step + 5], "the four lines sit between step 5 and step 6"
    indent = rows[step].index("✓") + 3
    assert any(indent in screen.glyph_columns.get(ch, set()) for ch in BRAILLE), "a job's own spinner turned"
    assert screen.wraps == 0


@pytest.mark.parametrize("prebuilt", [False, True], ids=["source", "prebuilt"])
def test_step_5_names_each_job_as_it_ends_without_a_terminal(tmp: Path, prebuilt: bool) -> None:
    """The prebuilt route has no packages and no build: its bundle is the first of three jobs."""
    script, env = _real_step_5(tmp)
    jobs = JOBS
    if prebuilt:
        (tmp / "scripts" / "install_prebuilt_bundle.sh").write_text('echo "bundle $*"\n', encoding="utf-8")
        env["BALANCE_PREBUILT_FRONTEND"] = "0.3.1"
        jobs = ["Prebuilt dashboard", "PDF renderer", "Landing page"]
    code, out = h.run_pipe(script, env)
    assert code == 0, out
    ends = re.findall(r"^ {6}(.+): done \(\d+s\)$", out, re.M)
    assert ends == jobs, out
    assert out.index("[5/6] Building the dashboard ...") < out.index(f"{jobs[0]}: done")
    assert out.index(f"{jobs[-1]}: done") < out.index("[5/6] Building the dashboard: done")


def test_a_job_that_stops_is_named_with_the_step(tmp: Path) -> None:
    """The landing build fails: on the board its line gets the cross, in the line form a line of its
    own, and the jobs after it never start."""
    script, env = _real_step_5(tmp)
    (tmp / "stubs" / "npm").write_text('#!/bin/bash\n[[ "$PWD" == */landing ]] && exit 2\necho "npm $*"\n', encoding="utf-8")
    code, out = h.run_pipe(script, env)
    assert code == 2, out
    assert re.search(r"^ {6}Landing page: stopped \(\d+s\)$", out, re.M), out
    assert "Dashboard build:" not in out
    code, out = h.run_pty(script, env, rows=40)
    screen = h.Screen(40, 80)
    screen.feed(out)
    rows = screen.text()
    assert any(re.fullmatch(r"\s+✗  Landing page\s+\d+s", row) for row in rows), rows
    assert any(re.fullmatch(r"\s+·  Dashboard build", row) for row in rows), rows


# ── apply_update.sh: a begin and an end line, a heartbeat, the spinner of install.sh ─────────────


def _update_tree(tmp: Path) -> Path:
    tree = tmp / "install"
    (tree / "backend" / "data").mkdir(parents=True)
    (tree / "install.sh").write_text(INSTALL_TEXT.replace(EVERY, "PROGRESS_BEAT_EVERY=1"), encoding="utf-8")
    return tree


def _line(prefix: str) -> str:
    return next(line for line in UPDATE_TEXT.splitlines() if line.startswith(prefix)) + "\n"


def _update_script(tree: Path, steps: str) -> Path:
    """apply_update.sh's own `set` line, status writer, progress section and EXIT trap, then `steps`."""
    assert PROGRESS_SECTION in UPDATE_TEXT, "apply_update.sh has no progress section"
    script = (
        _line("set -")
        + f'REPO_ROOT="{tree}"\n'
        + f'cd "{tree}"\n'
        + 'PREV_COMMIT="abc"\nSTAMP="20261006T000000Z"\n'
        + 'UPDATE_STATUS_FILE="$REPO_ROOT/backend/data/update_status.json"\nCURRENT_STAGE="starting"\n'
        + _block("json_escape() {", "}")
        + _block("write_status() {", "}")
        + _block(PROGRESS_SECTION, "fi")
        + 'PREV_UNIT_DIR="$(mktemp -d)"\n'
        + _line("trap '")
        + steps
    )
    # Not under the updater's own name: the suite refuses to start a process that names it.
    path = tree.parent / "updater-under-test.sh"
    path.write_text(script, encoding="utf-8")
    return path


LONG_STEP = (
    'update_step "Building frontend" frontend_build\n'
    "sleep 4.5\n"
    'update_step "Restarting services" restart\n'
    "step_done\n"
)


def test_update_without_a_terminal_names_each_step_with_its_time_and_beats_while_it_runs(tmp: Path) -> None:
    """The button's run: its output goes to the journal, never a terminal."""
    tree = _update_tree(tmp)
    proc = subprocess.run(["bash", str(_update_script(tree, LONG_STEP))], cwd=tree, capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    out = proc.stdout
    beats = UPDATE_BEAT.findall(out)
    assert len(beats) >= 2 and _rising(beats), out
    took = re.search(r"^\[update\] Building frontend: done \((\d+)s\)$", out, re.M)
    assert took and int(took.group(1)) >= 4, out
    assert re.search(r"^\[update\] Restarting services: done \(\d+s\)$", out, re.M), out
    begin = out.index("[update] Building frontend…\n")
    assert begin < out.index("still running", begin) < took.start()
    assert "\x1b" not in out
    status = json.loads((tree / "backend" / "data" / "update_status.json").read_text(encoding="utf-8"))
    assert status["stage"] == "restart" and status["status"] == "in-progress"
    assert re.fullmatch(r"\d{8}T\d{6}Z", status["stage_started_at"]), status


def test_update_in_a_terminal_turns_install_shs_spinner_below_clean_output(tmp: Path) -> None:
    """A manual run: the running step's line turns with install.sh's frames and its time, and each line
    of output first clears it, so no frame is left in what scrolls by, nor on screen at the end."""
    tree = _update_tree(tmp)
    steps = (
        'update_step "Building frontend" frontend_build\n'
        'for i in 1 2 3; do echo "output $i"; sleep 0.4; done\n'
        'update_step "Restarting services" restart\n'
        "sleep 0.5\n"
        "step_done\n"
    )
    env = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": str(tmp), "LANG": "C.UTF-8", "TERM": "xterm-256color"}
    code, out = h.run_pty(_update_script(tree, steps), env, rows=24)
    screen = h.Screen(24, 80)
    screen.feed(out)
    rows = screen.text()
    assert code == 0, rows
    assert len(rows) == 7, rows
    assert rows[:4] == ["[update] Building frontend…", "output 1", "output 2", "output 3"], rows
    assert re.fullmatch(r"\[update\] Building frontend: done \(\d+s\)", rows[4]), rows
    assert rows[5] == "[update] Restarting services…", rows
    assert re.fullmatch(r"\[update\] Restarting services: done \(\d+s\)", rows[6]), rows
    seen = {ch for ch in screen.glyph_columns if ch in BRAILLE}
    assert len(seen) >= 3, "the spinner turned"
    assert all(screen.glyph_columns[ch] == {2} for ch in seen)


def test_update_in_a_narrow_terminal_cuts_the_running_line_rather_than_wrap_it(tmp: Path) -> None:
    """A line wider than the terminal wraps, and at the bottom of the screen a wrap scrolls: every
    frame would add a line. At 60 columns only the begin and the end line, which are output, wrap."""
    tree = _update_tree(tmp)
    label = "Ensuring the self-hosted Scalar API-docs bundle is present"
    steps = f'update_step "{label}" scalar_assets\nsleep 1.2\nstep_done\n'
    env = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": str(tmp), "LANG": "C.UTF-8", "TERM": "xterm-256color"}
    code, out = h.run_pty(_update_script(tree, steps), env, rows=24, cols=60)
    screen = h.Screen(24, 60)
    screen.feed(out)
    assert code == 0, screen.text()
    assert {ch for ch in screen.glyph_columns if ch in BRAILLE}, "the spinner turned"
    assert screen.wraps == 2, screen.text()


# ── apply_update.sh: a pull that would ask on the terminal ────────────────────────────────────────


def _pull_step(channel: str) -> str:
    """apply_update.sh's pull step on the update `channel` (#2085: the newest release by default, a
    fetch first; `main` pulls), from its `update_step` line to the end of the fetch or the pull."""
    lines = UPDATE_TEXT.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith('update_step "Pulling latest code"'))
    end = next(i for i in range(start, len(lines)) if lines[i] == "fi")
    return f'UPDATE_CHANNEL="{channel}"\n' + "\n".join(lines[start : end + 1]) + "\n"


class _WantsALogin(http.server.BaseHTTPRequestHandler):
    """A remote that asks for a login, as a private repository over https does."""

    def do_GET(self) -> None:
        self.send_response(401)
        self.send_header("WWW-Authenticate", 'Basic realm="balance"')
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *args: object) -> None:
        pass


# OpenSSH meeting a host it holds no key for: it asks on the terminal, unless BatchMode forbids
# asking, and then refuses. It notes the arguments it was given.
FAKE_SSH = """#!/bin/bash
printf '%s\\n' "$@" > "$(dirname "$0")/ssh-args"
for arg in "$@"; do
  case "$arg" in BatchMode=yes|-oBatchMode=yes) echo "Host key verification failed." >&2; exit 255 ;; esac
done
printf "The authenticity of host '203.0.113.7' can't be established.\\nContinue connecting (yes/no)? " >/dev/tty
read -r answer </dev/tty
exit 255
"""


def _run_on_a_controlling_terminal(script: Path, env: dict[str, str], wait: float) -> tuple[int | None, list[str]]:
    """As a person runs it: the pty is the run's controlling terminal, so what a command writes to
    /dev/tty reaches the screen (the harness's run_pty gives the run none). The exit code, or None
    when the run still waited after `wait` seconds and was killed; and the screen at the end."""
    pid, fd = pty.fork()
    if pid == 0:
        try:
            os.execve("/bin/bash", ["bash", str(script)], env)
        finally:
            os._exit(127)
    chunks: list[bytes] = []
    deadline = time.monotonic() + wait
    try:
        while time.monotonic() < deadline:
            ready, _, _ = select.select([fd], [], [], 0.2)
            if not ready:
                continue
            try:
                chunk = os.read(fd, 65536)
            except OSError:
                break
            if not chunk:
                break
            chunks.append(chunk)
        while True:
            ended, status = os.waitpid(pid, os.WNOHANG)
            if ended or time.monotonic() >= deadline:
                break
            time.sleep(0.05)
        if not ended:
            os.killpg(pid, signal.SIGKILL)
            os.waitpid(pid, 0)
    finally:
        os.close(fd)
    screen = h.Screen(24, 80)
    screen.feed(b"".join(chunks).decode("utf-8", errors="replace"))
    return (os.waitstatus_to_exitcode(status) if ended else None), screen.text()


@pytest.mark.parametrize("channel", ["", "main"], ids=["releases", "main"])
@pytest.mark.parametrize("remote", ["https-login", "ssh-host-key"])
def test_a_pull_in_a_terminal_asks_nothing_the_spinner_would_hide(tmp: Path, remote: str, channel: str) -> None:
    """The spinner redraws its line every tenth of a second, and a question git or ssh writes to the
    terminal (a login for a private repository over https, a host key ssh has not seen) was gone at
    once: the step turned on while the run waited for an answer nobody saw. The pull asks nothing,
    as in the button's run, which has no terminal: it fails at once with the tool's own reason, and
    the ssh command a deploy key configured stays, with BatchMode after it."""
    tree = _update_tree(tmp)
    git_env = {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}
    env = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": str(tmp), "LANG": "C.UTF-8", "TERM": "xterm-256color", **git_env}

    def git(*args: str) -> None:
        subprocess.run(["git", "-C", str(tree), *args], env={**env, "GIT_TERMINAL_PROMPT": "0"}, check=True, capture_output=True)

    git("init", "-q", "-b", "main")
    git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty", "-m", "start")
    git("config", "branch.main.remote", "origin")
    git("config", "branch.main.merge", "refs/heads/main")
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _WantsALogin)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        if remote == "https-login":
            git("remote", "add", "origin", f"http://127.0.0.1:{server.server_port}/balance.git")
            refusal = "terminal prompts disabled"
        else:
            (tmp / "stub").mkdir()
            (tmp / "stub" / "ssh").write_text(FAKE_SSH, encoding="utf-8")
            (tmp / "stub" / "ssh").chmod(0o755)
            git("remote", "add", "origin", "ssh://git@203.0.113.7/balance.git")
            git("config", "core.sshCommand", f'"{tmp}/stub/ssh" -i /etc/balance/deploy-key/id_ed25519 -o IdentitiesOnly=yes')
            refusal = "Host key verification failed."
        code, rows = _run_on_a_controlling_terminal(_update_script(tree, _pull_step(channel) + "step_done\n"), env, wait=10)
    finally:
        server.shutdown()
        server.server_close()
    assert code is not None, "the pull waited for an answer to a question the spinner hid:\n" + "\n".join(rows)
    assert code != 0, rows
    assert rows[0] == "[update] Pulling latest code…", rows
    assert refusal in "".join(rows), rows  # the line may wrap at 80 columns
    assert not {ch for row in rows for ch in row} & BRAILLE, rows
    if remote == "ssh-host-key":
        args = (tmp / "stub" / "ssh-args").read_text(encoding="utf-8").splitlines()
        assert args[:4] == ["-i", "/etc/balance/deploy-key/id_ed25519", "-o", "IdentitiesOnly=yes"], args
        assert "BatchMode=yes" in args, args


def test_the_updates_spinner_is_install_shs_and_not_a_copy() -> None:
    """One helper: the frames are in install.sh only, and apply_update.sh reads them from there."""
    assert not BRAILLE & set(UPDATE_TEXT), "apply_update.sh carries no frames of its own"
    block = re.search(r"^# >>> progress\n(.*?)^# <<< progress$", INSTALL_TEXT, re.M | re.S)
    assert block and "⠋ ⠙ ⠹ ⠸ ⠼ ⠴ ⠦ ⠧ ⠇ ⠏" in block.group(1)
    assert "install.sh" in _block(PROGRESS_SECTION, "fi") and "# >>> progress" in _block(PROGRESS_SECTION, "fi")


def test_the_shared_block_only_defines(tmp: Path) -> None:
    """The update runs these lines as its own: anything in them but an assignment or a function would
    act inside the update. Bash's DEBUG trap names every simple command it is about to run."""
    block = re.search(r"^# >>> progress\n.*?^# <<< progress$", INSTALL_TEXT, re.M | re.S)
    assert block
    seen = tmp / "seen"
    script = f"trap 'printf \"%s\\n\" \"$BASH_COMMAND\" >> {seen}' DEBUG\n" + block.group(0) + "\n"
    subprocess.run(["bash", "-c", script], check=True, env={"PATH": "/usr/bin:/bin"})
    ran = seen.read_text(encoding="utf-8").splitlines() if seen.exists() else []
    assert ran and all(re.fullmatch(r"[A-Z_]+=.*", line) for line in ran), ran


def test_an_install_sh_whose_block_has_no_end_runs_nothing_of_it(tmp: Path) -> None:
    """A range without its end marker would run to the end of install.sh, `main "$@"` and all. The
    update then has no spinner and no heartbeat, and still its plain begin and end lines."""
    tree = _update_tree(tmp)
    (tree / "install.sh").write_text(
        '# >>> progress\nprogress_spin() { :; }\necho "RAN-THE-INSTALLER"\nmain "$@"\n', encoding="utf-8")
    steps = 'update_step "Building frontend" frontend_build\nsleep 2.5\nstep_done\n'
    proc = subprocess.run(["bash", str(_update_script(tree, steps))], cwd=tree, capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "RAN-THE-INSTALLER" not in proc.stdout + proc.stderr
    assert re.search(r"^\[update\] Building frontend: done \(\d+s\)$", proc.stdout, re.M), proc.stdout
    assert "still running" not in proc.stdout


def _named(token: str) -> list[int]:
    """The processes this test started under `token` (its own sleeps), read from /proc."""
    found = []
    for entry in Path("/proc").iterdir():
        if entry.name.isdigit():
            try:
                argv0 = (entry / "cmdline").read_bytes().split(b"\0", 1)[0]
            except OSError:
                continue
            if argv0 == token.encode():
                found.append(int(entry.name))
    return found


@pytest.mark.parametrize("job", ["progress_beat say $EPOCHSECONDS", "progress_spin say"])
def test_a_stop_ends_the_beat_and_the_spinner_at_once_and_leaves_nothing_on_their_pipe(job: str) -> None:
    """#2315: bash runs a TERM trap only once a foreground child has returned, so a heartbeat asleep
    in `sleep 1` let every stop wait its full 0.3 s and end in a KILL, and the KILLed heartbeat's
    `sleep` lived on with the log's pipe open, which held log_close for up to a second more.

    Read as behaviour, not as time: a `sleep` first in PATH turns the job's own tick (0.1, 0.5 or 1)
    into a sleep of 613 s under a name of this run's own, and the stop's 0.02 s polls into 0.5 s, so
    the stop grants the TERM 7.5 s before its KILL. Then the TERM must end the job from inside its
    sleep (no KILL is ever sent), the job's sleep must go with it, and the pipe must close with the
    shell. A job that sleeps in the foreground fails all three: the trap waits out the 613 s, the
    stop KILLs, and the orphaned sleep holds the pipe past the 20 s deadline. (The spinner runs on
    the one ASCII frame, its tick the half second.)"""
    block = re.search(r"^# >>> progress\n.*?^# <<< progress$", INSTALL_TEXT, re.M | re.S)
    assert block
    token = f"progress-test-sleep-{uuid.uuid4().hex}"
    script = block.group(0) + (
        '\nkill() { if [[ "${1-}" == -KILL ]]; then echo KILLED >&2; fi; builtin kill "$@"; }\n'
        'PROGRESS_BEAT_EVERY=100\nsay() { :; }\nprogress_frames ""\n'
        f"progress_start {job}\n"
        'for _ in $(seq 500); do pgrep -P "$SPIN_PID" -x sleep >/dev/null && break; sleep 0.01; done\n'
        'pgrep -P "$SPIN_PID" -x sleep >/dev/null || exit 3\n'
        "progress_stop\n"
    )
    with tempfile.TemporaryDirectory(prefix="b", dir="/tmp") as fake:
        sleep = Path(fake) / "sleep"
        sleep.write_text(
            "#!/bin/bash\n"
            'case "$1" in\n'
            f'  0.1|0.5|1) exec -a "{token}" /bin/sleep 613 ;;\n'
            "  0.02) exec /bin/sleep 0.5 ;;\n"
            '  *) exec /bin/sleep "$@" ;;\n'
            "esac\n",
            encoding="utf-8",
        )
        sleep.chmod(0o755)
        try:
            proc = subprocess.Popen(["bash", "-c", script], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    env={"PATH": f"{fake}:/usr/bin:/bin"})
            assert proc.stdout and proc.stderr
            out, err_fd = proc.stdout.fileno(), proc.stderr.fileno()
            reading, err = {out, err_fd}, b""
            deadline = time.monotonic() + 20
            while reading:
                ready, _, _ = select.select(list(reading), [], [], max(0.0, deadline - time.monotonic()))
                assert ready, "the job never reached its sleep, or its pipe never closed"
                for fd in ready:
                    chunk = os.read(fd, 65536)
                    if not chunk:
                        reading.discard(fd)
                    elif fd == err_fd:
                        err += chunk
            proc.wait(timeout=10)
            assert proc.returncode == 0, err
            assert b"KILLED" not in err, "the TERM did not end the job; the stop had to KILL it"
            # The job's sleep is gone with the job: its TERM trap ended it.
            gone = time.monotonic() + 10
            while _named(token):
                assert time.monotonic() < gone, "the job's sleep outlived the job"
                time.sleep(0.05)
        finally:
            for pid in _named(token):
                os.kill(pid, signal.SIGKILL)
