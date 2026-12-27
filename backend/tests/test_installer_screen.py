"""The installer's screen: six steps, a log file, and a box at the end or at a failure (#1894).

The owner's decision of 1 October 2026 and the designer's answer of the same day, line by line of
the issue's acceptance list ("Klaar wanneer"). These run install.sh's real `main` — the screen, the log, the steps'
bookkeeping, the boxes — with stand-ins for the six steps (installer_screen_harness.py), in a pipe
and in a pseudo-terminal of a given size that is played back as a terminal would show it. Where an
acceptance line is about what a real step does (the memory check, the port check, the refusal of
#1362, a token in a failing clone), the real step's own lines run, cut out of install.sh or with the
step left in place and only the commands around it stubbed.

`INSTALL_SH_UNDER_TEST=<file>` runs them against another copy of the installer; against the one on
main before #1894 they fail, which is the point of them.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests import installer_screen_harness as h
from tests.test_install_remote_url import NO_SERVICE_USER, _git_pieces

INSTALL_TEXT = h.INSTALL_SH.read_text(encoding="utf-8")
EN = json.loads((h.REPO_ROOT / "frontend" / "src" / "lib" / "i18n" / "messages" / "en.json").read_text(encoding="utf-8"))
SYSTEM = EN["settings"]["system"]
ESC = "\x1b"
QR_CHARS = set("█▀▄")
DONE_LINE = re.compile(r"^\[([1-6])/6\] .+: done \(\d+(?:s|m \d\ds|h \d\dm)\)$")


@pytest.fixture
def tmp() -> Iterator[Path]:
    """A short directory, so the log's path is as long as the real one (/var/log/balance/…)."""
    with tempfile.TemporaryDirectory(prefix="b", dir="/tmp") as d:
        yield Path(d)


def _fail_in(step: int, *lines: str, code: int = 1) -> str:
    """The successful install's steps, with step `step` printing `lines` and exiting `code`."""
    name = ["", "step_check", "step_tools", "step_download", "step_database", "step_build", "step_start"][step]
    printed = "".join(f"  printf '%s\\n' {json.dumps(line)}\n" for line in lines)
    return h.STEPS_INSTALL + f"\n{name}() {{\n{printed}  exit {code}\n}}\n"


def _flat(rows: list[str]) -> str:
    """A box's text as one line: no frame, every run of spaces one space (wrapped text joins up)."""
    return re.sub(r"\s+", " ", re.sub(r"[│|]", " ", "\n".join(rows)))


def _box(screen: h.Screen) -> list[str]:
    rows = screen.text()
    top = max(i for i, row in enumerate(rows) if row.startswith(("╭", "+-")))
    bottom = max(i for i, row in enumerate(rows) if row.startswith(("╰", "+-")))
    return rows[top : bottom + 1]


# ── A quiet screen: six end lines and the summary; the commands' output only in the log ───────────


def test_without_a_terminal_the_screen_is_six_end_lines_and_the_summary(tmp: Path) -> None:
    run = h.run(tmp)
    assert run.code == 0, run.out
    lines = run.out.splitlines()
    done = [m.group(1) for line in lines if (m := DONE_LINE.match(line))]
    assert done == ["1", "2", "3", "4", "5", "6"], run.out
    assert any(line.startswith("Balance 0.3.1 is installed (") for line in lines), run.out
    for chatter in ("Reading package lists", "Cloning into", "next build", "alembic"):
        assert chatter not in run.out, chatter
        assert chatter in run.log, chatter


# ── The error box: every step, and every known failure ────────────────────────────────────────────

STEP_NAMES = {
    1: "Checking this computer",
    2: "Installing the tools Balance needs",
    3: "Downloading Balance 0.3.1",
    4: "Setting up the database",
    5: "Building the dashboard",
    6: "Securing and starting Balance",
}


@pytest.mark.parametrize("step", range(1, 7))
def test_a_failure_in_each_step_draws_the_box_with_that_step_the_last_8_lines_and_the_log(tmp: Path, step: int) -> None:
    lines = [f"output line {i} of step {step}" for i in range(1, 13)]
    run = h.run(tmp, _fail_in(step, *lines, code=3), tty=True)
    assert run.code == 3
    assert run.screen is not None
    box = "\n".join(_box(run.screen))
    assert f"Stopped at step {step} of 6: {STEP_NAMES[step]}" in box
    assert f"Step {step} stopped (exit code 3)." in box
    shown = [line for line in lines if re.search(rf"\b{re.escape(line)}\b", box)]
    assert shown == lines[-8:], box
    log = h.Run(0, "", tmp / "log", tmp).logs
    assert len(log) == 1 and str(log[0]) in box
    assert "Attach it when you ask for help: it holds no passwords or keys." in box


def test_a_failure_without_a_terminal_says_the_same_in_lines(tmp: Path) -> None:
    run = h.run(tmp, _fail_in(4, "alembic: error", code=2))
    assert run.code == 2
    assert "Stopped at step 4 of 6: Setting up the database" in run.out
    assert "[4/6] Setting up the database: stopped (" in run.out
    assert "alembic: error" in run.out
    assert ESC not in run.out


KNOWN = [
    # (step, what the step printed, exit code, the box's own text, a command it offers)
    (5, ["> next build", "npm error signal SIGKILL"], 1, "ran out of memory while building", "sudo fallocate -l 2G /swapfile"),
    (5, ["FATAL ERROR: Reached heap limit Allocation failed - JavaScript heap out of memory"], 1, "ran out of memory", "BALANCE_PREBUILT_FRONTEND=0.3.1 bash"),
    (5, ["Killed"], 137, "ran out of memory", "sudo mkswap /swapfile"),
    (2, ["E: Failed to fetch http://deb.debian.org/debian/dists/bookworm/InRelease  Could not resolve 'deb.debian.org'"], 100, "could not reach GitHub or the package server", "online"),
    (3, ["fatal: unable to access 'https://github.com/meetbalance-app/balance/': Could not resolve host: github.com"], 128, "could not reach GitHub or the package server", "online"),
    (4, ["OSError: [Errno 28] No space left on device"], 1, "The disk is full.", "df -h / /opt /var"),
    (2, ["E: Could not get lock /var/lib/dpkg/lock-frontend. It is held by process 812 (unattended-upgr)"], 100, "Something else is installing software", "Wait a few minutes"),
    (6, ["Port 3000 is in use by another program, so the dashboard cannot start there:"], 1, "Another program uses port 3000", "sudo ss -ltnp 'sport = :3000'"),
    (6, ["Backend health check failed. Inspect logs:", "  journalctl -u balance.service -n 200 --no-pager"], 1, "Balance does not start.", "journalctl -u balance.service -n 200 --no-pager"),
]


@pytest.mark.parametrize(("step", "printed", "code", "what", "todo"), KNOWN)
def test_a_known_failure_gets_its_own_text(tmp: Path, step: int, printed: list[str], code: int, what: str, todo: str) -> None:
    run = h.run(tmp, _fail_in(step, *printed, code=code), tty=True, rows=60)
    assert run.code == code
    assert run.screen is not None
    box = "\n".join(_box(run.screen))
    assert what in _flat(_box(run.screen)), box
    assert todo in box, box
    assert "stopped (exit code" not in box


def test_the_ready_made_dashboard_the_memory_hint_offers_needs_gh_logged_in_first(tmp: Path) -> None:
    """A release's bundle goes in only once its attestation verifies (#2221): without a logged-in gh
    the command the hint offered stopped the run at once."""
    printed = ["FATAL ERROR: Reached heap limit Allocation failed - JavaScript heap out of memory"]
    run = h.run(tmp, _fail_in(5, *printed), tty=True, rows=60)
    assert run.screen is not None
    rows = _box(run.screen)
    login = next((i for i, row in enumerate(rows) if "gh auth login" in row), None)
    named = next(i for i, row in enumerate(rows) if "BALANCE_PREBUILT_FRONTEND=0.3.1 bash" in row)
    assert login is not None and login < named, "\n".join(rows)


def test_the_port_check_is_the_real_steps_and_names_the_program(tmp: Path) -> None:
    """The text the known failure is read by is the one step 6 prints, when another program holds
    the port and Balance's own frontend is not running."""
    lines = INSTALL_TEXT.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("# ANOTHER PROGRAM ON THE DASHBOARD'S PORT"))
    end = next(i for i in range(start, len(lines)) if lines[i] == "fi")
    stubs = tmp / "stubs"
    stubs.mkdir()
    (stubs / "systemctl").write_text("#!/bin/bash\necho inactive\nexit 3\n")
    (stubs / "ss").write_text('#!/bin/bash\necho "LISTEN 0 511 *:3000 *:* users:((\\"python3\\",pid=4242,fd=3))"\n')
    for stub in stubs.iterdir():
        stub.chmod(0o755)
    script = "set -euo pipefail\nSUDO=''\nFRONTEND_PORT=3000\n" + "\n".join(lines[start : end + 1]) + "\necho REACHED\n"
    done = subprocess.run(["bash", "-c", script], env={"PATH": f"{stubs}:/usr/bin:/bin"}, capture_output=True, text=True)
    assert done.returncode == 1 and "REACHED" not in done.stdout
    assert "Port 3000 is in use by another program" in done.stderr and "python3" in done.stderr


def test_the_refusal_of_1362_is_shown_in_the_box(tmp: Path) -> None:
    """Run from inside its own install on another branch: the real step 3 stops with its own text,
    and the box carries that text."""
    env_git = {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": str(tmp / "gitconfig"), "GIT_TERMINAL_PROMPT": "0"}
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run([*git, "init", "-q", "-b", "main", str(tmp)], check=True, env={**os.environ, **env_git})
    subprocess.run([*git, "-C", str(tmp), "commit", "-q", "--allow-empty", "-m", "seed"], check=True, env={**os.environ, **env_git})
    subprocess.run([*git, "-C", str(tmp), "switch", "-q", "-c", "feature"], check=True, env={**os.environ, **env_git})
    steps = h.STEPS_INSTALL.replace("step_download() {", "step_download_stand_in() {")
    text = INSTALL_TEXT.replace('INSTALL_DIR="/opt/balance"', f'INSTALL_DIR="{tmp}"').replace("${SUDO} mkdir -p /opt\n", "")
    script, env = h.prepare(tmp, steps, script_text=text)
    env.update(env_git)
    code, out = h.run_pty(script, env, rows=60)
    screen = h.Screen(60, 80)
    screen.feed(out)
    box = _flat(_box(screen))
    assert code == 1
    assert "Stopped at step 3 of 6" in box
    assert "NOT UPDATING (on branch 'feature', not main), and not installing either" in box, box
    assert "switch main" in box


def test_ctrl_c_gives_the_same_box_stopped_by_you(tmp: Path) -> None:
    steps = h.STEPS_INSTALL + '\nstep_build() { echo "building"; sleep 30; }\n'
    script, env = h.prepare(tmp, steps)
    # SIGINT AS A TERMINAL DELIVERS IT. The preflight starts its stages with `&`, and a background
    # command of a non-interactive shell inherits SIGINT ignored; pytest keeps that, and bash cannot
    # trap a signal that was ignored when it started. Under the gate the installer then never heard
    # the Ctrl-C and the test timed out, while it passed in a terminal and in CI.
    proc = subprocess.Popen(["bash", str(script)], env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, start_new_session=True,
                            preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))  # noqa: PLW1509 — one signal reset in the child of a test process, no threads to race
    deadline = time.monotonic() + 20
    log_dir = tmp / "log"
    while time.monotonic() < deadline:
        logs = list(log_dir.glob("*.log")) if log_dir.exists() else []
        if logs and "building" in logs[0].read_text(encoding="utf-8"):
            break
        time.sleep(0.1)
    os.killpg(proc.pid, signal.SIGINT)
    out, _ = proc.communicate(timeout=30)
    assert proc.returncode == 130, out
    assert "Stopped at step 5 of 6: Building the dashboard" in out
    assert "Stopped by you." in out
    assert "building" in out, "the log outlived Ctrl-C, and its last lines are in the box"


# ── No token ──────────────────────────────────────────────────────────────────────────────────────


def test_a_token_in_a_failing_clone_reaches_neither_the_screen_nor_the_log(tmp: Path) -> None:
    """The real step 3, with a git that fails the clone the way an older git does: with the URL it
    was given, token and all, in its message."""
    # Built in two parts so the secret scan does not read a test value as a real token.
    token = "ghp_" + "FAKEtoken0123456789abcdefABCDEF"
    install_dir = tmp / "opt-balance"
    text = INSTALL_TEXT.replace('INSTALL_DIR="/opt/balance"', f'INSTALL_DIR="{install_dir}"').replace("${SUDO} mkdir -p /opt\n", "")
    steps = h.STEPS_INSTALL.replace("step_download() {", "step_download_stand_in() {")
    script, env = h.prepare(tmp, steps, script_text=text)
    git = tmp / "stubs" / "git"
    git.write_text(
        "#!/bin/bash\n"
        'case "$*" in\n'
        '  config*) [[ "$*" == *--get-all* ]] && exit 1; exit 0 ;;\n'
        '  clone*) echo "Cloning into \'$3\'..." >&2; echo "fatal: unable to access \'$2/\': Could not resolve host: github.com" >&2; exit 128 ;;\n'
        "esac\n"
        "exit 0\n"
    )
    git.chmod(0o755)
    code, out = h.run_pty(script, env, token, rows=60)
    log = h.Run(0, "", tmp / "log", tmp).log
    assert code == 128
    assert token not in out and token not in log
    assert "fatal: unable to access 'https://github.com/meetbalance-app/balance/'" in log, log
    assert "could not reach GitHub" in out


# ── Formatting ────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("tty", [False, True])
@pytest.mark.parametrize("failing", [False, True])
def test_no_escape_byte_without_a_terminal_or_with_term_dumb(tmp: Path, tty: bool, failing: bool) -> None:
    steps = _fail_in(5, "npm error signal SIGKILL") if failing else h.STEPS_UPDATE
    run = h.run(tmp, steps, tty=tty, update=not failing, extra_env={"TERM": "dumb"})
    assert run.code == (1 if failing else 0)
    assert ESC not in run.out


def test_no_color_keeps_bold_and_dim_and_drops_every_colour(tmp: Path) -> None:
    run = h.run(tmp, _fail_in(5, "npm error signal SIGKILL") + '\nstep_check() { ui_note 1 warn "low"; usable_mb=8000; }\n',
                tty=True, rows=60, extra_env={"NO_COLOR": "1", "COLORTERM": "truecolor"})
    assert run.screen is not None
    seen = run.screen.sgr_seen
    assert {"1", "2"} <= seen, seen
    assert not {code for code in seen if re.fullmatch(r"3[0-7]|9[0-7]|38;.*|4[0-7]", code)}, seen


def test_with_colour_the_marks_are_green_red_and_yellow(tmp: Path) -> None:
    run = h.run(tmp, _fail_in(5, "npm error signal SIGKILL") + '\nstep_check() { ui_note 1 warn "low"; usable_mb=8000; }\n',
                tty=True, rows=60)
    assert "\x1b[32m✓" in run.out and "\x1b[31m✗" in run.out and "\x1b[33m⚠" in run.out


def test_only_the_running_step_and_the_box_heads_are_bold(tmp: Path) -> None:
    """And the wordmark, which the designer's answer sets in bold (her point 1)."""
    run = h.run(tmp, tty=True)
    assert run.screen is not None
    allowed = {"balance.", *STEP_NAMES.values(), "Balance 0.3.1 is installed"}
    assert set(run.screen.bold_runs) <= allowed, run.screen.bold_runs
    assert run.screen.bold_now() == ["balance.", "Balance 0.3.1 is installed"], "a finished step is not bold"
    (tmp / "failed").mkdir()
    failed = h.run(tmp / "failed", _fail_in(4, "x"), tty=True, rows=60)
    assert failed.screen is not None
    assert failed.screen.bold_now() == ["balance.", "Stopped at step 4 of 6: Setting up the database"]


@pytest.mark.parametrize(("colorterm", "dot"), [("", "\x1b[1mbalance.\x1b[0m"), ("truecolor", "\x1b[1mbalance\x1b[38;2;177;160;127m.\x1b[0m")])
def test_the_wordmarks_dot_is_tan_in_truecolor_and_never_yellow(tmp: Path, colorterm: str, dot: str) -> None:
    run = h.run(tmp, tty=True, extra_env={"COLORTERM": colorterm} if colorterm else None)
    assert dot in run.out
    assert "\x1b[33m." not in run.out


# ── --verbose ─────────────────────────────────────────────────────────────────────────────────


def test_verbose_shows_the_commands_output_and_without_it_the_screen_does_not(tmp: Path) -> None:
    script, env = h.prepare(tmp, h.STEPS_INSTALL)
    text = script.read_text(encoding="utf-8")
    # The one-liner's form: the script on stdin, the flag behind `bash -s --`.
    verbose = subprocess.run(["bash", "-s", "--", "--verbose"], input=text, env=env, capture_output=True, text=True)
    quiet = subprocess.run(["bash", "-s"], input=text, env=env, capture_output=True, text=True)
    assert verbose.returncode == quiet.returncode == 0, verbose.stdout + verbose.stderr
    assert "Reading package lists... Done" in verbose.stdout
    assert "Reading package lists... Done" not in quiet.stdout
    assert "Balance 0.3.1 is installed" in verbose.stdout and "Balance 0.3.1 is installed" in quiet.stdout


def test_balance_verbose_is_the_same_switch(tmp: Path) -> None:
    run = h.run(tmp, extra_env={"BALANCE_VERBOSE": "1"})
    assert "Cloning into" in run.out


def test_the_token_is_the_first_argument_that_is_not_a_flag(tmp: Path) -> None:
    probe = '\nstep_check() { echo "TOKEN=$GH_TOKEN VERBOSE=$VERBOSE URL=$REPO_URL_PERSISTED" >&3; }\n'
    for args in (["ghp_x", "--verbose"], ["--verbose", "ghp_x"]):
        script, env = h.prepare(tmp, h.STEPS_INSTALL + probe)
        code, out = h.run_pipe(script, env, *args)
        assert code == 0
        assert "TOKEN=ghp_x VERBOSE=1 URL=https://github.com/meetbalance-app/balance" in out


# ── Half a script ─────────────────────────────────────────────────────────────────────────────────

ACTORS = ["apt-get", "sudo", "git", "curl", "wget", "systemctl", "uv", "npm", "node", "install", "mkdir", "rm",
          "cp", "mv", "chown", "chmod", "tee", "ln", "dpkg", "gpg", "runuser", "sqlite3", "qrencode", "ss",
          "journalctl", "openssl", "python3", "tar", "find", "stty", "date", "hostname", "nproc", "free", "touch"]


@pytest.mark.parametrize("fraction", [0.1, 0.25, 0.5, 0.75, 0.9, 0.999])
def test_half_a_script_does_nothing(tmp: Path, fraction: float) -> None:
    """The first part of the download, fed to bash as `wget … | bash` does: no command that acts
    runs, and nothing is printed."""
    calls = tmp / "calls"
    stubs = tmp / "stubs"
    stubs.mkdir()
    for name in ACTORS:
        (stubs / name).write_text(f'#!/bin/sh\necho "{name} $*" >> "{calls}"\n')
        (stubs / name).chmod(0o755)
    # Nothing but the stand-ins and tools that only read: a command that acts and is not on the list
    # is not found, so even the installer before #1894, which runs as it is read, reaches nothing.
    for tool in ("awk", "sed", "grep", "cut", "tr", "sort", "head", "tail", "cat", "dirname", "basename", "id", "uname", "seq"):
        found = shutil.which(tool)
        if found and not (stubs / tool).exists():
            (stubs / tool).symlink_to(found)
    data = INSTALL_TEXT.encode("utf-8")
    cut = data[: int(len(data) * fraction)]
    done = subprocess.run([shutil.which("bash") or "/bin/bash", "-s"], input=cut, env={"PATH": str(stubs), "HOME": str(tmp)},
                          capture_output=True, timeout=60)
    assert not calls.exists(), calls.read_text()
    assert done.stdout == b""


def test_the_script_runs_from_main_on_its_last_line() -> None:
    assert INSTALL_TEXT.rstrip().splitlines()[-1] == 'main "$@"'


# ── The size of the box ───────────────────────────────────────────────────────────────────────────

STEPS_PROXY = h.STEPS_UPDATE.replace(
    'TLS_NAME=balance.local TLS_PROXIES="" TLS_PASSKEYS=2 TLS_PASSKEY_NAME="left empty, because 2 passkeys exist"',
    'TLS_NAME="" TLS_PROXIES="10.0.0.5" TLS_PASSKEYS="" TLS_PASSKEY_NAME="left empty, as it was"',  # balance:allow-host — a stand-in proxy address
) + "\npasskeys_on_record() { echo 1; }\n"
STEPS_NO_TLS = h.STEPS_INSTALL.replace("TLS_NAME=balance.local", 'TLS_NAME=""')
VARIANTS = {
    "install": (h.STEPS_INSTALL, False, "TLS_CERT_FILE=/etc/balance/tls/server.crt\nWEBAUTHN_RP_ID=balance.local\n", "https://balance.local:3000"),
    "update": (h.STEPS_UPDATE, True, "TLS_CERT_FILE=/etc/balance/tls/server.crt\nWEBAUTHN_RP_ID=\n", "https://balance.local:3000"),
    "proxy": (STEPS_PROXY, True, "TLS_CERT_FILE=\nWEBAUTHN_RP_ID=\nWEBAUTHN_ORIGIN=\n", "http://192.0.2.35:3000"),
    "no-tls": (STEPS_NO_TLS, False, "TLS_CERT_FILE=\nWEBAUTHN_RP_ID=\n", "http://192.0.2.35:3000"),
}


def _variant(tmp: Path, name: str, *, rows: int = 24, cols: int = 80) -> h.Run:
    steps, update, env_file, _ = VARIANTS[name]
    return h.run(tmp, steps, tty=True, rows=rows, cols=cols, update=update, env_file=env_file)


@pytest.mark.parametrize("variant", VARIANTS)
def test_the_closing_box_of_every_variant_fits_80_by_24(tmp: Path, variant: str) -> None:
    run = _variant(tmp, variant)
    assert run.code == 0 and run.screen is not None
    box = _box(run.screen)
    assert len(box) <= 24, len(box)
    assert all(len(row) <= 80 for row in box)
    assert run.screen.wraps == 0, "nothing was drawn past the right edge"
    url = VARIANTS[variant][3]
    path = str(h.Run(0, "", tmp / "log", tmp).logs[0])
    assert any(url in row for row in box), "the address, whole, on one row"
    assert any(path in row for row in box), "the log's path, whole, on one row"


def test_a_name_emptied_behind_a_proxy_is_not_called_unchanged(tmp: Path) -> None:
    """#2083: behind a proxy the installer empties the name it wrote for its own certificate."""
    steps = STEPS_PROXY.replace(
        'TLS_PASSKEYS="" TLS_PASSKEY_NAME="left empty, as it was"',
        'TLS_PASSKEYS=0 TLS_PASSKEY_NAME="emptied: home.local was this installer\'s own"',
    )
    assert steps != STEPS_PROXY
    run = h.run(tmp, steps, tty=True, rows=24, cols=80, update=True, env_file=VARIANTS["proxy"][2])
    assert run.code == 0 and run.screen is not None
    box = _flat(_box(run.screen))
    assert "emptied now" in box and "no passkeys yet" in box, box
    assert "unchanged" not in box, box


def test_with_local_tls_off_the_box_shows_the_frontend_host_that_was_given(tmp: Path) -> None:
    """#2043: with local TLS off the box showed the first address of `hostname -I` even when
    BALANCE_FRONTEND_HOST named the host to announce, and the QR code carried the same address."""
    steps = STEPS_NO_TLS.replace("FRONTEND_HOST=192.0.2.35", "FRONTEND_HOST=balance.lan")
    script, env = h.prepare(tmp, steps, env_file=VARIANTS["no-tls"][2])
    qr_url = tmp / "qr-url"
    (tmp / "stubs" / "qrencode").write_text(
        f'#!/bin/bash\nprintf "%s" "${{@: -1}}" > "{qr_url}"\ncat <<\'QR\'\n' + "\n".join(h.QR_ROWS) + "\nQR\n")
    env["BALANCE_FRONTEND_HOST"] = "balance.lan"
    code, out = h.run_pty(script, env, rows=24, cols=80)
    screen = h.Screen(24, 80)
    screen.feed(out)
    box = _box(screen)
    assert code == 0
    assert any("http://balance.lan:3000" in row.split() for row in box), box
    assert not any("192.0.2.35" in row for row in screen.text())
    assert len(box) <= 24 and all(len(row) <= 80 for row in box) and screen.wraps == 0
    assert qr_url.read_text() == "http://balance.lan:3000", "the QR code carries the address the box shows"


def test_the_qr_code_is_there_at_80_by_24_and_gone_at_79_columns(tmp: Path) -> None:
    wide = _variant(tmp, "install")
    assert wide.screen is not None and any(QR_CHARS & set(row) for row in _box(wide.screen))
    (tmp / "narrow").mkdir()
    narrow = _variant(tmp / "narrow", "install", cols=79)
    assert narrow.screen is not None
    assert not any(QR_CHARS & set(row) for row in narrow.screen.text()), "no QR code at 79 columns"
    assert all(len(row) <= 79 for row in _box(narrow.screen)) and narrow.screen.wraps == 0
    (tmp / "short").mkdir()
    short = _variant(tmp / "short", "install", rows=23)
    assert short.screen is not None and not any(QR_CHARS & set(row) for row in short.screen.text())


@pytest.mark.parametrize("cols", [60, 50])
@pytest.mark.parametrize("variant", VARIANTS)
def test_narrower_than_80_nothing_falls_outside_and_no_address_or_path_breaks(tmp: Path, variant: str, cols: int) -> None:
    """The issue's own rule for narrow terminals (not yet confirmed by the designer): the box as
    wide as the terminal; where a path or an address still does not fit, no frame at all."""
    run = _variant(tmp, variant, rows=40, cols=cols)
    assert run.code == 0 and run.screen is not None
    rows = run.screen.text()
    first = next(i for i, row in enumerate(rows) if "Securing and starting Balance" in row)
    tail = rows[first:]
    assert not [row for row in run.screen.wrap_rows if row >= first], "nothing below the steps ran past the edge"
    path = str(h.Run(0, "", tmp / "log", tmp).logs[0])
    for whole in (VARIANTS[variant][3], path):
        assert any(whole in row for row in tail), (whole, tail)
    if VARIANTS[variant][0] is not STEPS_PROXY:
        assert any("docs/self-hosting/expose.md" in row for row in tail)


# ── The marks ─────────────────────────────────────────────────────────────────────────────────────


def test_without_utf8_the_three_marks_are_three_different_ascii_marks(tmp: Path) -> None:
    steps = _fail_in(5, "npm error signal SIGKILL") + '\nstep_check() { ui_note 1 warn "low memory"; usable_mb=8000; }\n'
    run = h.run(tmp, steps, tty=True, rows=60, extra_env={"LANG": "C", "LC_ALL": "C"})
    assert run.screen is not None
    text = "\n".join(run.screen.text())
    assert not set("✓✗⚠·╭╮╰╯│─") & set(text)
    assert "  [ok] Checking this computer" in text
    assert "  [xx] Building the dashboard" in text
    assert "! low memory" in text
    assert "[  ] Securing and starting Balance" in text
    assert text.count("+-") >= 2 and "|" in text


def test_a_utf8_locale_this_machine_lacks_still_gets_the_utf8_marks(tmp: Path) -> None:
    """An SSH session brings the laptop's locale, often one the server never generated."""
    run = h.run(tmp, tty=True, extra_env={"LANG": "xx_XX.UTF-8"})
    assert run.screen is not None
    assert "  ✓  Checking this computer" in "\n".join(run.screen.text())
    assert run.screen.wraps == 0


def test_the_warning_sign_never_carries_the_emoji_selector(tmp: Path) -> None:
    assert "\ufe0f" not in INSTALL_TEXT
    run = h.run(tmp, h.STEPS_INSTALL + '\nstep_check() { ui_note 1 warn "low memory"; usable_mb=8000; }\n', tty=True)
    assert "⚠" in run.out and "\ufe0f" not in run.out


# ── Indentation ───────────────────────────────────────────────────────────────────────────────────


def test_running_and_done_steps_stand_at_the_same_indentation(tmp: Path) -> None:
    steps = h.STEPS_INSTALL + '\nstep_build() { sleep 0.6; }\n'
    run = h.run(tmp, steps, tty=True)
    assert run.screen is not None
    columns = run.screen.glyph_columns
    spinner = [ch for ch in "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏" if ch in columns]
    assert spinner, "the spinner was drawn"
    for ch in [*spinner, "✓", "·"]:
        assert 2 in columns[ch], ch
    assert all(columns[ch] == {2} for ch in [*spinner, "✓"]), {ch: columns[ch] for ch in [*spinner, "✓"]}


# ── The log file ──────────────────────────────────────────────────────────────────────────────────


def test_an_update_writes_update_log_and_an_install_install_log_each_0600(tmp: Path) -> None:
    update = h.run(tmp, h.STEPS_UPDATE, update=True)
    (tmp / "i").mkdir()
    install = h.run(tmp / "i", h.STEPS_INSTALL)
    for run, kind in ((update, "update"), (install, "install")):
        [log] = run.logs
        assert re.fullmatch(rf"{kind}-\d{{8}}-\d{{6}}\.log", log.name), log.name
        assert log.stat().st_mode & 0o777 == 0o600
        assert str(log) in run.out


def test_the_newest_ten_of_each_kind_are_kept(tmp: Path) -> None:
    logs = tmp / "log"
    logs.mkdir()
    for day in range(1, 13):
        (logs / f"install-202609{day:02d}-120000.log").write_text("old\n")
    (logs / "update-20260901-120000.log").write_text("old\n")
    h.run(tmp)
    installs = sorted(p.name for p in logs.glob("install-*.log"))
    assert len(installs) == 10 and "install-20260901-120000.log" not in installs and "install-20260902-120000.log" not in installs
    assert (logs / "update-20260901-120000.log").exists(), "the other kind is not counted"


def test_the_log_has_each_steps_begin_and_end_time(tmp: Path) -> None:
    log = h.run(tmp).log
    for n, name in STEP_NAMES.items():
        assert re.search(rf"^==== \[{n}/6\] .*: started at \d{{4}}-\d\d-\d\dT\d\d:\d\d:\d\dZ$", log, re.M), name
        assert re.search(rf"^==== \[{n}/6\] .*: done in \d+s at \d{{4}}-\d\d-\d\dT\d\d:\d\d:\d\dZ$", log, re.M), name


def test_an_update_shows_last_time_from_the_previous_log(tmp: Path) -> None:
    logs = tmp / "log"
    logs.mkdir()
    (logs / "install-20260901-120000.log").write_text("==== [5/6] Building the dashboard: done in 4m 51s at 2026-09-01T12:05:00Z\n")
    steps = h.STEPS_UPDATE + '\nstep_build() { sleep 0.4; }\n'
    run = h.run(tmp, steps, tty=True, update=True)
    assert "last time 4m 51s" in run.out


# ── The same words as the app ─────────────────────────────────────────────────────────────────────


def _bash_version(tree: Path, ref: str = "") -> str:
    text = INSTALL_TEXT.splitlines()
    start = text.index("balance_version() {")
    end = text.index("}", start)
    script = ("SUDO=''\n" + NO_SERVICE_USER + _git_pieces() + "\n".join(text[start : end + 1])
              + f'\nbalance_version "{tree}" {ref}\n')
    env = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null"}
    return subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=True, env=env).stdout.strip()


def _python_version(tree: Path) -> str:
    # The tree's own shipped base, as install.sh reads it, not this checkout's: a release bumping
    # APP_VERSION here must not change the base of every test tree (#2161).
    found = re.search(r'APP_VERSION = "([^"]+)"', (tree / "backend" / "app" / "core" / "version.py").read_text())
    assert found, tree
    code = (
        "import sys; from pathlib import Path; from app.core import version as v; "
        f"v._REPO_ROOT = Path({str(tree)!r}); print(v.resolve_app_version({found.group(1)!r}))"
    )
    env = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null"}
    return subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True, env=env,
                          cwd=h.REPO_ROOT / "backend").stdout.strip()


def _git(tree: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(tree), "-c", "user.name=t", "-c", "user.email=t@t", *args], check=True,
                   capture_output=True, env={**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null"})


def test_the_version_in_the_header_is_current_version_for_the_same_tree(tmp: Path) -> None:
    tree = tmp / "tree"
    (tree / "backend" / "app" / "core").mkdir(parents=True)
    (tree / "backend" / "app" / "core" / "version.py").write_text('APP_VERSION = "0.3.0"\n')
    _git(tmp, "init", "-q", "-b", "main", str(tree))
    _git(tree, "add", "-A")
    _git(tree, "commit", "-q", "-m", "one")
    assert _bash_version(tree) == _python_version(tree), "no tag: the commit-count form"
    _git(tree, "tag", "v0.3.0")
    assert _bash_version(tree) == _python_version(tree) == "0.3.0"
    _git(tree, "commit", "-q", "--allow-empty", "-m", "two")
    assert _bash_version(tree) == _python_version(tree)
    assert re.fullmatch(r"0\.3\.0\+1\.g[0-9a-f]+", _bash_version(tree))
    (tree / "backend" / "app" / "core" / "version.py").write_text('APP_VERSION = "0.3.0"  # edited\n')
    assert _bash_version(tree) == _python_version(tree)
    assert _bash_version(tree).endswith(".dirty")
    assert _bash_version(tree, "HEAD") == _bash_version(tree).removesuffix(".dirty"), "a commit has no edits"


def test_the_version_of_this_very_tree_is_the_apps() -> None:
    assert _bash_version(h.REPO_ROOT) == _python_version(h.REPO_ROOT)


@pytest.mark.parametrize("variant", ["install", "proxy", "no-tls"])
def test_the_three_lines_use_the_labels_of_settings_system(tmp: Path, variant: str) -> None:
    # At 79 columns, without the QR code, so a value is not cut beside it.
    run = _variant(tmp, variant, cols=79)
    assert run.screen is not None
    box = _flat(_box(run.screen))
    for key in ("reach", "https", "passkeyName"):
        assert SYSTEM[key] in box, SYSTEM[key]
    expected = {
        "install": [SYSTEM["reachDirect"], SYSTEM["httpsLocal"].split(",")[0], "balance.local"],
        "proxy": [SYSTEM["reachProxy"].replace("{proxies}", "10.0.0.5"), SYSTEM["httpsProxy"], SYSTEM["passkeyNameDerived"].split(":")[0]],  # balance:allow-host
        "no-tls": [SYSTEM["reachDirect"], SYSTEM["httpsNone"], SYSTEM["passkeyNameDerived"].split(":")[0]],
    }[variant]
    for value in expected:
        assert value in box, (value, box)


# ── No certificate explanation ────────────────────────────────────────────────────────────────────

EXPOSE = "Want a trusted certificate? Put Balance behind a reverse proxy:"


@pytest.mark.parametrize("variant", VARIANTS)
def test_no_certificate_explanation_and_the_expose_line_only_without_a_proxy(tmp: Path, variant: str) -> None:
    run = _variant(tmp, variant)
    assert run.screen is not None
    box = "\n".join(_box(run.screen)).lower()
    for word in ("fingerprint", "sha-256", "valid until", "expires", "install the certificate", "balance-local-ca.crt", "trust the local"):
        assert word not in box, word
    if variant == "proxy":
        assert EXPOSE.lower() not in box and "expose.md" not in box
    else:
        assert EXPOSE.lower() in box and "docs/self-hosting/expose.md" in box


def test_the_fingerprint_and_the_systemctl_commands_are_kept_for_the_log() -> None:
    steps = INSTALL_TEXT[INSTALL_TEXT.index("step_start() {") :]
    assert "SHA-256 fingerprint to compare" in steps and "Useful commands:" in steps


# ── The real step 1, and the lines the real steps put on screen ────────────────────────────────


def test_the_memory_check_runs_in_step_1_and_warns_on_screen(tmp: Path) -> None:
    lines = INSTALL_TEXT.splitlines()
    start = lines.index("step_check() {")
    end = lines.index("}", start)
    body = "\n".join(lines[start : end + 1])
    assert "# THE MINIMUM IS 3 GB of RAM" in body and "usable_mb" in body
    script, env = h.prepare(tmp, h.STEPS_INSTALL.replace("step_check() {", "step_check_stand_in() {"))
    stubs = tmp / "stubs"
    (stubs / "apt-get").write_text("#!/bin/bash\nexit 0\n")
    (stubs / "free").write_text('#!/bin/bash\necho "Mem: 2000 100 100"\necho "Swap: 0 0 0"\n')
    (stubs / "hostname").write_text('#!/bin/bash\n[[ "${1:-}" == -I ]] && echo "192.0.2.35" || echo home\n')
    (stubs / "git").write_text("#!/bin/bash\nexit 1\n")  # no network: the newest release stays unknown
    for stub in ("apt-get", "free", "hostname", "git"):
        (stubs / stub).chmod(0o755)
    env["PATH"] = f"{stubs}:/usr/bin:/bin"
    code, out = h.run_pipe(script, env)
    assert code == 0, out
    assert "2.0 GB of memory. Building the dashboard needs about 3 GB." in out


@pytest.mark.parametrize("update", [False, True])
def test_step_1_picks_the_repository_before_its_fetch(tmp: Path, update: bool) -> None:
    """#2043: the origin rule runs in the real step 1, before the header's fetch (the fetch and the
    rule are stand-ins that note when they ran; the rule itself is tested in test_install_remote_url.py)."""
    order = tmp / "order"
    spies = "".join(f'\n{fn}() {{ echo {fn} >> "{order}"; }}\n' for fn in
                    ("repo_url_from_existing_origin", "versions_for_install", "versions_for_update"))
    script, env = h.prepare(tmp, h.STEPS_INSTALL.replace("step_check() {", "step_check_stand_in() {") + spies, update=update)
    stubs = tmp / "stubs"
    (stubs / "apt-get").write_text("#!/bin/bash\nexit 0\n")
    (stubs / "hostname").write_text('#!/bin/bash\n[[ "${1:-}" == -I ]] && echo "192.0.2.35" || echo home\n')
    for stub in ("apt-get", "hostname"):
        (stubs / stub).chmod(0o755)
    code, out = h.run_pipe(script, env)
    assert code == 0, out
    fetch = "versions_for_update" if update else "versions_for_install"
    assert order.read_text().split() == ["repo_url_from_existing_origin", fetch]


def test_the_off_site_line_shows_once_on_a_new_installation(tmp: Path) -> None:
    lines = INSTALL_TEXT.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("if [ ! -e /etc/systemd/system/balance-backup-offsite.timer ]"))
    end = lines.index("fi", start + 1)
    block = "\n".join(lines[start : end + 1]).replace("/etc/systemd/system/", f"{tmp}/")
    for update, shown in (("false", True), ("true", False)):
        script = f'set -euo pipefail\nIS_UPDATE={update}\nlog_step() {{ :; }}\nui_note() {{ echo "NOTE $*"; }}\n' + block
        out = subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=True).stdout
        assert ("NOTE 6 plain Off-site backup is not set up: docs/self-hosting/backup-and-recovery.md" in out) is shown
        assert "docs/self-hosting/backup-and-recovery.md" in out, "the paragraph stays in the log"


def test_qrencode_is_installed_with_the_os_packages() -> None:
    packages = INSTALL_TEXT[INSTALL_TEXT.index('log_step "Install OS packages"') : INSTALL_TEXT.index('log_step "Check required tooling"')]
    assert re.search(r"\sqrencode\b", packages)


# ── What's new, from the release notes ────────────────────────────────────────────────────────


def test_every_release_note_opens_with_a_whats_new_list_the_installer_reads() -> None:
    lines = INSTALL_TEXT.splitlines()
    start = lines.index("whats_new_lines() {")
    fn = "\n".join(lines[start : lines.index("}", start) + 1])
    notes = sorted((h.REPO_ROOT / "docs" / "releases").glob("v*.md"))
    assert notes
    for note in notes:
        first = note.read_text(encoding="utf-8").splitlines()[0]
        assert first == "What's new", f"{note.name} starts with {first!r}"
        out = subprocess.run(["bash", "-c", fn + "\nwhats_new_lines"], input=note.read_text(encoding="utf-8"),
                             capture_output=True, text=True, check=True).stdout.splitlines()
        assert 1 <= len(out) <= 3, (note.name, out)
        assert all(len(f"  • {line}") <= 78 for line in out), "each fits beside its bullet in 80 columns"


# ── The header of an update: FROM → TO, and what it brings ────────────────────────────────────


def _fns(*names: str) -> str:
    lines = INSTALL_TEXT.splitlines()
    out = []
    for name in names:
        start = lines.index(f"{name}() {{")
        out.extend(lines[start : lines.index("}", start) + 1])
    return "\n".join(out) + "\n"


def _commit(tree: Path, message: str, files: dict[str, str] | None = None) -> None:
    for name, text in (files or {}).items():
        (tree / name).parent.mkdir(parents=True, exist_ok=True)
        (tree / name).write_text(text, encoding="utf-8")
    _git(tree, "add", "-A")
    _git(tree, "commit", "-q", "--allow-empty", "-m", message)


def _update_header(tmp: Path, upstream_tags: list[str], extra_commits: int, *, released: bool = True) -> dict[str, str]:
    """An installation on v0.3.0 (on its first commit, untagged, when not `released`), an upstream
    that moved on; the step-1 fetch and what it reads."""
    seed = tmp / "seed"
    _git(tmp, "init", "-q", "-b", "main", str(seed))
    _commit(seed, "one", {"backend/app/core/version.py": 'APP_VERSION = "0.3.0"\n'})
    if released:
        _git(seed, "tag", "v0.3.0")
    upstream = tmp / "upstream.git"
    _git(tmp, "clone", "-q", "--bare", str(seed), str(upstream))
    install = tmp / "opt-balance"
    _git(tmp, "clone", "-q", str(upstream), str(install))
    for tag in upstream_tags:
        notes = "What's new\n- First thing\n- Second thing\n- Third thing\n- A fourth, never shown\n\nMore.\n"
        _commit(seed, tag, {f"docs/releases/{tag}.md": notes})
        _git(seed, "tag", tag)
    for n in range(extra_commits):
        _commit(seed, f"later {n}")
    _git(seed, "push", "-q", "--tags", str(upstream), "main")
    script = (
        "set -euo pipefail\nSUDO=''\n"
        f"INSTALL_DIR='{install}'\nROOT_DIR='{tmp}/elsewhere'\nREPO_URL='{upstream}'\n"
        "REPO_URL_PERSISTED=https://github.com/meetbalance-app/balance\n"
        "FROM_VERSION='' TO_VERSION='' WHATS_LINK='' WHATS_MORE='' CHANGES_LINE=''\nWHATS_NEW=()\n"
        + NO_SERVICE_USER + _git_pieces()
        + _fns("balance_version", "repo_web_url", "whats_new_lines", "whats_new", "update_would_fetch", "versions_for_update",
               "newest_release_tag", "install_target")
        + "versions_for_update >/dev/null 2>&1\n"
        + 'printf "FROM=%s\\nTO=%s\\nLINK=%s\\nMORE=%s\\nCHANGES=%s\\n" "$FROM_VERSION" "$TO_VERSION" "$WHATS_LINK" "$WHATS_MORE" "$CHANGES_LINE"\n'
        + 'printf "NEW=%s\\n" "${WHATS_NEW[@]}"\n'
    )
    env = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_TERMINAL_PROMPT": "0"}
    out = subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=True, env=env).stdout
    found: dict[str, str] = {}
    for line in out.splitlines():
        key, _, value = line.partition("=")
        found[key] = f"{found[key]}|{value}" if key in found else value
    return found


def test_an_update_to_a_release_shows_its_whats_new_and_the_releases_it_skips(tmp: Path) -> None:
    found = _update_header(tmp, ["v0.3.1", "v0.3.2"], extra_commits=0)
    assert (found["FROM"], found["TO"]) == ("0.3.0", "0.3.2")
    assert found["NEW"] == "First thing|Second thing|Third thing", "three lines at most"
    assert found["LINK"] == "https://github.com/meetbalance-app/balance/releases/tag/v0.3.2"
    assert found["MORE"] == "and 1 earlier release"


def test_an_update_to_a_commit_says_how_many_changes_and_links_the_comparison(tmp: Path) -> None:
    """A repository without a release is followed on main (#2085): the header counts commits."""
    found = _update_header(tmp, [], extra_commits=12, released=False)
    assert re.fullmatch(r"0\.3\.1\+[0-9a-f]+", found["FROM"]), found["FROM"]
    assert re.fullmatch(r"0\.3\.13\+[0-9a-f]+", found["TO"]), found["TO"]
    assert found["CHANGES"] == f"12 changes since {found['FROM']}"
    assert re.fullmatch(r"https://github\.com/meetbalance-app/balance/compare/[0-9a-f]+\.\.\.[0-9a-f]+", found["LINK"])
    assert found["NEW"] == ""


def test_an_installation_on_the_newest_release_is_not_moved_by_commits_on_main(tmp: Path) -> None:
    """Installations follow the release tags (#2085): main moving on is no update until it is released."""
    found = _update_header(tmp, [], extra_commits=12)
    assert (found["FROM"], found["TO"]) == ("0.3.0", "0.3.0")
    assert found["CHANGES"] == "" and found["NEW"] == ""


def test_the_header_shows_from_and_to_and_says_when_a_run_only_repairs(tmp: Path) -> None:
    run = h.run(tmp, h.STEPS_UPDATE, tty=True, rows=40, update=True)
    assert run.screen is not None
    assert "  balance.  0.3.0 → 0.3.1" in run.screen.text()
    assert "  What's new" in run.screen.text()
    (tmp / "plain").mkdir()
    plain = h.run(tmp / "plain", h.STEPS_UPDATE, update=True, extra_env={"LANG": "C"})
    assert plain.out.startswith("balance. 0.3.0 -> 0.3.1\nUpdating on ")
    (tmp / "same").mkdir()
    same = h.run(tmp / "same", h.STEPS_UPDATE.replace("TO_VERSION=0.3.1", "TO_VERSION=0.3.0").replace("INSTALLED_VERSION=0.3.1", "INSTALLED_VERSION=0.3.0"), update=True)
    assert "Already on 0.3.0; this run repairs the installation." in same.out
    assert "Balance 0.3.0 is repaired (" in same.out
