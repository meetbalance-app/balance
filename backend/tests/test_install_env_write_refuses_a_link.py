"""The installer's `.env` writer refuses a link (#2190, item 5).

`env_write`, behind `set_or_append_env`, `set_env_if_missing` and `env_after_hardening`, runs as
root. It resolved the file with `realpath` and wrote through a link: appended to the file the link
named, or replaced it with a copy that kept that file's owner and mode. Step 6 writes
`backend/.env` (the TLS lines, `WEBAUTHN_RP_ID`) after the hardening step has given `backend/` to
the service user, and step 5 writes `frontend/.env.local`, a file git does not track. A link there
to a root file had root write a line of the installer's choosing into it.

These run the writer cut out of install.sh, as root when the suite is (the victim is then root's),
against a link, a link to nothing and a second name of another file.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from tests.test_install_proxy_and_passkeys import _functions
from tests.test_install_remote_url import INSTALL_SH

VICTIM = "root:x:0:0:root:/root:/bin/bash\nWEBAUTHN_RP_ID=\n"


def _write(call: str, file: Path) -> subprocess.CompletedProcess[str]:
    """`call` with "$F" for the file, under the installer's shell options, then a line it must not reach."""
    script = "set -euo pipefail\nSUDO=''\n" + _functions(INSTALL_SH.read_text(encoding="utf-8")) + call + "\necho REACHED\n"
    return subprocess.run(["bash", "-c", script], env={**os.environ, "F": str(file)},
                          capture_output=True, text=True, check=False, timeout=60)


def _victim(tmp_path: Path) -> Path:
    victim = tmp_path / "etc" / "victim"
    victim.parent.mkdir()
    victim.write_text(VICTIM, encoding="utf-8")
    victim.chmod(0o600)
    return victim


CALLS = {
    "step-6-set": 'env_after_hardening set "$F" WEBAUTHN_RP_ID balance.local',
    "step-6-if-missing": 'env_after_hardening if-missing "$F" TLS_CERT_FILE /etc/balance/tls/server.crt',
    "step-4-if-absent": 'set_env_if_missing "$F" CORS_ORIGINS x',
    "step-5-set": 'set_or_append_env "$F" NEXT_PUBLIC_API_URL http://192.0.2.35:8000',
}


@pytest.mark.parametrize("call", CALLS.values(), ids=CALLS.keys())
def test_a_link_at_the_file_leaves_the_file_it_names_alone_and_stops_the_step(tmp_path: Path, call: str) -> None:
    """The issue's proof: a link at `backend/.env` in step 6 leaves its target untouched and stops."""
    victim = _victim(tmp_path)
    before = victim.stat()
    env = tmp_path / "backend" / ".env"
    env.parent.mkdir()
    env.symlink_to(victim)

    done = _write(call, env)

    assert victim.read_text(encoding="utf-8") == VICTIM, "root wrote through the link"
    after = victim.stat()
    assert (after.st_ino, after.st_uid, after.st_mode) == (before.st_ino, before.st_uid, before.st_mode)
    assert done.returncode != 0 and "REACHED" not in done.stdout, "the step went on past a link"
    assert "symbolic link" in done.stderr, done.stderr
    assert env.is_symlink() and sorted(p.name for p in env.parent.iterdir()) == [".env"]


def test_a_link_that_names_nothing_yet_makes_no_file_there(tmp_path: Path) -> None:
    target = tmp_path / "etc" / "made-by-root"
    target.parent.mkdir()
    env = tmp_path / ".env"
    env.symlink_to(target)

    done = _write(CALLS["step-6-if-missing"], env)

    assert not target.exists(), "root made a file where the link points"
    assert done.returncode != 0 and "REACHED" not in done.stdout
    assert "symbolic link" in done.stderr, done.stderr


@pytest.mark.parametrize("call", [CALLS["step-6-set"], CALLS["step-6-if-missing"]], ids=["replace", "append"])
def test_a_second_name_of_another_file_is_refused(tmp_path: Path, call: str) -> None:
    """A hard link the service user made to a root file (where `fs.protected_hardlinks` lets it)."""
    victim = _victim(tmp_path)
    env = tmp_path / ".env"
    os.link(victim, env)

    done = _write(call, env)

    assert victim.read_text(encoding="utf-8") == VICTIM, "root wrote into the other file"
    assert done.returncode != 0 and "REACHED" not in done.stdout
    assert "hard link" in done.stderr, done.stderr


def test_a_plain_file_is_still_written_with_its_owner_and_mode(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text("A=1\n", encoding="utf-8")
    env.chmod(0o640)
    if os.geteuid() == 0:
        os.chown(env, 65534, 65534)
    owner = (env.stat().st_uid, env.stat().st_gid)

    done = _write('set_or_append_env "$F" A 2\nset_env_if_missing "$F" B 3', env)

    assert done.returncode == 0 and "REACHED" in done.stdout, done.stderr
    assert env.read_text(encoding="utf-8") == "A=2\n\nB=3\n"
    assert env.stat().st_mode & 0o7777 == 0o640
    assert (env.stat().st_uid, env.stat().st_gid) == owner


# ── A link above the file (#2223, item 3) ───────────────────────────────────────────────────────
# O_NOFOLLOW guards only the last name. After the hardening step /opt/balance is the service user's,
# so it could put a link at backend/ before root writes "$BACKEND_DIR/.env": root then wrote, by a
# copy and a rename, into the .env of any directory the link named.


def _not_roots(path: Path) -> None:
    """The service user's directory: when the suite runs as root, it goes to nobody."""
    if os.geteuid() == 0:
        os.chown(path, 65534, 65534)


@pytest.mark.parametrize("call", CALLS.values(), ids=CALLS.keys())
def test_a_link_at_backend_leaves_the_env_it_names_alone_and_stops_the_step(tmp_path: Path, call: str) -> None:
    """The issue's proof: backend/ swapped for a link to another directory that holds a regular .env."""
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    victim = elsewhere / ".env"
    victim.write_text(VICTIM, encoding="utf-8")
    victim.chmod(0o600)
    before = victim.stat()
    install = tmp_path / "opt-balance"
    install.mkdir()
    (install / "backend").symlink_to(elsewhere)
    _not_roots(install)

    done = _write(call, install / "backend" / ".env")

    assert victim.read_text(encoding="utf-8") == VICTIM, "root wrote through the link at backend/"
    after = victim.stat()
    assert (after.st_ino, after.st_uid, after.st_mode) == (before.st_ino, before.st_uid, before.st_mode)
    assert done.returncode != 0 and "REACHED" not in done.stdout, "the step went on past a link"
    assert "symbolic link" in done.stderr, done.stderr
    assert sorted(p.name for p in elsewhere.iterdir()) == [".env"], "no copy was left beside it"


def test_a_plain_backend_in_the_service_users_tree_is_still_written(tmp_path: Path) -> None:
    install = tmp_path / "opt-balance"
    (install / "backend").mkdir(parents=True)
    env = install / "backend" / ".env"
    env.write_text("A=1\n", encoding="utf-8")
    _not_roots(install)
    _not_roots(install / "backend")

    done = _write('env_after_hardening set "$F" A 2\nenv_after_hardening if-missing "$F" B 3', env)

    assert done.returncode == 0 and "REACHED" in done.stdout, done.stderr
    assert env.read_text(encoding="utf-8") == "A=2\n\nB=3\n"


@pytest.mark.skipif(os.geteuid() != 0, reason="a link only root can place needs a directory of root's")
def test_a_link_in_a_directory_only_root_can_change_is_followed(tmp_path: Path) -> None:
    """/opt may itself be a link on a box (to a larger disk): only root can place one there, so it is
    followed; a link in a directory another user can write to is not."""
    disk = tmp_path / "disk"
    (disk / "balance" / "backend").mkdir(parents=True)
    env = disk / "balance" / "backend" / ".env"
    env.write_text("A=1\n", encoding="utf-8")
    roots = tmp_path / "roots"
    roots.mkdir(mode=0o755)
    roots.chmod(0o755)
    (roots / "opt").symlink_to(disk)

    done = _write('env_after_hardening set "$F" A 2', roots / "opt" / "balance" / "backend" / ".env")

    assert done.returncode == 0 and "REACHED" in done.stdout, done.stderr
    assert env.read_text(encoding="utf-8") == "A=2\n"
