"""The hardening step changes the frontend's settings file it opened, never what a name points at (#2190, item 1).

`ensure_frontend_env` in `scripts/migrate_to_hardened_service.sh` runs after `do_chown` has given
`backend/` to the service user, and as root it ran `chown balance:balance-frontend` and `chmod 0640`
on `backend/.env.frontend`. Both follow a link: one the service user put at that name to
`/etc/shadow` handed that file to the user, readable and writable. A second hard link to a root file
is the same file under another name. The step now opens the name without following a link, refuses
anything but a regular file with one name, and changes the file it opened.

As root the files belong to `nobody`/`nogroup`, as the service user's would; without root they are
the test user's own, and a chmod through the link still shows.
"""

from __future__ import annotations

import grp
import os
import pwd
import shutil
import stat
import subprocess
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
HARDEN_SH = REPO / "scripts" / "migrate_to_hardened_service.sh"
BASH = shutil.which("bash") or "/bin/bash"


def _function(name: str) -> str:
    lines = HARDEN_SH.read_text(encoding="utf-8").splitlines()
    start = lines.index(f"{name}() {{")
    return "\n".join(lines[start : lines.index("}", start) + 1]) + "\n"


def _owner() -> tuple[str, str]:
    """Whom the file is for: the service user's stand-in as root, else the test user."""
    if os.geteuid() == 0:
        return pwd.getpwuid(65534).pw_name, grp.getgrgid(65534).gr_name
    return pwd.getpwuid(os.geteuid()).pw_name, grp.getgrgid(os.getegid()).gr_name


def _run(env_file: Path, cwd: Path) -> subprocess.CompletedProcess[str]:
    """`ensure_frontend_env` cut from the script; `sudo -n` runs what it is given, as on a box where
    the installer's user has sudo (a suite run as a user must not reach the host's sudo)."""
    user, group = _owner()
    stubs = cwd / "stubs"
    stubs.mkdir(exist_ok=True)
    (stubs / "sudo").write_text(f'#!{BASH}\n[ "$1" = -n ] && shift\nexec "$@"\n', encoding="utf-8")
    (stubs / "sudo").chmod(0o755)
    script = (
        "set -euo pipefail\n"
        f'FRONTEND_ENV_FILE="{env_file}"\nSERVICE_USER="{user}"\nFRONTEND_GROUP="{group}"\n'
        'log() { echo "[harden] $*"; }\n' + _function("runroot") + _function("ensure_frontend_env") + "ensure_frontend_env\n"
    )
    return subprocess.run(
        [BASH, "-c", script], cwd=cwd, env={"PATH": f"{stubs}:{os.environ['PATH']}", "HOME": str(cwd)},
        capture_output=True, text=True, timeout=60, check=False,
    )


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.lstat().st_mode)


@pytest.fixture
def sandbox() -> Iterator[Path]:
    root = Path(tempfile.mkdtemp(prefix="balance-frontend-env-"))
    try:
        root.chmod(0o755)
        (root / "backend").mkdir()
        (root / "outside").mkdir(mode=0o755)
        yield root
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_a_link_at_the_name_leaves_the_file_it_names_alone_and_stops_the_step(sandbox: Path) -> None:
    """The issue's proof: a link at `backend/.env.frontend` to a file root keeps at 0600."""
    victim = sandbox / "outside" / "shadow"
    victim.write_text("root's\n", encoding="utf-8")
    victim.chmod(0o600)
    before = victim.stat()
    env_file = sandbox / "backend" / ".env.frontend"
    env_file.symlink_to(victim)

    proc = _run(env_file, sandbox)

    after = victim.stat()
    assert (after.st_uid, after.st_gid) == (before.st_uid, before.st_gid), "the file the link names changed hands"
    assert _mode(victim) == 0o600, "the file the link names changed its mode"
    assert proc.returncode != 0, "the step went on past a link"
    assert "symbolic link" in proc.stderr, proc.stderr
    assert env_file.is_symlink(), "the link is left for the operator to see"


def test_a_link_that_names_nothing_yet_makes_no_file_there(sandbox: Path) -> None:
    """A dangling link: `[[ ! -e ]]` was true for it, and root's `install` made the file it names."""
    target = sandbox / "outside" / "made-by-root"
    env_file = sandbox / "backend" / ".env.frontend"
    env_file.symlink_to(target)

    proc = _run(env_file, sandbox)

    assert not target.exists(), "root made the file the link names"
    assert proc.returncode != 0, "the step went on past a link"
    assert "symbolic link" in proc.stderr, proc.stderr


def test_a_second_name_of_another_file_is_refused(sandbox: Path) -> None:
    """A hard link: the same file under the name, so a chown of it is a chown of that file."""
    victim = sandbox / "outside" / "shadow"
    victim.write_text("root's\n", encoding="utf-8")
    victim.chmod(0o600)
    before = victim.stat()
    env_file = sandbox / "backend" / ".env.frontend"
    os.link(victim, env_file)

    proc = _run(env_file, sandbox)

    after = victim.stat()
    assert (after.st_uid, after.st_gid, _mode(victim)) == (before.st_uid, before.st_gid, 0o600), "the other file changed"
    assert proc.returncode != 0, "the step went on past a second name"
    assert "hard link" in proc.stderr, proc.stderr


def test_a_regular_file_and_a_missing_one_get_the_frontend_s_group_and_0640(sandbox: Path) -> None:
    """Without a link the step does what it did: the backend's user writes, the frontend's group reads."""
    user, group = _owner()
    present = sandbox / "backend" / ".env.frontend"
    present.write_text("EXPOSE_HOST=0.0.0.0\n", encoding="utf-8")
    present.chmod(0o600)

    proc = _run(present, sandbox)

    assert proc.returncode == 0, proc.stderr
    assert (pwd.getpwuid(present.stat().st_uid).pw_name, grp.getgrgid(present.stat().st_gid).gr_name) == (user, group)
    assert _mode(present) == 0o640
    assert present.read_text(encoding="utf-8") == "EXPOSE_HOST=0.0.0.0\n", "the content is kept"

    present.unlink()
    proc = _run(present, sandbox)

    assert proc.returncode == 0, proc.stderr
    assert present.is_file() and not present.is_symlink()
    assert present.stat().st_size == 0
    assert (pwd.getpwuid(present.stat().st_uid).pw_name, grp.getgrgid(present.stat().st_gid).gr_name) == (user, group)
    assert _mode(present) == 0o640
