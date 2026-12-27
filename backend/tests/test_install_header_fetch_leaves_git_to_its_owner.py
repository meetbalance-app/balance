"""Step 1 of an update leaves `.git` with whoever owns it (#1894).

The header of an update asks git what the update brings before step 2 installs the tools: root
sets the remote, fetches and reads the versions, in a tree that `balance` owns once an install is
hardened. The chowns of steps 3 and 6 hand the tree over again, but a run that stops before step 3
(the dpkg lock in step 2, a failed download, Ctrl-C) never reaches them, and what root wrote stays
root's: an object directory or a reflog that the in-app update, which pulls as `balance`, cannot
write into. This runs the real functions, cut out of the installer, as root in a throwaway clone
that another user owns.
"""

from __future__ import annotations

import os
import pwd
import subprocess
from pathlib import Path

import pytest

from tests import installer_screen_harness as h
from tests.test_install_remote_url import NO_SERVICE_USER, _git_pieces

INSTALL_TEXT = h.INSTALL_SH.read_text(encoding="utf-8")
# Since #2085 the header names where step 3 goes: the newest release, or main without one.
HEADER_FUNCTIONS = (
    "balance_version", "repo_web_url", "whats_new_lines", "whats_new",
    "update_would_fetch", "env_value", "follows_main", "newest_release_tag", "install_target", "versions_for_update",
)


def _nobody() -> pwd.struct_passwd | None:
    try:
        return pwd.getpwnam("nobody")
    except KeyError:
        return None


def _git(tree: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(tree), "-c", "user.name=t", "-c", "user.email=t@t", *args], check=True,
                   capture_output=True, env={**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null"})


def _commit(tree: Path, message: str, files: dict[str, str]) -> None:
    for name, text in files.items():
        (tree / name).parent.mkdir(parents=True, exist_ok=True)
        (tree / name).write_text(text, encoding="utf-8")
    _git(tree, "add", "-A")
    _git(tree, "commit", "-q", "-m", message)


def _fns(*names: str) -> str:
    lines = INSTALL_TEXT.splitlines()
    out: list[str] = []
    for name in names:
        start = lines.index(f"{name}() {{")
        out.extend(lines[start : lines.index("}", start) + 1])
    return "\n".join(out) + "\n"


@pytest.mark.skipif(os.geteuid() != 0, reason="simulates root updating a tree another user owns; needs root")
@pytest.mark.skipif(_nobody() is None, reason="needs a `nobody` user to own the throwaway install")
def test_the_header_fetch_leaves_no_root_file_in_a_git_another_user_owns(tmp_path: Path) -> None:
    nobody = _nobody()
    assert nobody is not None
    seed = tmp_path / "seed"
    _git(tmp_path, "init", "-q", "-b", "main", str(seed))
    _commit(seed, "one", {"backend/app/core/version.py": 'APP_VERSION = "0.3.0"\n'})
    _git(seed, "tag", "v0.3.0")
    upstream = tmp_path / "upstream.git"
    _git(tmp_path, "clone", "-q", "--bare", str(seed), str(upstream))
    install = tmp_path / "opt-balance"
    _git(tmp_path, "clone", "-q", str(upstream), str(install))
    # Upstream moves on by three commits, a dozen objects: a fetch of fewer than a hundred unpacks
    # them loose, into object directories the clone does not have yet.
    for n in range(3):
        _commit(seed, f"later {n}", {f"docs/later-{n}.md": f"{n}\n"})
    _git(seed, "push", "-q", str(upstream), "main")
    for dirpath, _dirnames, filenames in os.walk(install):
        os.lchown(dirpath, nobody.pw_uid, nobody.pw_gid)
        for name in filenames:
            os.lchown(os.path.join(dirpath, name), nobody.pw_uid, nobody.pw_gid)
    script = (
        "set -euo pipefail\nSUDO=''\n"
        f"INSTALL_DIR='{install}'\nROOT_DIR='{tmp_path}/elsewhere'\nREPO_URL='{upstream}'\n"
        "REPO_URL_PERSISTED=https://github.com/meetbalance-app/balance\n"
        "FROM_VERSION='' TO_VERSION='' WHATS_LINK='' WHATS_MORE='' CHANGES_LINE=''\nWHATS_NEW=()\n"
        # No service user: root's own fetch is what #1894's chown puts right (#2190 runs it as that
        # user once it exists, test_install_git_runs_as_the_service_user.py).
        + NO_SERVICE_USER + _git_pieces()
        + _fns(*HEADER_FUNCTIONS)
        + "versions_for_update >/dev/null 2>&1\n"
        + 'printf "TO=%s\\n" "$TO_VERSION"\n'
    )
    # The live box lists its checkout in the system gitconfig; this says the same for one run.
    trust = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "safe.directory", "GIT_CONFIG_VALUE_0": "*"}
    # On the channel `main` (#2085) the header names the commits the fetch brought; on the release
    # channel it names v0.3.0, where the install already is, and would not show the fetch.
    env = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_TERMINAL_PROMPT": "0", **trust,
           "BALANCE_UPDATE_CHANNEL": "main"}

    out = subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=True, env=env).stdout

    assert out.startswith("TO=0.3.0+3.g"), f"the fetch never reached the upstream: {out!r}"
    root_left = sorted(
        str(p.relative_to(install)) for p in (install / ".git").rglob("*")
        if p.lstat().st_uid != nobody.pw_uid
    )
    assert root_left == [], f"root left files of its own in a .git another user owns: {root_left}"
