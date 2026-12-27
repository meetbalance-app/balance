"""No reader that leaves early decides anything in install.sh, which runs under pipefail (#1894).

`set -euo pipefail` makes a pipeline fail when any command in it fails. A reader that stops at what
it wanted (`grep -q`, `head`) leaves its writer, if that is still writing, to die of SIGPIPE, and
the pipeline is false although the reader found its line: that is how `detect_update` called two
updates on production new installations on 1 October 2026 (test_installer_detects_an_update.py).
The same shape stood in three more places, and a `grep` that finds nothing fails such a pipeline
just the same:

- step 3's safe.directory check, `git config --get-all safe.directory | grep -qx`: a long list with
  the install's entry in it read as "not there", and every run added the entry once more (the
  check is gone since #2190: no step adds the entry, test_install_git_runs_as_the_service_user.py);
- step 4's `grep ENABLE_BANKING_REDIRECT_URL | head -1 | cut`: on a backend/.env without that line,
  the case the next line exists to handle, grep's "no match" ended the run;
- step 6's `sed -n 's/^DNS://p' names | head -n 1`: with a names file longer than a pipe holds,
  sed died of SIGPIPE and the run ended there.

Each runs here as install.sh has it, cut out of the file, under the installer's own shell options.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from tests import installer_screen_harness as h

LINES = h.INSTALL_SH.read_text(encoding="utf-8").splitlines()


def _from(prefix: str, *, contains: str = "") -> int:
    return next(i for i, line in enumerate(LINES) if line.startswith(prefix) and contains in line)


def _upto_fi(start: int) -> str:
    """From `start` to the first `fi` at column 0 after it."""
    return "\n".join(LINES[start : LINES.index("fi", start) + 1])


def _run(tmp: Path, body: str, *, path: str = "/usr/bin:/bin") -> subprocess.CompletedProcess[str]:
    script = tmp / "block.sh"
    script.write_text("set -euo pipefail\nSUDO=''\n" + body + "\n", encoding="utf-8")
    return subprocess.run(["bash", str(script)], capture_output=True, text=True, timeout=60, check=False,
                          env={"PATH": path, "HOME": str(tmp)})


# ── Step 4: the Enable Banking redirect ──────────────────────────────────────────────────────


def _redirect(tmp: Path, env_file: str) -> tuple[subprocess.CompletedProcess[str], str]:
    backend = tmp / "backend"
    backend.mkdir()
    (backend / ".env").write_text(env_file, encoding="utf-8")
    helper = [
        line
        for name in ("env_write", "set_or_append_env", "env_value", "env_last")
        if f"{name}() {{" in LINES
        for line in LINES[LINES.index(f"{name}() {{") : LINES.index("}", LINES.index(f"{name}() {{")) + 1]
    ]
    block = _upto_fi(_from('current_redirect="$('))
    done = _run(tmp, f"SUDO=''\nBACKEND_DIR={backend}\nFRONTEND_HOST=192.0.2.35\nFRONTEND_PORT=3000\n" + "\n".join(helper) + "\n" + block)
    return done, (backend / ".env").read_text(encoding="utf-8")


def test_a_backend_env_without_the_redirect_line_gets_the_default(tmp_path: Path) -> None:
    done, env = _redirect(tmp_path, "ENVIRONMENT=production\n")
    assert done.returncode == 0, done.stderr
    assert "ENABLE_BANKING_REDIRECT_URL=http://192.0.2.35:3000/api/v1/sync/callback" in env.splitlines(), env


def test_an_operators_redirect_is_kept(tmp_path: Path) -> None:
    done, env = _redirect(tmp_path, "ENABLE_BANKING_REDIRECT_URL=https://bank.example.org/api/v1/sync/callback\n")
    assert done.returncode == 0, done.stderr
    assert env == "ENABLE_BANKING_REDIRECT_URL=https://bank.example.org/api/v1/sync/callback\n"


# ── Step 6: the certificate's name ───────────────────────────────────────────────────────────


def _tls_name(tmp: Path, names: list[str]) -> subprocess.CompletedProcess[str]:
    (tmp / "names").write_text("".join(f"{n}\n" for n in names), encoding="utf-8")
    line = LINES[_from('  TLS_NAME="$(', contains="$TLS_DIR/names")]
    return _run(tmp, f"TLS_DIR={tmp}\n{line}\nprintf '%s\\n' \"$TLS_NAME\"")


def test_the_first_dns_name_of_a_names_file_longer_than_a_pipe_holds(tmp_path: Path) -> None:
    done = _tls_name(tmp_path, ["DNS:balance.local", *(f"DNS:alt{i}.balance.local" for i in range(50000)), "IP:192.0.2.35"])
    assert done.returncode == 0, done.stderr
    assert done.stdout == "balance.local\n"


def test_the_first_dns_name_of_a_names_file(tmp_path: Path) -> None:
    done = _tls_name(tmp_path, ["IP:192.0.2.35", "DNS:balance.local", "DNS:home.local"])
    assert done.returncode == 0, done.stderr
    assert done.stdout == "balance.local\n"
