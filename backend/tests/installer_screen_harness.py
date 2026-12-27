"""Run install.sh's real `main` with stubbed steps, in a pipe or in a terminal, and read the screen.

The harness of #1894. install.sh runs everything from `main`, called on its last line; a test takes
the script, points its log directory into the test's own directory, defines stand-ins for the six
step functions after the real ones (so the real `main`, `run_step`, the screen, the log and the
boxes all run), and calls `main` itself. The stand-ins print what a step would print and set what a
step would set, or fail the way a step fails.

A terminal is a pseudo-terminal of a given size, and `Screen` plays it back the way a terminal
would: the cursor movements, the clearing, the autowrap at the right edge, and which text was drawn
bold or in which colour. That is how the tests can say "nothing was drawn past the right edge" or
"only the running step was bold" about what a user would have seen, rather than about the bytes.

Not `bash install.sh`: the suite refuses any process that names the installer (conftest.py), so the
script runs as a copy under another name, which is also how the log directory is moved.
"""

from __future__ import annotations

import fcntl
import os
import pty
import re
import select
import struct
import subprocess
import termios
from dataclasses import dataclass, field
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
INSTALL_SH = Path(os.environ.get("INSTALL_SH_UNDER_TEST") or REPO_ROOT / "install.sh")
LOG_DIR = "/var/log/balance"
# Where an installation leaves its marks, which `detect_update` reads: the unit files, and the
# installation with its backend/.env and its database. Both are moved into the test's directory
# (UNITS and INSTALL below), so a run on a box that runs Balance reads neither that box's units nor
# its backend/.env, and a test makes an installation by writing there the marks it wants.
UNIT_DIR = "/etc/systemd/system/"
INSTALL_DIR_LINE = 'INSTALL_DIR="/opt/balance"'
UNITS = "systemd"
INSTALL = "opt-balance"

# The QR code a stand-in qrencode draws: the size the real one draws for https://balance.local:3000
# (version 2, margin 2: 29 columns, 15 rows), so the box is measured at the size it really has.
QR_ROWS = ["█" * 29] + ["██ ▄▄▄▄▄ █▀▄▀ █▀ ███ ▄▄▄▄▄ ██"] * 12 + ["█" * 29, "▀" * 29]

# Steps that succeed, as a fresh install's would: what they set is what the real ones set.
STEPS_INSTALL = r"""
step_check() {
  echo "check: apt-get found"
  HOST_IP=192.0.2.35 FRONTEND_HOST=192.0.2.35 usable_mb=8000
  NEWEST_RELEASE=0.3.1
  STEP_NAME[3]="Downloading Balance 0.3.1"
}
step_tools() { echo "Reading package lists... Done"; }
step_download() { echo "Cloning into '/opt/balance'..."; INSTALLED_VERSION=0.3.1; STEP_NAME[3]="Downloading Balance 0.3.1"; }
step_database() { echo "INFO  [alembic.runtime.migration] Running upgrade"; MIGRATED=1; }
step_build() { echo "> next build"; echo "   Creating an optimized production build ..."; }
step_start() {
  echo "==> HTTPS for the dashboard"
  TLS_NAME=balance.local TLS_PROXIES="" TLS_PASSKEYS=0 TLS_PASSKEY_NAME="set to balance.local (there are no passkeys yet)"
  RESTARTED=1
  ui_note 6 plain "Off-site backup is not set up: docs/self-hosting/backup-and-recovery.md"
}
"""

STEPS_UPDATE = r"""
step_check() {
  echo "check: apt-get found"
  HOST_IP=192.0.2.35 FRONTEND_HOST=192.0.2.35 usable_mb=8000
  FROM_VERSION=0.3.0 TO_VERSION=0.3.1
  WHATS_NEW=("Country and time zone are a setting of their own" "Bank statements in OFX and QFX can be imported" "Banks in the US and Canada connect through SimpleFIN Bridge")
  WHATS_LINK=https://github.com/meetbalance-app/balance/releases/tag/v0.3.1
  STEP_NAME[3]="Downloading Balance 0.3.1"
}
step_tools() { echo "Reading package lists... Done"; }
step_download() {
  echo "Fetching origin"
  SNAPSHOT_PATH=/opt/balance/backend/data/backups/pre-upgrade/balance_20261001T143205Z.db
  INSTALLED_VERSION=0.3.1
  ui_note 3 plain "A copy of your data was made first (backups/pre-upgrade)."
}
step_database() { echo "INFO  [alembic.runtime.migration] Running upgrade"; MIGRATED=1; }
step_build() { echo "> next build"; }
step_start() {
  TLS_NAME=balance.local TLS_PROXIES="" TLS_PASSKEYS=2 TLS_PASSKEY_NAME="left empty, because 2 passkeys exist"
  RESTARTED=1
}
"""


@dataclass
class Run:
    code: int
    out: str
    log_dir: Path
    tmp: Path
    screen: Screen | None = None

    @property
    def logs(self) -> list[Path]:
        return sorted(self.log_dir.glob("*.log")) if self.log_dir.exists() else []

    @property
    def log(self) -> str:
        found = self.logs
        assert found, f"no log in {self.log_dir}"
        return max(found, key=lambda p: p.stat().st_mtime).read_text(encoding="utf-8", errors="replace")


def _stub(path: Path, body: str) -> None:
    path.write_text("#!/bin/bash\n" + body, encoding="utf-8")
    path.chmod(0o755)


def prepare(
    tmp: Path,
    steps: str,
    *,
    update: bool = False,
    env_file: str = "TLS_CERT_FILE=/etc/balance/tls/server.crt\nWEBAUTHN_RP_ID=balance.local\n",
    qrencode: bool = True,
    script_text: str | None = None,
) -> tuple[Path, dict[str, str]]:
    """The script under test, with `steps` defined after the real steps, and its environment."""
    text = script_text if script_text is not None else INSTALL_SH.read_text(encoding="utf-8")
    # A script that does not run from `main` (the installer before #1894) would run its own body,
    # top to bottom, on this machine, before any stand-in: it is never started.
    if "\nmain() {" not in text:
        pytest.fail("the installer under test does not run from main(): nothing of it is started")
    text = text.replace(LOG_DIR, str(tmp / "log")).replace(UNIT_DIR, f"{tmp / UNITS}/")
    text = text.replace(INSTALL_DIR_LINE, f'INSTALL_DIR="{tmp / INSTALL}"')
    body = text.rstrip()
    if body.endswith('main "$@"'):
        body = body[: -len('main "$@"')]
    script = tmp / "installer-under-test.sh"
    script.write_text(body + "\n" + steps + '\nmain "$@"\n', encoding="utf-8")
    stubs = tmp / "stubs"
    stubs.mkdir(exist_ok=True)
    # sudo as a pass-through: a suite run by a user (CI) must not reach the host's sudo.
    _stub(stubs / "sudo", 'while [[ "${1:-}" == -* ]]; do [[ "$1" == -v ]] && exit 0; shift; done\nexec "$@"\n')
    _stub(
        stubs / "systemctl",
        ('[[ "${1:-}" == list-unit-files ]] && echo "balance.service enabled enabled"\n' if update else "") + "exit 0\n",
    )
    if qrencode:
        _stub(stubs / "qrencode", "cat <<'QR'\n" + "\n".join(QR_ROWS) + "\nQR\n")
    # No service user, whatever the host has (#2190): a box that runs Balance has one, and the run
    # would then hand the test's tree to it and run git as it. A test that wants one stubs `id` itself.
    _stub(stubs / "id", 'if [ "$*" = "-u balance" ]; then exit 1; fi\nexec /usr/bin/id "$@"\n')
    (tmp / "backend").mkdir(exist_ok=True)
    (tmp / "backend" / ".env").write_text(env_file, encoding="utf-8")
    env = {
        "PATH": f"{stubs}:/usr/local/bin:/usr/bin:/bin",
        "HOME": str(tmp),
        "LANG": "C.UTF-8",
        "TERM": "xterm-256color",
    }
    return script, env


def run_pipe(script: Path, env: dict[str, str], *args: str, stdin: str | None = None) -> tuple[int, str]:
    """Without a terminal: stdout and stderr together, as a CI log has them."""
    done = subprocess.run(
        ["bash", str(script), *args], env=env, input=stdin if stdin is not None else "",
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=120, check=False,
    )
    return done.returncode, done.stdout


def run_pty(script: Path, env: dict[str, str], *args: str, rows: int = 24, cols: int = 80) -> tuple[int, str]:
    """In a terminal of `rows` x `cols`; returns the exit code and every byte drawn, decoded."""
    master, slave = pty.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
    attrs = termios.tcgetattr(slave)
    attrs[1] &= ~termios.ONLCR  # the bytes as the script wrote them: no \r added before each \n
    termios.tcsetattr(slave, termios.TCSANOW, attrs)
    proc = subprocess.Popen(  # noqa: S603 — bash and the test's own copy of the script
        ["bash", str(script), *args], stdin=subprocess.DEVNULL, stdout=slave, stderr=slave,
        env=env, start_new_session=True,
    )
    os.close(slave)
    chunks: list[bytes] = []
    while True:
        ready, _, _ = select.select([master], [], [], 60)
        if not ready:
            break
        try:
            chunk = os.read(master, 65536)
        except OSError:
            break
        if not chunk:
            break
        chunks.append(chunk)
    proc.wait(timeout=60)
    os.close(master)
    return proc.returncode, b"".join(chunks).decode("utf-8", errors="replace")


def run(
    tmp: Path, steps: str = STEPS_INSTALL, *args: str, tty: bool = False, rows: int = 24, cols: int = 80,
    extra_env: dict[str, str] | None = None, update: bool = False,
    env_file: str = "TLS_CERT_FILE=/etc/balance/tls/server.crt\nWEBAUTHN_RP_ID=balance.local\n",
) -> Run:
    script, env = prepare(tmp, steps, update=update, env_file=env_file)
    env.update(extra_env or {})
    if tty:
        code, out = run_pty(script, env, *args, rows=rows, cols=cols)
        screen = Screen(rows, cols)
        screen.feed(out)
        return Run(code, out, tmp / "log", tmp, screen)
    code, out = run_pipe(script, env, *args)
    return Run(code, out, tmp / "log", tmp)


# ── A terminal, played back ───────────────────────────────────────────────────────────────────

_CSI = re.compile(r"\x1b\[([0-9;?]*)([A-Za-z])")
_OSC = re.compile(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")


@dataclass
class Screen:
    """A terminal of `rows` x `cols` with scrollback: enough of xterm for what install.sh draws."""

    rows: int
    cols: int
    lines: list[list[str]] = field(default_factory=list)
    bolds: list[list[bool]] = field(default_factory=list)
    top: int = 0  # index in `lines` of the screen's first row
    row: int = 0
    col: int = 0
    pending_wrap: bool = False
    wraps: int = 0
    wrap_rows: list[int] = field(default_factory=list)
    bold: bool = False
    bold_runs: list[str] = field(default_factory=list)
    sgr_seen: set[str] = field(default_factory=set)
    glyph_columns: dict[str, set[int]] = field(default_factory=dict)
    _bold_run: str = ""

    def __post_init__(self) -> None:
        self.lines = [[" "] * self.cols for _ in range(self.rows)]
        self.bolds = [[False] * self.cols for _ in range(self.rows)]

    def _line(self) -> list[str]:
        return self.lines[self.top + self.row]

    def _clear(self, index: int, start: int = 0) -> None:
        for c in range(start, self.cols):
            self.lines[index][c] = " "
            self.bolds[index][c] = False

    def _down(self) -> None:
        if self.row == self.rows - 1:
            self.lines.append([" "] * self.cols)
            self.bolds.append([False] * self.cols)
            self.top += 1
        else:
            self.row += 1

    def _end_bold_run(self) -> None:
        if self._bold_run.strip():
            self.bold_runs.append(self._bold_run.strip())
        self._bold_run = ""

    def _sgr(self, params: str) -> None:
        codes = params.split(";") if params else ["0"]
        i = 0
        while i < len(codes):
            code = codes[i] or "0"
            self.sgr_seen.add(code if code != "38" else ";".join(codes[i : i + 5]))
            if code == "38":
                i += 5
                continue
            if code in ("0", "22"):
                self.bold = False
                self._end_bold_run()
            elif code == "1":
                self.bold = True
            i += 1

    def _put(self, ch: str) -> None:
        if self.pending_wrap:
            self.wraps += 1
            self.wrap_rows.append(self.top + self.row)
            self.pending_wrap = False
            self.col = 0
            self._down()
        self._line()[self.col] = ch
        self.bolds[self.top + self.row][self.col] = self.bold
        self.glyph_columns.setdefault(ch, set()).add(self.col)
        if self.bold:
            self._bold_run += ch
        if self.col == self.cols - 1:
            self.pending_wrap = True
        else:
            self.col += 1

    def feed(self, data: str) -> None:
        i = 0
        while i < len(data):
            ch = data[i]
            if ch == "\x1b":
                osc = _OSC.match(data, i)
                if osc:
                    i = osc.end()
                    continue
                csi = _CSI.match(data, i)
                if csi:
                    self._csi(csi.group(1), csi.group(2))
                    i = csi.end()
                    continue
                i += 2
                continue
            if ch == "\n":
                self.pending_wrap = False
                self.col = 0  # the scripts write \n where a terminal with ONLCR would add \r
                self._down()
                if self.bold:
                    self._end_bold_run()
            elif ch == "\r":
                self.pending_wrap = False
                self.col = 0
            elif ch >= " ":
                self._put(ch)
            i += 1

    def _csi(self, params: str, final: str) -> None:
        n = int(params) if params.isdigit() else 1
        if final == "m":
            self._sgr(params)
        elif final == "A":
            self.row = max(0, self.row - n)
            self.pending_wrap = False
        elif final == "B":
            self.row = min(self.rows - 1, self.row + n)
            self.pending_wrap = False
        elif final == "K":
            self._clear(self.top + self.row, self.col)
        elif final == "J":
            self._clear(self.top + self.row, self.col)
            for r in range(self.top + self.row + 1, len(self.lines)):
                self._clear(r)

    def bold_now(self) -> list[str]:
        """The text drawn bold that is still on the terminal, run by run."""
        runs: list[str] = []
        for line, bolds in zip(self.lines, self.bolds, strict=True):
            run = ""
            for ch, bold in zip(line, bolds, strict=True):
                if bold:
                    run += ch
                elif run:
                    runs.append(run.strip())
                    run = ""
            if run:
                runs.append(run.strip())
        return [r for r in runs if r]

    def text(self) -> list[str]:
        """Every row the terminal holds, scrollback first, without trailing spaces."""
        rows = ["".join(line).rstrip() for line in self.lines]
        while rows and not rows[-1]:
            rows.pop()
        return rows
