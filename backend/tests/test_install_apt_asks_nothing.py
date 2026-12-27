"""The installer's apt runs ask nothing, so no question waits unseen behind the spinner (#1894).

Since #1894 what the installer's commands print goes to the log, while stdin stays the terminal it
was started from (`sudo bash /opt/balance/install.sh`, docs/self-hosting/updating.md). An apt run
that asks — dpkg about a config file the admin edited ("*** sudoers (Y/I/N/O/D/Z) [default=N] ?"),
debconf (tzdata's area), needrestart (which services to restart) — wrote its question into the log
and waited for an answer from the terminal, with nothing on screen but a turning spinner.

These tests run the REAL apt calls (step 2's OS packages, and Playwright's install-deps in
scripts/install_pdf_renderer_deps.sh, which the build step runs) the way the installer runs them: a
terminal on stdin and the output in a pipe. A stand-in `sudo` resets the environment as sudo's
env_reset does, and a stand-in `apt-get` (`node` for Playwright) records what it was started with.
Before the fix every call reached apt with the terminal on stdin and no DEBIAN_FRONTEND.
"""

from __future__ import annotations

import os
import pty
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.test_install_remote_url import INSTALL_SH, _block

BASH = shutil.which("bash") or "/bin/bash"
PDF_DEPS = INSTALL_SH.parent / "scripts" / "install_pdf_renderer_deps.sh"


def _stub(path: Path, body: str) -> None:
    path.write_text(f"#!{BASH}\n{body}", encoding="utf-8")
    path.chmod(0o755)


def _stubs(tmp_path: Path, *tools: str) -> Path:
    """Stand-ins only, plus the tools named: no real apt-get, sudo or node is on the PATH."""
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    for tool in ("env", *tools):
        found = shutil.which(tool)
        assert found, f"{tool} is not installed"
        (stubs / tool).symlink_to(found)
    # sudo as it runs a command for a user who may: its options dropped and the environment reset
    # (env_reset, sudo's default), so a variable set in front of `sudo` never reaches the command.
    _stub(stubs / "sudo", 'while [[ "${1:-}" == -* ]]; do shift; done\nexec env -i PATH="$PATH" HOME="$HOME" "$@"\n')
    return stubs


def _recorder(path: Path, log: Path) -> None:
    """A command that records the two variables that keep debconf and needrestart from asking,
    whether its stdin is a terminal a question could wait on, and its arguments."""
    _stub(path, "if [ -t 0 ]; then terminal=yes; else terminal=no; fi\n"
          f'printf "%s|%s|%s|%s\\n" "${{DEBIAN_FRONTEND:-}}" "${{NEEDRESTART_MODE:-}}" "$terminal" "$*" >> "{log}"\n')


def _calls(log: Path) -> list[dict[str, str]]:
    rows = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
    return [dict(zip(("frontend", "needrestart", "terminal", "args"), row.split("|", 3), strict=True)) for row in rows]


def _on_a_terminal(script: Path, stubs: Path, home: Path) -> subprocess.CompletedProcess[str]:
    """Run `script` as the installer runs its steps: stdin a terminal, stdout and stderr a pipe."""
    master, slave = pty.openpty()
    try:
        return subprocess.run(
            [BASH, str(script)], stdin=slave, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            env={"PATH": str(stubs), "HOME": str(home)}, text=True, timeout=60, check=False,
        )
    finally:
        os.close(slave)
        os.close(master)


def _asks_nothing(call: dict[str, str]) -> None:
    assert call["frontend"] == "noninteractive", call
    assert call["needrestart"] in ("a", "l"), call  # automatic or list: the two modes that never ask
    assert call["terminal"] == "no", call


@pytest.mark.parametrize("sudo", ["", "sudo"], ids=["as-root", "through-sudo"])
def test_the_os_packages_are_installed_without_a_question(tmp_path: Path, sudo: str) -> None:
    text = INSTALL_SH.read_text(encoding="utf-8")
    block = text[text.index('log_step "Install OS packages"') : text.index('log_step "Check required tooling"')]
    # Before the fix there is no helper and the block calls apt-get itself; the test then fails on
    # what apt-get received rather than on the cut.
    helper = _block("apt_get() {", "}") if "\napt_get() {\n" in text else ""
    stubs = _stubs(tmp_path)
    log = tmp_path / "apt.log"
    _recorder(stubs / "apt-get", log)
    script = tmp_path / "os-packages.sh"
    script.write_text(f'set -euo pipefail\nSUDO="{sudo}"\n' + _block("log_step() {", "}") + helper + block, encoding="utf-8")

    done = _on_a_terminal(script, stubs, tmp_path)

    assert done.returncode == 0, done.stdout
    calls = _calls(log)
    assert len(calls) == 2, calls
    assert "update" in calls[0]["args"].split() and "install" in calls[1]["args"].split()
    for call in calls:
        _asks_nothing(call)
        # dpkg's question about an edited config file is answered by no variable, only by these.
        assert "Dpkg::Options::=--force-confdef" in call["args"].split(), call
        assert "Dpkg::Options::=--force-confold" in call["args"].split(), call


def test_no_apt_run_in_the_installer_goes_around_the_helper() -> None:
    """The Node.js block updates and installs too (test_install_node_source.py runs that block)."""
    bare = [line.strip() for line in INSTALL_SH.read_text(encoding="utf-8").splitlines()
            if re.match(r"\s*(?:\$\{SUDO\}\s+)?apt-get\s", line)]
    assert bare == [], bare


def test_playwrights_apt_run_asks_nothing(tmp_path: Path) -> None:
    """A Chromium that misses libraries sends the script to `playwright install-deps`, which runs
    apt-get with the environment and stdin it inherits."""
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    shutil.copy(PDF_DEPS, scripts / PDF_DEPS.name)
    cli = tmp_path / "frontend" / "node_modules" / "playwright" / "cli.js"
    cli.parent.mkdir(parents=True)
    cli.write_text("", encoding="utf-8")
    browser = tmp_path / "frontend" / ".playwright-browsers" / "chromium-1" / "chrome-linux" / "chrome"
    browser.parent.mkdir(parents=True)
    browser.write_text("", encoding="utf-8")
    stubs = _stubs(tmp_path, "dirname", "grep", "id", "mkdir")
    log = tmp_path / "node.log"
    _recorder(stubs / "node", log)
    _stub(stubs / "ldd", "echo 'libgbm.so.1 => not found'\n")

    done = _on_a_terminal(scripts / PDF_DEPS.name, stubs, tmp_path)

    assert done.returncode == 0, done.stdout
    deps = [call for call in _calls(log) if call["args"].endswith("install-deps chromium")]
    assert len(deps) == 1, done.stdout
    _asks_nothing(deps[0])
