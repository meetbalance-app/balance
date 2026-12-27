"""Step 3 reads the installed version while the repository is still the service user's (#2190, repair).

Since #2190 item 3 the installer's git in the installation runs as the service user, with the
installation named in `-c safe.directory` for that call. Step 3's `chown -R` then makes the
repository root's, and a version read after it asks the service user's git to read a repository
root owns. Git takes `safe.directory` from the command line only from 2.38 on; the git of Ubuntu
22.04 (2.34) reads it from the system and global configuration alone and says "dubious ownership".
The version came back empty there, and every update closed with "Balance <old> is repaired"
instead of "Balance is updated: <old> → <new>".

The stand-in for git here is that older git: it ignores `-c safe.directory` and refuses a caller
who does not own the repository, the owner being what the `chown` stand-in last set. The real
step 3 runs against a sandbox fork one release ahead, then the real `box_facts` writes the title.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.test_install_remote_url import INSTALL_SH, _block, release_pieces

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")
NOBODY = 65534
# Root's anchor of #2220 and the end of the service user's processes, which step 3 runs since.
ANCHOR = tuple(
    name for name in ("anchor_git", "anchor_tree_of_head", "anchor_remote_tip", "anchor_read", "anchor_tree_refusal", "end_service_user_processes")
    if f"\n{name}() {{\n" in INSTALL_SH.read_text(encoding="utf-8")
)
ANCHOR_VALUES = "ANCHOR_DIR='' ANCHOR_TIPS='' ANCHOR_TREE='' REPO_URL_FROM_ORIGIN='' USER_MANAGER=''\n"


def _git(*args: str, cwd: Path) -> str:
    env = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_TERMINAL_PROMPT": "0"}
    return subprocess.run(["git", "-c", "safe.directory=*", *args], cwd=cwd, env=env, check=True,
                          capture_output=True, text=True).stdout.strip()


def _installation(tmp: Path) -> tuple[Path, Path, str]:
    """A fork tagged v0.3.0 and one release (v0.3.1) past it, and an installation still at v0.3.0; returns
    (install, fork, the fork's newest short commit)."""
    seed = tmp / "seed"
    seed.mkdir()
    _git("init", "-q", "-b", "main", cwd=seed)
    (seed / "version.txt").write_text("one\n", encoding="utf-8")
    _git("add", "version.txt", cwd=seed)
    _git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "seed", cwd=seed)
    _git("tag", "v0.3.0", cwd=seed)
    fork = tmp / "fork.git"
    _git("init", "-q", "--bare", str(fork), cwd=tmp)
    _git("push", "-q", str(fork), "main", "v0.3.0", cwd=seed)
    install = tmp / "opt-balance"
    _git("clone", "-q", "-b", "main", str(fork), str(install), cwd=tmp)
    (seed / "version.txt").write_text("two\n", encoding="utf-8")
    _git("add", "version.txt", cwd=seed)
    _git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "newer", cwd=seed)
    # Since #2085 an update goes to the newest release, so the newer commit is one.
    _git("tag", "v0.3.1", cwd=seed)
    _git("push", "-q", str(fork), "main", "v0.3.1", cwd=seed)
    return install, fork, _git("rev-parse", "--short", "HEAD", cwd=seed)


def _stubs(tmp: Path) -> Path:
    """`id` says the service user exists, `runuser` marks its runs, `chown` records the new owner,
    `systemctl` does nothing, and `git` is a git older than 2.38."""
    stubs = tmp / "stubs"
    stubs.mkdir()
    owner = tmp / "owner"
    owner.write_text("balance\n", encoding="utf-8")
    real_id = shutil.which("id") or "/usr/bin/id"
    bodies = {
        "id": f'[[ "$*" == "-u balance" ]] && {{ echo {NOBODY}; exit 0; }}\nexec "{real_id}" "$@"\n',
        "runuser": '[ "$1" = -u ] && [ "$2" = balance ] && [ "$3" = -- ] || exit 2\nshift 3\nexport RUNAS=balance\nexec "$@"\n',
        "chown": f'for a in "$@"; do case "$a" in -*) ;; *) echo "${{a%%:*}}" > "{owner}"; break ;; esac; done\nexit 0\n',
        "systemctl": "exit 0\n",
        # No process of this host's is listed or killed (#2220's end of the service user's processes).
        "ps": "exit 1\n",
        "pkill": "exit 1\n",
        # Root's anchor git (#2220) reads no repository of the installation's: `ls-remote`, or an index
        # of its own over the work tree. It sets no system configuration, which no other git here does.
        "git": (
            'if [[ "${GIT_CONFIG_NOSYSTEM:-}" != 1 && "${RUNAS:-root}" != "$(cat "' + str(owner) + '")" ]]; then\n'
            "  echo \"fatal: detected dubious ownership in repository (owner $(cat '" + str(owner) + "'))\" >&2\n"
            "  exit 128\n"
            "fi\n"
            f'exec "{shutil.which("git")}" "$@"\n'
        ),
    }
    for name, body in bodies.items():
        (stubs / name).write_text("#!/bin/bash\n" + body, encoding="utf-8")
        (stubs / name).chmod(0o755)
    return stubs


def _script(install: Path, fork: Path) -> str:
    functions = "".join(
        _block(f"{name}() {{", "}")
        for name in ("repo_git", "repo_back_to_the_service_user", "balance_version", "step_download", "box_facts", *ANCHOR)
    )
    # #2085's release helpers, which step_download calls since both met in one stop.
    functions += release_pieces()
    return (
        "set -euo pipefail\nSUDO=''\n"
        f'ROOT_DIR="{install.parent}/elsewhere"\nINSTALL_DIR="{install}"\n'
        f'REPO_URL="{fork}"\nREPO_URL_PERSISTED="{fork}"\n'
        "INSTALL_OWNER=root INSTALL_GROUP=root IS_UPDATE=true SNAPSHOT_PATH='' SERVICES_STOPPED=0\n"
        "FROM_VERSION=0.3.0 INSTALLED_VERSION='' RUN_STARTED=0 G_ARROW='->' G_SEP=' / '\n"
        "TLS_PROXIES='' TLS_NAME='' FRONTEND_HOST=h FRONTEND_PORT=3000 HOST_IP='' TLS_PASSKEYS=0 TLS_PASSKEY_NAME=''\n"
        "STEP_NAME=() ALERT_TIMERS=()\n" + ANCHOR_VALUES
        + "log_step() { :; }\nui_note() { :; }\npause_alert_timers() { :; }\nsnapshot_db_before_reset() { :; }\n"
        "refuse_wipe_if_db_present() { :; }\nfmt_duration() { echo 0s; }\nenv_last() { :; }\n"
        + functions
        + "step_download\nbox_facts\n"
        + 'echo "STEP3=${STEP_NAME[3]}"\necho "TITLE=$BOX_TITLE"\necho "RELEASE=$RELEASE_TAG"\n'
    )


def test_an_update_on_a_git_without_command_line_safe_directory_names_the_new_version(tmp_path: Path) -> None:
    install, fork, newest = _installation(tmp_path)
    stubs = _stubs(tmp_path)
    env = {
        **{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
        "PATH": f"{stubs}:{os.environ['PATH']}", "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_TERMINAL_PROMPT": "0",
        "HOME": str(tmp_path), "GIT_CONFIG_SYSTEM": str(tmp_path / "gitconfig-system"),
    }

    proc = subprocess.run(["bash", "-c", _script(install, fork)], cwd=tmp_path, env=env,
                          capture_output=True, text=True, timeout=120)

    assert proc.returncode == 0, proc.stderr
    assert (tmp_path / "owner").read_text(encoding="utf-8").strip() == "root", "step 3 never handed the tree to root"
    new = "0.3.1"
    assert f"STEP3=Downloading Balance {new}" in proc.stdout, proc.stdout + proc.stderr
    assert f"TITLE=Balance is updated: 0.3.0 -> {new}" in proc.stdout, proc.stdout + proc.stderr
    # #2085's release read sits beside the version read, before the chown, for the same reason.
    assert "RELEASE=v0.3.1" in proc.stdout, proc.stdout + proc.stderr


def test_a_new_checkout_made_while_the_service_user_exists_starts_on_the_newest_release(tmp_path: Path) -> None:
    """A re-clone (no .git at the installation, the service user still there): root clones, hands the
    clone to the service user, and that user's git moves it to the newest release, so step 5 takes
    the release's bundles. Before, root's clone was read as the service user on the older git and
    the tag came back empty: the box built main's tip from source (review of #2085 with #2190)."""
    seed = tmp_path / "seed"
    seed.mkdir()
    _git("init", "-q", "-b", "main", cwd=seed)
    (seed / "version.txt").write_text("one\n", encoding="utf-8")
    _git("add", "version.txt", cwd=seed)
    _git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "seed", cwd=seed)
    _git("tag", "v0.3.0", cwd=seed)
    release = _git("rev-parse", "HEAD", cwd=seed)
    (seed / "version.txt").write_text("two\n", encoding="utf-8")
    _git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "past the release", cwd=seed)
    fork = tmp_path / "fork.git"
    _git("init", "-q", "--bare", "-b", "main", str(fork), cwd=tmp_path)
    _git("push", "-q", str(fork), "main", "v0.3.0", cwd=seed)
    stubs = _stubs(tmp_path)
    (tmp_path / "owner").write_text("root\n", encoding="utf-8")
    install = tmp_path / "opt-balance"
    functions = "".join(
        _block(f"{name}() {{", "}")
        for name in ("repo_git", "repo_back_to_the_service_user", "balance_version", "step_download", *ANCHOR)
    ) + release_pieces()
    script = (
        "set -euo pipefail\nSUDO=''\n"
        f'ROOT_DIR="{tmp_path}/elsewhere"\nINSTALL_DIR="{install}"\n'
        f'REPO_URL="{fork}"\nREPO_URL_PERSISTED="{fork}"\n'
        "INSTALL_OWNER=root INSTALL_GROUP=root IS_UPDATE=false SNAPSHOT_PATH='' SERVICES_STOPPED=0\n"
        "STEP_NAME=() ALERT_TIMERS=()\n" + ANCHOR_VALUES
        + "log_step() { :; }\nui_note() { :; }\npause_alert_timers() { :; }\nsnapshot_db_before_reset() { :; }\n"
        "refuse_wipe_if_db_present() { :; }\nenv_last() { :; }\n"
        + functions
        + "step_download\n"
        + f'echo "HEAD=$(git -C {install} rev-parse HEAD)"\necho "RELEASE=$RELEASE_TAG"\n'
    )
    env = {
        **{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
        "PATH": f"{stubs}:{os.environ['PATH']}", "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_TERMINAL_PROMPT": "0",
        "HOME": str(tmp_path), "GIT_CONFIG_SYSTEM": str(tmp_path / "gitconfig-system"),
    }

    proc = subprocess.run(["bash", "-c", script], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=120)

    assert proc.returncode == 0, proc.stderr
    assert f"HEAD={release}" in proc.stdout, "a new checkout did not start on the newest release\n" + proc.stdout
    assert "RELEASE=v0.3.0" in proc.stdout, "step 5 would not take the release's bundles\n" + proc.stdout
