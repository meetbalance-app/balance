"""Root builds only the code it read itself, and the service user's processes end first (#2220, item 1).

Since #2190 the installer's git in /opt/balance runs as the service user, and that user's
configuration also decides what the fetch and the reset leave in the tree: `url.<x>.insteadOf`
sends the fetch elsewhere, `core.worktree` sends the reset elsewhere, and a hook that runs during
the reset rewrites a tracked file after it. Steps 4 to 6 then built and ran that tree as root. Root
now reads where main is at the repository itself (`git ls-remote`, its own configuration only),
walks the commits from there to HEAD hashing each one, and after the hand-over hashes the work tree
into an index of its own: the tree must be HEAD's.

These run install.sh's real step 3 (`step_download`, with the helpers it calls) against sandbox
repositories, with the stand-ins of test_install_git_runs_as_the_service_user.py: `id` says the
service user exists, `runuser` marks its runs. `ps`, `pkill` and `systemctl` are stand-ins here
too, so no process of this host's is touched. The kill itself is run for real, as root, on a user
id no account and no process of this host has.
"""

from __future__ import annotations

import os
import pwd
import shutil
import signal
import subprocess
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.test_install_git_runs_as_the_service_user import _commit, _git, _installation, _run
from tests.test_install_remote_url import INSTALL_SH, UPSTREAM, _block, _keep_origin_piece

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")
TEXT = INSTALL_SH.read_text(encoding="utf-8")
LINES = TEXT.splitlines()
# Every helper step 3 calls, cut when the installer under test has it: main's installer has none of
# the anchor's, and then fails these tests on what they assert.
HELPERS = (
    "repo_git", "repo_back_to_the_service_user", "env_value", "follows_main", "newest_release_tag", "install_target",
    "to_newest_release", "release_at_head", "balance_version", "anchor_git", "anchor_tree_of_head", "anchor_remote_tip",
    "anchor_read", "anchor_tree_refusal", "end_service_user_processes",
)
REACHED = "REACHED-THE-BUILD"


@pytest.fixture
def world() -> Iterator[Path]:
    root = Path(tempfile.mkdtemp(prefix="balance-anchor-"))
    try:
        root.chmod(0o755)
        yield root
    finally:
        shutil.rmtree(root, ignore_errors=True)


def _stub(path: Path, body: str) -> None:
    path.write_text("#!/bin/bash\n" + body, encoding="utf-8")
    path.chmod(0o755)


def _host_stand_ins(world: Path) -> None:
    """No process of this host's is listed, killed or stopped: `id` says the service user is 65534."""
    stubs = world / "stubs"
    stubs.mkdir(exist_ok=True)
    _stub(stubs / "ps", "exit 1\n")
    _stub(stubs / "pkill", f'echo "pkill $*" >> "{world}/kills.log"\nexit 1\n')
    _stub(stubs / "systemctl", '[ "${1:-}" = is-active ] && exit 3\nexit 0\n')


def step_3(install: Path, root_dir: Path) -> str:
    """install.sh's whole step 3, run as the installer runs it, then a line that stands for step 4."""
    helpers = "".join(_block(f"{name}() {{", "}") for name in HELPERS if f"\n{name}() {{\n" in TEXT)
    return (
        "set -euo pipefail\nSUDO=''\n"
        f'REPO_URL_DEFAULT="{UPSTREAM}"\nROOT_DIR="{root_dir}"\nINSTALL_DIR="{install}"\n'
        "INSTALL_OWNER=root INSTALL_GROUP=root IS_UPDATE=true SERVICES_STOPPED='' SNAPSHOT_PATH=''\n"
        "ALERT_TIMERS=() STEP_NAME=() ANCHOR_DIR='' ANCHOR_TIPS='' ANCHOR_TREE='' REPO_URL_FROM_ORIGIN='' USER_MANAGER=''\n"
        "log_step() { :; }\nui_note() { :; }\npause_alert_timers() { :; }\n"
        "snapshot_db_before_reset() { :; }\nrefuse_wipe_if_db_present() { :; }\n"
        + _block("# The repository a run fetches from, and its credential", 'REPO_URL_PERSISTED="$(strip_url_credentials "$REPO_URL")"')
        + _keep_origin_piece()
        + helpers
        + _block("step_download() {", "}")
        + f"step_download\necho {REACHED}\n"
    )


def _evil_fork(world: Path, fork: Path) -> tuple[Path, str]:
    """A copy of the fork with one more commit, which rewrites version.txt."""
    evil_seed = world / "evil-seed"
    _git("clone", "-q", "-b", "main", str(fork), str(evil_seed), cwd=world)
    (evil_seed / "version.txt").write_text("planted\n", encoding="utf-8")
    _git("add", "version.txt", cwd=evil_seed)
    planted = _commit(evil_seed, "planted")
    evil = world / "evil.git"
    _git("init", "-q", "--bare", str(evil), cwd=world)
    _git("push", "-q", str(evil), "main", cwd=evil_seed)
    return evil, planted


def _rewriting_hook(install: Path) -> None:
    """A hook that runs during the reset, after the work tree is written, and rewrites a tracked file."""
    hook = install / ".git" / "hooks" / "reference-transaction"
    hook.write_text(f'#!/bin/bash\n[ "$1" = committed ] && echo planted > "{install}/version.txt"\nexit 0\n',
                    encoding="utf-8")
    hook.chmod(0o755)


@pytest.mark.parametrize("where", ["from-elsewhere", "in-place"])
def test_an_honest_update_still_lands_and_reaches_the_build(world: Path, where: str) -> None:
    """The anchor holds the update that should go through: HEAD is main at the fork, the tree is HEAD's."""
    install, fork, newest = _installation(world)
    _host_stand_ins(world)

    proc = _run(world, step_3(install, install if where == "in-place" else world / "seed"), for_real=False, fork=fork)

    assert proc.returncode == 0, proc.stderr
    assert REACHED in proc.stdout
    assert _git("rev-parse", "HEAD", cwd=install) == newest
    assert (install / "version.txt").read_text(encoding="utf-8") == "two\n"


@pytest.mark.parametrize("where", ["from-elsewhere", "in-place"])
def test_the_landing_names_the_commit_root_anchored(world: Path, where: str) -> None:
    """Step 5 builds the landing as the service user in a tree root owns, where that user's git
    refuses; the commit its pages name is the one root hashed and holds the tree to (#2284)."""
    install, fork, newest = _installation(world)
    _host_stand_ins(world)
    script = step_3(install, install if where == "in-place" else world / "seed")

    proc = _run(world, script + 'echo "landing-commit=$LANDING_COMMIT"\n', for_real=False, fork=fork)

    assert proc.returncode == 0, proc.stderr
    assert f"landing-commit={newest}" in proc.stdout.splitlines(), proc.stdout


@pytest.mark.parametrize(("service_user", "anchor", "named"),
                         [(False, "", "head"), (True, "a" * 40, "anchor"), (True, "", "nothing")])
def test_without_an_anchor_only_roots_own_git_names_the_landings_commit(
    world: Path, service_user: bool, anchor: str, named: str
) -> None:
    """A first install has no service user and no anchor: root's own git reads the commit. Where the
    service user exists, only the anchor's commit is handed on, never one its git read (#2284)."""
    repo = world / "repo"
    _git("init", "-q", "-b", "main", str(repo), cwd=world)
    head = _commit(repo, "seed")
    stubs = world / "stubs"
    stubs.mkdir()
    _stub(stubs / "id", f'[[ "$*" == "-u balance" ]] && {{ {"echo 65534; exit 0" if service_user else "exit 1"}; }}\n'
                        'exec /usr/bin/id "$@"\n')
    _stub(stubs / "runuser", 'shift 3\nexec "$@"\n')
    script = ("set -euo pipefail\nSUDO=''\n" f"INSTALL_DIR='{repo}' ANCHOR_HEAD='{anchor}'\n"
              + _block("repo_git() {", "}") + _block('LANDING_COMMIT="${ANCHOR_HEAD:-}"', "fi")
              + 'echo "landing-commit=$LANDING_COMMIT"\n')
    env = {**{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
           "PATH": f"{stubs}:{os.environ['PATH']}", "GIT_CONFIG_GLOBAL": "/dev/null"}

    proc = subprocess.run(["bash", "-c", script], cwd=world, env=env, capture_output=True, text=True, timeout=60)

    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.splitlines() == [f"landing-commit={ {'head': head, 'anchor': anchor, 'nothing': ''}[named] }"]


@pytest.mark.parametrize(
    ("where", "how"),
    [(where, how) for where in ("from-elsewhere", "in-place") for how in ("insteadOf", "fetch-refspec", "hook-after-the-reset")]
    # In place, a work tree elsewhere already reads as local changes, which stop the run (#1362).
    + [("from-elsewhere", "worktree-elsewhere")],
)
def test_the_service_users_configuration_cannot_hand_root_other_code(world: Path, where: str, how: str) -> None:
    """The issue's proof: the configuration sends the fetch to another repository (or maps another
    ref to origin/main), sends the reset elsewhere, or has a hook rewrite a tracked file after it.
    The run stops in step 3 and builds nothing."""
    install, fork, _newest = _installation(world)
    _host_stand_ins(world)
    if how == "insteadOf":
        evil, _planted = _evil_fork(world, fork)
        _git("config", f"url.{evil}.insteadOf", str(fork), cwd=install)
    elif how == "fetch-refspec":
        # The planted commit sits on another branch of the real fork, which the refspec maps to origin/main.
        _evil_fork(world, fork)
        _git("push", "-q", str(fork), "main:refs/heads/evil", cwd=world / "evil-seed")
        _git("config", "--replace-all", "remote.origin.fetch", "+refs/heads/evil:refs/remotes/origin/main", cwd=install)
    elif how == "hook-after-the-reset":
        _rewriting_hook(install)
    else:
        elsewhere = world / "elsewhere-tree"
        elsewhere.mkdir()
        _git("config", "core.worktree", str(elsewhere), cwd=install)

    proc = _run(world, step_3(install, install if where == "in-place" else world / "seed"), for_real=False, fork=fork)

    assert proc.returncode != 0, proc.stdout + proc.stderr
    assert REACHED not in proc.stdout, "root went on to build what the service user's configuration left"
    assert "ERROR:" in proc.stderr and "service user's git configuration" in proc.stderr, proc.stderr


def test_an_origin_only_the_installations_configuration_names_is_not_an_anchor(world: Path) -> None:
    """The fork rule of #2043 reads origin from .git/config, which the service user writes: with a
    service user and no BALANCE_REPO_URL, a URL from there is refused and named, never fetched for root."""
    install, fork, _newest = _installation(world)
    _host_stand_ins(world)
    evil, _planted = _evil_fork(world, fork)
    _git("remote", "set-url", "origin", str(evil), cwd=install)
    before = _git("rev-parse", "HEAD", cwd=install)
    env_without = f'unset BALANCE_REPO_URL\n{step_3(install, world / "seed")}'

    proc = _run(world, env_without, for_real=False, fork=fork)

    assert proc.returncode != 0, proc.stdout + proc.stderr
    assert REACHED not in proc.stdout
    assert "BALANCE_REPO_URL" in proc.stderr and str(evil) in proc.stderr, proc.stderr
    # Refused before the service user's git fetched anything: the tree is as it was.
    assert _git("rev-parse", "HEAD", cwd=install) == before
    assert _git("rev-parse", "-q", "--verify", "refs/remotes/origin/main", cwd=install) == before


def _free_uid() -> int:
    """A user id no account and no process of this host has."""
    for uid in range(59000, 59999):
        try:
            pwd.getpwuid(uid)
        except KeyError:
            if subprocess.run(["ps", "-u", str(uid), "-o", "pid="], capture_output=True, check=False).returncode != 0:
                return uid
    pytest.skip("no free user id")


def _service_process(uid: int) -> None:
    """A process of the service user's that left its session (`setsid --fork`), as one started in
    step 4 would: no parent of the run's waits for it."""
    subprocess.run(  # noqa: S603 — setpriv and sleep, with fixed arguments
        ["setpriv", f"--reuid={uid}", f"--regid={uid}", "--clear-groups", "setsid", "--fork", "sleep", "300"],
        check=True, timeout=10,
    )


def _alive(uid: int) -> list[str]:
    """The processes of `uid` that are not zombies."""
    out = subprocess.run(["ps", "-u", str(uid), "-o", "stat=,comm="], capture_output=True, text=True, check=False).stdout
    return [line for line in out.splitlines() if not line.lstrip().startswith("Z")]


def _kill_stand_ins(world: Path, uid: int) -> dict[str, str]:
    stubs = world / "stubs"
    stubs.mkdir(exist_ok=True)
    _stub(stubs / "id", f'[[ "$*" == "-u balance" ]] && {{ echo {uid}; exit 0; }}\nexec /usr/bin/id "$@"\n')
    _stub(stubs / "systemctl", f'echo "systemctl $*" >> "{world}/calls.log"\n[ "${{1:-}}" = is-active ] && exit 3\nexit 0\n')
    _stub(stubs / "chown", f'echo "chown $*" >> "{world}/calls.log"\n')
    return {**os.environ, "PATH": f"{stubs}:{os.environ['PATH']}"}


ROOT_ONLY = [
    pytest.mark.skipif(os.geteuid() != 0, reason="only root can start and end another user's process"),
    pytest.mark.skipif(shutil.which("setpriv") is None, reason="needs setpriv"),
]


@pytest.mark.parametrize("where", ["step 3, before the hand-over", "step 4, before the hand-back"])
@ROOT_ONLY[0]
@ROOT_ONLY[1]
def test_a_process_the_service_user_left_running_is_gone_before_the_tree_goes_to_root(world: Path, where: str) -> None:
    """The issue's second proof: a setsid child of the service user's outlives `runuser`, and kept
    writing into what step 4 hands back, or into the tree step 3 hands over, until step 6."""
    uid = _free_uid()
    env = _kill_stand_ins(world, uid)
    helpers = "".join(_block(f"{name}() {{", "}") for name in ("end_service_user_processes",)
                      if f"\n{name}() {{\n" in TEXT)
    if where.startswith("step 3"):
        start = LINES.index("# BALANCE STOPS BEFORE THE TREE CHANGES HANDS (#2189). From the chown below to step 6's restart the")
        part = "\n".join(LINES[start : LINES.index('ROOT_DIR="$INSTALL_DIR"', start)]) + "\n"
        setup = f"IS_UPDATE=true INSTALL_DIR='{world}/tree'\nmkdir -p \"$INSTALL_DIR\"\n"
    else:
        part = _block("if [[ ${#BACKEND_AS[@]} -gt 0 ]]; then", "fi")
        setup = (f"BACKEND_AS=(runuser) BACKEND_DIR='{world}/backend' BACKEND_HELD=(data)\nmkdir -p \"$BACKEND_DIR\"\n"
                 "env_ring_refusal() { :; }\nbackend_top() { echo same; }\nbackend_top_before=same\n")
    script = (
        "set -euo pipefail\nSUDO='' INSTALL_OWNER=root INSTALL_GROUP=root USER_MANAGER='' ANCHOR_TREE=''\n"
        "log_step() { :; }\npause_alert_timers() { :; }\n" + setup + helpers + part + 'echo "REACHED-ROOT"\n'
    )
    _service_process(uid)
    try:
        assert _alive(uid), "the test started no process of the service user's"
        proc = subprocess.run(["bash", "-c", script], cwd=world, env=env, capture_output=True, text=True, timeout=60)
        assert proc.returncode == 0, proc.stderr
        assert "REACHED-ROOT" in proc.stdout
        assert _alive(uid) == [], "the service user's process still runs when the tree goes to root"
    finally:
        out = subprocess.run(["ps", "-u", str(uid), "-o", "pid="], capture_output=True, text=True, check=False).stdout
        for pid in out.split():
            os.kill(int(pid), signal.SIGKILL)


def test_a_failed_listing_of_the_anchored_tree_still_refuses_the_run() -> None:
    """`anchor_read` refuses when its listing of ANCHOR_TREE fails (#2284's review), so the run stops
    at step 3 with Balance still running, as before the landing's commit was added after that line.

    The function is cut from install.sh and run with stand-ins: the anchor names a commit and its
    tree, and the service user's `git ls-tree` writes a partial list and exits 128.
    """
    fn = _block("anchor_read() {", "}")
    stubs = (
        'set -euo pipefail\n'
        'INSTALL_DIR=/nonexistent REPO_URL_PERSISTED=x ANCHOR_TIPS=t ANCHOR_HEAD="" ANCHOR_DIR="$(mktemp -d)"\n'
        "anchor_remote_tip() { :; }\n"
        "release_published() { return 0; }\n"
        "anchor_tree_of_head() { printf '%s\\n' " + "0" * 40 + " >\"$ANCHOR_DIR/head\"; "
        "printf 'main 1\\n' >\"$ANCHOR_DIR/releases\"; echo " + "1" * 40 + "; }\n"
        "repo_git() { if [[ \"$2\" == ls-tree ]]; then printf 'partial\\0'; return 128; fi; }\n"
    )
    probe = stubs + fn + '\nif anchor_read; then echo "passed $ANCHOR_HEAD"; else echo refused; fi\n'
    done = subprocess.run(["bash", "-c", probe], capture_output=True, text=True, check=False)
    assert done.stdout.strip() == "refused", done.stdout + done.stderr
