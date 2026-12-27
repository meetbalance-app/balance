"""The hardening step sets the modes of the service user's files as that user, not as root (#2162).

`do_chown` in `scripts/migrate_to_hardened_service.sh` gives the tree to the service user and then
sets `.env` to 0600, its ring to 0700/0600, `backend/data` to 0700/0600 and the Enable Banking keys
to 0600. Root did that, and chmod follows a link: a link the service user put at any of those names
had root set whatever file it named to 0600 or 0700. Run as the owner, a chmod through such a link
fails on a file the owner does not own and changes nothing.

The first test needs root (only root can give a tree to another user) and does it for real, as
`nobody`, against files root owns outside the tree. The second runs anywhere: `runuser` records
whom it ran as, and every chmod says whom it ran for.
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
NOBODY = 65534
as_root = pytest.mark.skipif(os.geteuid() != 0, reason="only root can give a tree to another user")


def _function(name: str) -> str:
    """`name() {` to its closing `}` from the hardening script, verbatim; "" when it has none."""
    lines = HARDEN_SH.read_text(encoding="utf-8").splitlines()
    if f"{name}() {{" not in lines:
        return ""
    start = lines.index(f"{name}() {{")
    end = lines.index("}", start)
    return "\n".join(lines[start : end + 1]) + "\n"


def _do_chown(app_dir: Path, user: str, group: str, *, cwd: Path, path: str) -> subprocess.CompletedProcess[str]:
    script = (
        "set -euo pipefail\n"
        f'APP_DIR="{app_dir}"\nSERVICE_USER="{user}"\nSERVICE_GROUP="{group}"\n'
        "PROTECTED_HARDLINKS=/proc/sys/fs/protected_hardlinks\n"  # the box's own (#2190)
        "log() { :; }\n" + _function("runroot") + _function("as_service") + _function("do_chown") + "do_chown\n"
    )
    return subprocess.run(
        [BASH, "-c", script], cwd=cwd, env={"PATH": path, "HOME": str(cwd)}, capture_output=True, text=True, timeout=60
    )


def _tree(app_dir: Path) -> None:
    """The files `do_chown` sets: `.env`, its ring, `backend/data` and both key folders."""
    backend = app_dir / "backend"
    for folder in ("data/attachments", "data/certs", "certs", ".env-backups"):
        (backend / folder).mkdir(parents=True, exist_ok=True)
    for name in (".env", ".env-backups/.env.bak.20261006T120000Z", "data/balance.db", "data/attachments/r.pdf"):
        (backend / name).write_text("x\n", encoding="utf-8")
        (backend / name).chmod(0o644)


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


@pytest.fixture
def sandbox() -> Iterator[Path]:
    """A world-traversable folder: the service user must reach the tree, and pytest's own tmp_path
    is root's alone."""
    root = Path(tempfile.mkdtemp(prefix="balance-harden-"))
    try:
        root.chmod(0o755)
        yield root
    finally:
        shutil.rmtree(root, ignore_errors=True)


# The name the service user puts a link at, and whether the link names a folder.
PLANTED = {
    ".env": False,
    ".env-backups": True,
    "data/certs/key.pem": False,
    "certs/key.pem": False,
}


@as_root
@pytest.mark.parametrize("name", list(PLANTED))
def test_a_link_the_service_user_put_down_aims_no_chmod_of_root_s(sandbox: Path, tmp_path: Path, name: str) -> None:
    """The issue's proof: a link at `name` to a file root owns at 0644 (a folder at 0755, with a file
    in it). Before, root's chmod set the file to 0600 (the folder to 0700). The run starts in a folder
    the service user cannot enter, as an installer started from /root does."""
    app_dir = sandbox / "app"
    _tree(app_dir)
    outside = sandbox / "outside"
    outside.mkdir(mode=0o755)
    victim = outside / "victim"
    if PLANTED[name]:
        victim.mkdir(mode=0o755)
        (victim / "inside").write_text("root's\n", encoding="utf-8")
        (victim / "inside").chmod(0o644)
    else:
        victim.write_text("root's\n", encoding="utf-8")
        victim.chmod(0o644)
    planted = app_dir / "backend" / name
    if planted.is_dir():
        shutil.rmtree(planted)
    else:
        planted.unlink(missing_ok=True)
    planted.symlink_to(victim, target_is_directory=PLANTED[name])
    user, group = pwd.getpwuid(NOBODY).pw_name, grp.getgrgid(NOBODY).gr_name

    _do_chown(app_dir, user, group, cwd=tmp_path, path=os.environ["PATH"])

    assert victim.lstat().st_uid == 0, "root's file stays root's"
    assert _mode(victim) == (0o755 if PLANTED[name] else 0o644), "root's file kept its mode"
    if PLANTED[name]:
        assert _mode(victim / "inside") == 0o644, "nothing in root's folder was made 0600"


@as_root
def test_as_the_owner_every_mode_is_still_set(sandbox: Path, tmp_path: Path) -> None:
    """Without a link the step does what it did: the owner may set the modes of its own files."""
    app_dir = sandbox / "app"
    _tree(app_dir)
    for pem in ("data/certs/key.pem", "certs/key.pem"):
        (app_dir / "backend" / pem).write_text("key\n", encoding="utf-8")
        (app_dir / "backend" / pem).chmod(0o644)
    user, group = pwd.getpwuid(NOBODY).pw_name, grp.getgrgid(NOBODY).gr_name

    proc = _do_chown(app_dir, user, group, cwd=tmp_path, path=os.environ["PATH"])

    assert proc.returncode == 0, proc.stderr
    backend = app_dir / "backend"
    assert _mode(backend / ".env") == 0o600
    assert _mode(backend / ".env-backups") == 0o700
    assert _mode(backend / ".env-backups" / ".env.bak.20261006T120000Z") == 0o600
    assert _mode(backend / "data") == 0o700
    assert _mode(backend / "data" / "attachments") == 0o700
    assert _mode(backend / "data" / "attachments" / "r.pdf") == 0o600
    assert _mode(backend / "data" / "certs" / "key.pem") == 0o600
    assert _mode(backend / "certs" / "key.pem") == 0o600
    assert (backend / ".env").stat().st_uid == NOBODY


def _stub(path: Path, body: str) -> None:
    path.write_text(f"#!{BASH}\n{body}", encoding="utf-8")
    path.chmod(0o755)


def test_every_chmod_of_the_step_runs_as_the_service_user(tmp_path: Path) -> None:
    """Without root: `chown` records and does nothing, `sudo -n` runs what it is given, `runuser`
    exports whom it ran as, and `chmod` records that name (root when nothing set it) before it runs.
    Before, every chmod here ran as root."""
    app_dir = tmp_path / "app"
    _tree(app_dir)
    for pem in ("data/certs/key.pem", "certs/key.pem"):
        (app_dir / "backend" / pem).write_text("key\n", encoding="utf-8")
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    log = tmp_path / "calls.log"
    real_chmod = shutil.which("chmod") or "/bin/chmod"
    _stub(stubs / "chown", f'echo "chown $*" >> "{log}"\n')
    _stub(stubs / "sudo", '[ "$1" = -n ] && shift\nexec "$@"\n')
    _stub(stubs / "runuser", '[ "$1" = -u ] && [ "$3" = -- ] || exit 2\nexport RUNAS="$2"\nshift 3\nexec "$@"\n')
    _stub(stubs / "chmod", f'echo "${{RUNAS:-root}}:chmod $*" >> "{log}"\nexec "{real_chmod}" "$@"\n')

    proc = _do_chown(app_dir, "svc", "svc", cwd=tmp_path, path=f"{stubs}:{os.environ['PATH']}")

    assert proc.returncode == 0, proc.stderr
    chmods = [line for line in log.read_text(encoding="utf-8").splitlines() if ":chmod " in line]
    backend = app_dir / "backend"
    for target in (".env", ".env-backups", "data", "data/certs/key.pem", "certs/key.pem"):
        assert any(str(backend / target) in line for line in chmods), f"no chmod reached {target}: {chmods}"
    assert [line for line in chmods if not line.startswith("svc:")] == [], "a chmod ran as root"
    assert _mode(backend / ".env") == 0o600
    assert _mode(backend / "data" / "attachments" / "r.pdf") == 0o600
