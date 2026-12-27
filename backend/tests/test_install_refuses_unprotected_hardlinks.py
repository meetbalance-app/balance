"""No root `chown -R` over the tree where the service user could name a root file in it (#2190, item 8).

`chown` changes a file under every name it has. With `fs.protected_hardlinks` at 0 a user may make a
hard link to a file it does not own, so the service user could put a second name for a root file
(`/etc/shadow`) in its tree, and the next root `chown -R` over the tree handed that file to it: the
hardening step's `do_chown`, step 4's hand-over, step 3's hand-back of the repository, and the
header's chown of `.git` (#1894). The installer now stops at step 1 while the setting is not 1, and
the hardening step before its `chown -R`, and both say so in words.

Both read the setting from a path the test points at a file of its own, as from /proc.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.test_install_remote_url import INSTALL_SH

REPO = Path(__file__).resolve().parents[2]
HARDEN_SH = REPO / "scripts" / "migrate_to_hardened_service.sh"
BASH = shutil.which("bash") or "/bin/bash"


def _function(path: Path, name: str) -> str:
    lines = path.read_text(encoding="utf-8").splitlines()
    start = lines.index(f"{name}() {{")
    return "\n".join(lines[start : lines.index("}", start) + 1]) + "\n"


def _setting(tmp_path: Path, value: str | None) -> Path:
    fake = tmp_path / "proc" / "protected_hardlinks"
    fake.parent.mkdir()
    if value is not None:
        fake.write_text(value + "\n", encoding="utf-8")
    return fake


def _step_1(tmp_path: Path, fake: Path) -> subprocess.CompletedProcess[str]:
    """install.sh's step 1, its helpers stood in for, on a box with apt-get."""
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    (stubs / "apt-get").write_text(f"#!{BASH}\nexit 0\n", encoding="utf-8")
    (stubs / "apt-get").chmod(0o755)
    script = (
        "set -euo pipefail\nSUDO=''\nIS_UPDATE=false\nNEWEST_RELEASE=''\nSTEP_NAME=()\n"
        f"PROTECTED_HARDLINKS='{fake}'\n"
        "log_step() { :; }\nui_note() { :; }\nresolve_frontend_host() { echo 192.0.2.35; }\n"
        "repo_url_from_existing_origin() { :; }\ngit_credential_open() { :; }\nversions_for_install() { :; }\nversions_for_update() { :; }\n"
        f"named_bundle_unverifiable() {{ return 1; }}\nINSTALL_DIR='{tmp_path / 'opt-balance'}'\n"
        + _function(INSTALL_SH, "step_check")
        + "step_check\necho REACHED\n"
    )
    return subprocess.run([BASH, "-c", script], env={**os.environ, "PATH": f"{stubs}:{os.environ['PATH']}"},
                          capture_output=True, text=True, timeout=60, check=False)


@pytest.mark.parametrize(("value", "says"), [("0", "is 0"), (None, "could not be read")], ids=["off", "unreadable"])
def test_the_installer_stops_at_step_1_while_hard_links_are_not_protected(tmp_path: Path, value: str | None, says: str) -> None:
    """The issue's proof, for the installer: the setting read from a fake /proc path."""
    done = _step_1(tmp_path, _setting(tmp_path, value))

    assert done.returncode != 0 and "REACHED" not in done.stdout, "step 1 went on"
    assert "fs.protected_hardlinks" in done.stderr and says in done.stderr, done.stderr
    assert "sysctl" in done.stderr, "it says how to turn it on"


def test_the_installer_goes_on_where_hard_links_are_protected(tmp_path: Path) -> None:
    done = _step_1(tmp_path, _setting(tmp_path, "1"))

    assert done.returncode == 0 and "REACHED" in done.stdout, done.stderr


def _do_chown(tmp_path: Path, fake: Path) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    """The hardening step's do_chown, with chown and the service user's runs written to a log."""
    calls = tmp_path / "calls.log"
    app = tmp_path / "app"
    (app / "backend").mkdir(parents=True)
    script = (
        "set -euo pipefail\n"
        f"APP_DIR='{app}'\nSERVICE_USER=balance\nSERVICE_GROUP=balance\nPROTECTED_HARDLINKS='{fake}'\n"
        'log() { echo "[harden] $*"; }\n'
        f'runroot() {{ echo "root $*" >> "{calls}"; }}\nas_service() {{ echo "balance $*" >> "{calls}"; }}\n'
        + _function(HARDEN_SH, "do_chown")
        + "do_chown\necho REACHED\n"
    )
    done = subprocess.run([BASH, "-c", script], capture_output=True, text=True, timeout=60, check=False)
    return done, calls.read_text(encoding="utf-8").splitlines() if calls.exists() else []


def test_the_hardening_step_chowns_nothing_while_hard_links_are_not_protected(tmp_path: Path) -> None:
    """The issue's proof, for the hardening step."""
    done, calls = _do_chown(tmp_path, _setting(tmp_path, "0"))

    assert not [c for c in calls if c.startswith("root chown")], f"root chowned the tree: {calls}"
    assert done.returncode != 0 and "REACHED" not in done.stdout
    assert "fs.protected_hardlinks" in done.stderr and "is 0" in done.stderr, done.stderr


def test_the_hardening_step_chowns_where_hard_links_are_protected(tmp_path: Path) -> None:
    done, calls = _do_chown(tmp_path, _setting(tmp_path, "1"))

    assert done.returncode == 0 and "REACHED" in done.stdout, done.stderr
    assert any(c.startswith("root chown -R balance:balance") for c in calls), calls
