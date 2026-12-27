"""Root's anchor holds HEAD to the release root reads itself, not to any commit of main (#2233, item 2).

#2220's anchor walked from where main is at the repository, read by root, down the parents, and took
HEAD's tree when HEAD was any commit on the way. Which release step 3 resets to is decided from the
service user's repository (its tags, its origin/main), so that user could keep a newer release's
tag out of its fetch, or map origin/main to an older branch, and steps 4 to 6 then ran an older
release's scripts as root. Root now reads the release tags in the same `ls-remote` as main, keeps
those main holds (by its own hashed walk) with their notes on main (by trees it hashes), applies
install_target's rule (newest first, the first whose release is published, else the newest), and
HEAD must be that release or a commit after it on main; without a release, main itself. A run that
cannot read the tags refuses.

These run install.sh's real step 3 as test_install_anchors_the_code_root_builds.py does, against a
sandbox fork with annotated release tags and their notes, and read whether the run reaches the build.
"""

from __future__ import annotations

import platform
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.test_install_anchors_the_code_root_builds import HELPERS, REACHED, TEXT, _host_stand_ins
from tests.test_install_git_runs_as_the_service_user import _git, _run
from tests.test_install_remote_url import UPSTREAM, _block, _keep_origin_piece, published_pieces

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")


def _commit(seed: Path, message: str, files: dict[str, str]) -> str:
    for name, body in files.items():
        (seed / name).parent.mkdir(parents=True, exist_ok=True)
        (seed / name).write_text(body, encoding="utf-8")
        _git("add", name, cwd=seed)
    _git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", message, cwd=seed)
    return _git("rev-parse", "HEAD", cwd=seed)


def _release(seed: Path, version: str, body: str) -> str:
    """A commit carrying the release's notes, tagged as release.yml's tags are (annotated)."""
    commit = _commit(seed, f"release {version}", {"version.txt": body, f"docs/releases/v{version}.md": "notes\n"})
    _git("-c", "user.name=t", "-c", "user.email=t@t", "tag", "-a", f"v{version}", "-m", version, cwd=seed)
    return commit


def _world(tmp_path: Path, *, installed: str = "v0.3.0", past: int = 1) -> tuple[Path, Path, Path, dict[str, str]]:
    """A fork whose main runs v0.3.0, v0.3.1 and `past` commits more, and an installation cloned when
    main was at `installed` (a key of the returned commits); returns (install, fork, seed, commits)."""
    seed = tmp_path / "seed"
    seed.mkdir()
    _git("init", "-q", "-b", "main", cwd=seed)
    commits = {"v0.3.0": _release(seed, "0.3.0", "one\n")}
    fork = tmp_path / "fork.git"
    _git("init", "-q", "--bare", "-b", "main", str(fork), cwd=tmp_path)
    commits["v0.3.1"] = _release(seed, "0.3.1", "two\n")
    for n in range(past):
        commits[f"past{n}"] = _commit(seed, f"past the release {n}", {"version.txt": f"past {n}\n"})
    install = tmp_path / "opt-balance"
    _git("push", "-q", str(fork), f"{commits[installed]}:refs/heads/main", cwd=seed)
    if installed.startswith("v"):
        _git("push", "-q", str(fork), installed, cwd=seed)
    _git("clone", "-q", "-b", "main", str(fork), str(install), cwd=tmp_path)
    _git("push", "-q", "-f", str(fork), "main", "--tags", cwd=seed)
    return install, fork, seed, commits


def _step_3(install: Path, root_dir: Path, *, before: str = "") -> str:
    """install.sh's whole step 3 (test_install_anchors_the_code_root_builds.py's), with whether a
    release is published asked where `before` points BALANCE_RELEASE_DOWNLOADS."""
    helpers = "".join(_block(f"{name}() {{", "}") for name in HELPERS if f"\n{name}() {{\n" in TEXT)
    return (
        "set -euo pipefail\nSUDO=''\n" + before
        + f'REPO_URL_DEFAULT="{UPSTREAM}"\nROOT_DIR="{root_dir}"\nINSTALL_DIR="{install}"\n'
        "INSTALL_OWNER=root INSTALL_GROUP=root IS_UPDATE=true SERVICES_STOPPED='' SNAPSHOT_PATH=''\n"
        "ALERT_TIMERS=() STEP_NAME=() ANCHOR_DIR='' ANCHOR_TIPS='' ANCHOR_TREE='' REPO_URL_FROM_ORIGIN='' USER_MANAGER=''\n"
        "log_step() { :; }\nui_note() { :; }\npause_alert_timers() { :; }\n"
        "snapshot_db_before_reset() { :; }\nrefuse_wipe_if_db_present() { :; }\n"
        + _block("# The repository a run fetches from, and its credential", 'REPO_URL_PERSISTED="$(strip_url_credentials "$REPO_URL")"')
        + _keep_origin_piece()
        + helpers
        + published_pieces()
        + _block("step_download() {", "}")
        + f"step_download\necho {REACHED}\n"
    )


def _published(tmp_path: Path, *versions: str) -> str:
    """A download folder where these releases attach this machine's dashboard (its checksum)."""
    downloads = tmp_path / "downloads"
    arch = "arm64" if platform.machine() in ("aarch64", "arm64") else "x64"
    for version in versions:
        (downloads / f"v{version}").mkdir(parents=True)
        (downloads / f"v{version}" / f"balance-frontend-{version}-linux-{arch}.tar.gz.sha256").write_text("x\n")
    return f"export BALANCE_RELEASE_DOWNLOADS={downloads.as_uri()}\n"


def _update(tmp_path: Path, install: Path, fork: Path, *, before: str = "") -> tuple[int, str, str]:
    _host_stand_ins(tmp_path)
    proc = _run(tmp_path, _step_3(install, tmp_path / "seed", before=before), for_real=False, fork=fork)
    return proc.returncode, proc.stdout, proc.stderr


# ── What the service user's repository can make step 3 reset to ─────────────────────────────────────


def test_a_newer_release_kept_out_of_the_fetch_does_not_take_root_back_to_the_older_one(tmp_path: Path) -> None:
    """The issue's proof: the installation's fetch takes no tags, so its newest release is still
    v0.3.0 and step 3 leaves HEAD there, an ancestor of main. Root reads v0.3.1 itself and refuses."""
    install, fork, _seed, commits = _world(tmp_path)
    _git("config", "remote.origin.tagOpt", "--no-tags", cwd=install)

    code, out, err = _update(tmp_path, install, fork)

    assert _git("rev-parse", "HEAD", cwd=install) == commits["v0.3.0"], "the service user's repository chose the old release"
    assert code != 0, out + err
    assert REACHED not in out, "root went on to build an older release than the one it read"
    assert "older than v0.3.1" in err and "service user's git configuration" in err, err


def test_a_stray_tag_on_an_old_commit_is_not_the_release_root_holds_head_to(tmp_path: Path) -> None:
    """Root reads the notes on main itself: a v9.9.9 pushed by hand on v0.3.0's commit, without notes,
    is no release (as install_target reads it), so it cannot make that old commit pass."""
    install, fork, seed, commits = _world(tmp_path)
    _git("tag", "v9.9.9", commits["v0.3.0"], cwd=seed)
    _git("push", "-q", str(fork), "v9.9.9", cwd=seed)
    _git("fetch", "-q", "origin", "v9.9.9:refs/tags/v9.9.9", cwd=install)
    _git("config", "remote.origin.tagOpt", "--no-tags", cwd=install)

    code, out, err = _update(tmp_path, install, fork)

    assert _git("rev-parse", "HEAD", cwd=install) == commits["v0.3.0"]
    assert code != 0, out + err
    assert REACHED not in out
    assert "older than v0.3.1" in err, err


def test_without_a_release_an_older_commit_of_main_is_refused(tmp_path: Path) -> None:
    """A repository without release tags is followed to main: an origin/main the fetch maps to an
    older branch of the same repository was accepted as an ancestor of main."""
    install, fork, seed, commits = _world(tmp_path, past=2)
    for tag in ("v0.3.0", "v0.3.1"):
        _git("push", "-q", str(fork), f":refs/tags/{tag}", cwd=seed)
    _git("tag", "-d", "v0.3.0", cwd=install)
    _git("push", "-q", str(fork), f"{commits['past0']}:refs/heads/older", cwd=seed)
    _git("config", "--replace-all", "remote.origin.fetch", "+refs/heads/older:refs/remotes/origin/main", cwd=install)

    code, out, err = _update(tmp_path, install, fork)

    assert _git("rev-parse", "HEAD", cwd=install) == commits["past0"]
    assert code != 0, out + err
    assert REACHED not in out
    assert "not main at" in err and "service user's git configuration" in err, err


def test_a_run_that_cannot_read_the_release_tags_refuses(tmp_path: Path) -> None:
    """A fresh clone, then root's `ls-remote` fails (the network went): root cannot tell which
    release is meant, and builds nothing rather than take any commit of main."""
    install, fork, _seed, _commits = _world(tmp_path)
    shutil.rmtree(install)
    (tmp_path / "plain").mkdir()
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    real = shutil.which("git")
    (stubs / "git").write_text(f'#!/bin/bash\nfor a in "$@"; do [ "$a" = ls-remote ] && exit 128; done\nexec "{real}" "$@"\n')
    (stubs / "git").chmod(0o755)
    _host_stand_ins(tmp_path)

    proc = _run(tmp_path, _step_3(install, tmp_path / "plain"), for_real=False, fork=fork)

    assert proc.returncode != 0, proc.stdout + proc.stderr
    assert REACHED not in proc.stdout
    assert "could not read the release tags" in proc.stderr, proc.stderr


def _shallow(tmp_path: Path, *, tags: bool) -> tuple[Path, Path, dict[str, str]]:
    """An installation cloned one commit deep, as install-test.yml's checkout is, one commit behind
    main; the fork keeps its release tags, or has none."""
    install, fork, seed, commits = _world(tmp_path, installed="past0", past=2)
    shutil.rmtree(install)
    if not tags:
        for tag in ("v0.3.0", "v0.3.1"):
            _git("push", "-q", str(fork), f":refs/tags/{tag}", cwd=seed)
    _git("push", "-q", "-f", str(fork), f"{commits['past0']}:refs/heads/main", cwd=seed)
    _git("clone", "-q", "--depth", "1", "-b", "main", fork.as_uri(), str(install), cwd=tmp_path)
    _git("push", "-q", "-f", str(fork), "main", cwd=seed)
    _git("remote", "set-url", "origin", str(fork), cwd=install)
    return install, fork, commits


def test_a_shallow_installation_of_a_repository_without_releases_still_updates_to_main(tmp_path: Path) -> None:
    """Its walk meets a parent it does not hold; with no tag to place, main is all root needs."""
    install, fork, commits = _shallow(tmp_path, tags=False)

    code, out, err = _update(tmp_path, install, fork)

    assert code == 0, err
    assert REACHED in out
    assert _git("rev-parse", "HEAD", cwd=install) == commits["past1"]


def test_a_shallow_installation_cannot_place_the_release_tags_and_refuses(tmp_path: Path) -> None:
    """Where the walk stops short, a commit it never met may be a newer release (one the service user
    could also have withheld): root cannot tell which release is meant, and builds nothing."""
    install, fork, _commits = _shallow(tmp_path, tags=True)

    code, out, err = _update(tmp_path, install, fork)

    assert code != 0, out + err
    assert REACHED not in out
    assert "nor where they stand" in err, err


# ── What still passes ──────────────────────────────────────────────────────────────────────────────


def test_an_update_lands_on_the_newest_release_with_main_past_it(tmp_path: Path) -> None:
    install, fork, _seed, commits = _world(tmp_path)

    code, out, err = _update(tmp_path, install, fork)

    assert code == 0, err
    assert REACHED in out
    assert _git("rev-parse", "HEAD", cwd=install) == commits["v0.3.1"]


def test_an_installation_past_the_newest_release_stays_where_it_is(tmp_path: Path) -> None:
    """install_target's NEVER BACK: an installation that followed main past the release keeps its
    commit, which root cannot compute but holds the release and is on main."""
    install, fork, seed, commits = _world(tmp_path, installed="past0", past=2)

    code, out, err = _update(tmp_path, install, fork)

    assert code == 0, err
    assert REACHED in out
    assert _git("rev-parse", "HEAD", cwd=install) == commits["past0"]
    assert _git("rev-parse", "main", cwd=seed) == commits["past1"], "main is past the installation"


def test_on_the_update_channel_main_an_update_lands_on_main(tmp_path: Path) -> None:
    install, fork, _seed, commits = _world(tmp_path)

    code, out, err = _update(tmp_path, install, fork, before="export BALANCE_UPDATE_CHANNEL=main\n")

    assert code == 0, err
    assert REACHED in out
    assert _git("rev-parse", "HEAD", cwd=install) == commits["past0"]


@pytest.mark.parametrize(("published", "lands"), [((), "v0.3.1"), (("0.3.0",), "v0.3.0"), (("0.3.0", "0.3.1"), "v0.3.1")])
def test_the_release_root_means_is_install_targets_newest_published(
    tmp_path: Path, published: tuple[str, ...], lands: str
) -> None:
    """A newer release that does not attach this machine's dashboard yet is passed over by both."""
    install, fork, _seed, commits = _world(tmp_path)

    code, out, err = _update(tmp_path, install, fork, before=_published(tmp_path, *published))

    assert code == 0, err
    assert REACHED in out
    assert _git("rev-parse", "HEAD", cwd=install) == commits[lands]


def test_kept_back_to_a_release_older_than_the_published_one_is_refused(tmp_path: Path) -> None:
    install, fork, _seed, commits = _world(tmp_path)
    _git("config", "remote.origin.tagOpt", "--no-tags", cwd=install)

    code, out, err = _update(tmp_path, install, fork, before=_published(tmp_path, "0.3.0", "0.3.1"))

    assert _git("rev-parse", "HEAD", cwd=install) == commits["v0.3.0"]
    assert code != 0, out + err
    assert "older than v0.3.1" in err, err


def test_a_tip_the_clone_does_not_hold_is_left_out_of_the_walk_not_the_whole_walk(tmp_path: Path) -> None:
    """#2261 item 1: `rev-list` over every tip fails on one the clone lacks, and the anchor took no
    tree at all. A commit of main the clone does not hold is left out and named; the others hold."""
    install, _fork, _seed, commits = _world(tmp_path, installed="v0.3.1", past=0)
    missing = "1" * 40
    script = (
        "set -euo pipefail\nSUDO=''\n"
        + f'INSTALL_DIR="{install}"\nANCHOR_DIR="{tmp_path / "anchor"}"\nANCHOR_TIPS="{commits["v0.3.1"]} {missing}"\n'
        + "repo_git() { local dir=\"$1\"; shift; git -c safe.directory=\"$dir\" -C \"$dir\" \"$@\"; }\n"
        + _block("anchor_tree_of_head() {", "}")
        + "anchor_tree_of_head\n"
    )
    (tmp_path / "anchor").mkdir()
    proc = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=60)

    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == _git("rev-parse", "HEAD^{tree}", cwd=install), proc.stderr
    assert missing in proc.stderr
