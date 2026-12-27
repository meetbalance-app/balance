"""A new installation, and a re-run of the installer, take the newest release, not main (#2085).

The owner's decision of 5 October 2026: installations follow the release tags, each with a bundle
made by the release, so that nothing is built on the box. install.sh cloned or reset to origin/main
on every path of step 3. It now puts the local `main` on the newest `vX.Y.Z` tag that origin/main
holds (the backend starts only from a main that origin/main holds, #1362), and follows origin/main
as before only where the repository has no release. A pre-release is never one. An installation
that already holds the newest release and more, because it followed main before this, is never
moved back: its database may carry a migration the release's code cannot start on.

These run install.sh's REAL clone/reset block and its release helpers (test_install_remote_url's
harness: cut out by their fences, the database guards stubbed) against sandbox repositories with
tags, and read HEAD, the branch and the release step 5 is told about afterwards.
"""

from __future__ import annotations

import os
import platform
import subprocess
from pathlib import Path

import pytest

from tests.test_install_remote_url import (
    INSTALL_SH,
    NO_SERVICE_USER,
    UPSTREAM,
    _block,
    _git,
    _git_pieces,
    _install_sh_pieces,
    _keep_origin_piece,
    published_pieces,
    release_pieces,
)


def _commit(seed: Path, message: str, files: dict[str, str] | None = None) -> str:
    for name, body in (files or {}).items():
        (seed / name).write_text(body, encoding="utf-8")
        _git("add", name, cwd=seed)
    _git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", message, cwd=seed)
    return _git("rev-parse", "HEAD", cwd=seed)


def _tag(seed: Path, name: str) -> None:
    _git("-c", "user.name=t", "-c", "user.email=t@t", "tag", "-a", name, "-m", name, cwd=seed)


def _upstream(tmp: Path) -> tuple[Path, Path, dict[str, str]]:
    """A repository whose main runs v0.1.0, v0.2.0, a pre-release past it and two commits more, with
    a v0.9.0 on a side branch main never merged; returns (bare, seed, commits by name)."""
    seed = tmp / "seed"
    seed.mkdir()
    _git("init", "-q", cwd=seed)
    commits = {"v0.1.0": _commit(seed, "first release")}
    _git("branch", "-M", "main", cwd=seed)
    _tag(seed, "v0.1.0")
    commits["v0.2.0"] = _commit(seed, "second release", {"release.txt": "0.2.0\n"})
    _tag(seed, "v0.2.0")
    commits["rc"] = _commit(seed, "a candidate")
    _tag(seed, "v0.3.0-rc.1")
    _git("rm", "-q", "release.txt", cwd=seed)
    commits["past"] = _commit(seed, "past the release, and release.txt gone again")
    commits["main"] = _commit(seed, "main")
    _git("switch", "-q", "-c", "side", commits["v0.2.0"], cwd=seed)
    commits["side"] = _commit(seed, "never merged")
    _tag(seed, "v0.9.0")
    _git("switch", "-q", "main", cwd=seed)
    bare = tmp / "upstream.git"
    _git("init", "-q", "--bare", "-b", "main", str(bare), cwd=tmp)
    _git("push", "-q", str(bare), "main", "side", "--tags", cwd=seed)
    return bare, seed, commits


def _run(tmp: Path, *, root_dir: Path, install_dir: Path, upstream: Path, downloads: Path | None = None) -> dict[str, str]:
    """The real block with BALANCE_REPO_URL naming `upstream`; returns HEAD, the branch and the
    release HEAD stands on, as step 3 hands it to step 5. With `downloads`, the releases are asked
    there whether they are published (BALANCE_RELEASE_DOWNLOADS, as install-test.yml names a mirror)."""
    script = (
        "set -euo pipefail\n"
        'SUDO=""\n'
        f'REPO_URL_DEFAULT="{UPSTREAM}"\n'
        "snapshot_db_before_reset() { :; }\n"
        "refuse_wipe_if_db_present() { :; }\n"
        f'ROOT_DIR="{root_dir}"\n'
        f'INSTALL_DIR="{install_dir}"\n'
        + NO_SERVICE_USER
        + (published_pieces() if downloads else "")
        + _install_sh_pieces()
        + 'echo "HEAD=$(git -C "$INSTALL_DIR" rev-parse HEAD)"\n'
        + 'echo "BRANCH=$(git -C "$INSTALL_DIR" rev-parse --abbrev-ref HEAD)"\n'
        + 'echo "RELEASE=$(declare -F release_at_head >/dev/null && release_at_head "$INSTALL_DIR")"\n'
        + 'echo "NOT_UPDATED=${NOT_UPDATED:-}"\n'
    )
    env = {k: v for k, v in os.environ.items() if k != "BALANCE_REPO_URL"}
    env.update({"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_TERMINAL_PROMPT": "0", "GH_TOKEN": "", "BALANCE_REPO_URL": str(upstream)})
    env.pop("BALANCE_RELEASE_DOWNLOADS", None)
    if downloads:
        env["BALANCE_RELEASE_DOWNLOADS"] = downloads.as_uri()
    proc = subprocess.run(["bash", "-c", script], cwd=tmp, env=env, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    return dict(line.split("=", 1) for line in proc.stdout.strip().splitlines()[-4:])


def _installed_at(tmp: Path, upstream: Path, commit: str) -> Path:
    """An installation from `upstream` whose main stands on `commit`."""
    install_dir = tmp / "opt-balance"
    _git("clone", "-q", str(upstream), str(install_dir), cwd=tmp)
    _git("checkout", "-q", "-B", "main", commit, cwd=install_dir)
    return install_dir


# ── A new installation ──────────────────────────────────────────────────────────────────────────


def test_a_new_installation_takes_the_newest_release_and_not_main(tmp_path: Path) -> None:
    upstream, _, commits = _upstream(tmp_path)
    nowhere = tmp_path / "nowhere"  # no .git here: the clone-from-URL path, as the one-liner takes
    nowhere.mkdir()

    found = _run(tmp_path, root_dir=nowhere, install_dir=tmp_path / "opt-balance", upstream=upstream)

    assert found["HEAD"] == commits["v0.2.0"], "neither main, the candidate past it, nor the tag main never merged"
    assert found["BRANCH"] == "main", "on main, where the backend unit starts (#1362)"
    assert found["RELEASE"] == "v0.2.0", "step 5 is told which release's bundles fit"


def test_a_clone_and_run_from_a_checkout_on_main_takes_the_newest_release(tmp_path: Path) -> None:
    upstream, _, commits = _upstream(tmp_path)
    checkout = tmp_path / "operator-checkout"
    _git("clone", "-q", str(upstream), str(checkout), cwd=tmp_path)
    _git("checkout", "-q", "main", cwd=checkout)

    found = _run(tmp_path, root_dir=checkout, install_dir=tmp_path / "opt-balance", upstream=upstream)

    assert (found["HEAD"], found["BRANCH"], found["RELEASE"]) == (commits["v0.2.0"], "main", "v0.2.0")


def test_without_a_release_a_new_installation_follows_main_as_before(tmp_path: Path) -> None:
    seed = tmp_path / "seed"
    seed.mkdir()
    _git("init", "-q", cwd=seed)
    _commit(seed, "one")
    _git("branch", "-M", "main", cwd=seed)
    head = _commit(seed, "two")
    _git("-c", "user.name=t", "-c", "user.email=t@t", "tag", "deploy-20261001T000000Z-abc", cwd=seed)
    bare = tmp_path / "fork.git"
    _git("init", "-q", "--bare", "-b", "main", str(bare), cwd=tmp_path)
    _git("push", "-q", str(bare), "main", "--tags", cwd=seed)
    nowhere = tmp_path / "nowhere"
    nowhere.mkdir()

    found = _run(tmp_path, root_dir=nowhere, install_dir=tmp_path / "opt-balance", upstream=bare)

    assert (found["HEAD"], found["BRANCH"], found["RELEASE"]) == (head, "main", "")


# ── An installation that is there already ─────────────────────────────────────────────────────


def test_an_installation_behind_the_newest_release_moves_to_it(tmp_path: Path) -> None:
    upstream, seed, commits = _upstream(tmp_path)
    install_dir = _installed_at(tmp_path, upstream, commits["v0.1.0"])

    found = _run(tmp_path, root_dir=seed, install_dir=install_dir, upstream=upstream)

    assert (found["HEAD"], found["BRANCH"], found["RELEASE"]) == (commits["v0.2.0"], "main", "v0.2.0")


def test_an_installation_past_the_newest_release_is_never_moved_back_nor_on_to_main(tmp_path: Path) -> None:
    """It followed main before #2085: its database may already carry a later migration. It stays
    until a newer release, and step 5 builds it, since no release's bundle fits it."""
    upstream, seed, commits = _upstream(tmp_path)
    install_dir = _installed_at(tmp_path, upstream, commits["past"])

    found = _run(tmp_path, root_dir=seed, install_dir=install_dir, upstream=upstream)

    assert found["HEAD"] == commits["past"]
    assert found["BRANCH"] == "main"
    assert found["RELEASE"] == ""


def test_run_inside_the_installation_on_a_clean_main_moves_to_the_newest_release(tmp_path: Path) -> None:
    upstream, _, commits = _upstream(tmp_path)
    install_dir = _installed_at(tmp_path, upstream, commits["v0.1.0"])

    found = _run(tmp_path, root_dir=install_dir, install_dir=install_dir, upstream=upstream)

    assert (found["HEAD"], found["BRANCH"], found["RELEASE"], found["NOT_UPDATED"]) == (
        commits["v0.2.0"], "main", "v0.2.0", "")


def test_run_inside_the_installation_refuses_an_untracked_file_the_release_would_overwrite(tmp_path: Path) -> None:
    """The collision is read against the commit the reset goes to: the release holds `release.txt`,
    which a reset to it would overwrite without a word (#1148), while origin/main no longer does."""
    upstream, _, commits = _upstream(tmp_path)
    install_dir = _installed_at(tmp_path, upstream, commits["v0.1.0"])
    (install_dir / "release.txt").write_text("mine\n", encoding="utf-8")

    found = _run(tmp_path, root_dir=install_dir, install_dir=install_dir, upstream=upstream)

    assert found["HEAD"] == commits["v0.1.0"]
    assert "release.txt" in found["NOT_UPDATED"]
    assert (install_dir / "release.txt").read_text(encoding="utf-8") == "mine\n"


# ── A tag is a release only with its notes on main (#2221) ──────────────────────────────────────


def _stray_tag_on_an_old_commit(seed: Path, bare: Path, commits: dict[str, str]) -> None:
    """main carries the notes of v0.1.0 and v0.2.0, as release.yml requires before it publishes
    (#2161), and a `v9.9.9` pushed by hand stands on v0.1.0's commit, with none."""
    (seed / "docs" / "releases").mkdir(parents=True)
    commits["main"] = _commit(seed, "the release notes", {
        "docs/releases/v0.1.0.md": "v0.1.0\n", "docs/releases/v0.2.0.md": "v0.2.0\n"})
    _git("-c", "user.name=t", "-c", "user.email=t@t", "tag", "-a", "v9.9.9", commits["v0.1.0"], "-m", "stray", cwd=seed)
    _git("push", "-q", str(bare), "main", "--tags", cwd=seed)


def test_a_stray_tag_without_its_notes_on_main_is_not_the_release_a_new_installation_takes(tmp_path: Path) -> None:
    upstream, seed, commits = _upstream(tmp_path)
    _stray_tag_on_an_old_commit(seed, upstream, commits)
    nowhere = tmp_path / "nowhere"
    nowhere.mkdir()

    found = _run(tmp_path, root_dir=nowhere, install_dir=tmp_path / "opt-balance", upstream=upstream)

    assert (found["HEAD"], found["BRANCH"], found["RELEASE"]) == (commits["v0.2.0"], "main", "v0.2.0"), \
        "not v9.9.9's old commit"


def test_a_stray_tag_without_its_notes_on_main_does_not_stop_an_installation_behind_the_release(tmp_path: Path) -> None:
    upstream, seed, commits = _upstream(tmp_path)
    _stray_tag_on_an_old_commit(seed, upstream, commits)
    install_dir = _installed_at(tmp_path, upstream, commits["v0.1.0"])

    found = _run(tmp_path, root_dir=seed, install_dir=install_dir, upstream=upstream)

    assert (found["HEAD"], found["BRANCH"], found["RELEASE"]) == (commits["v0.2.0"], "main", "v0.2.0")


# ── A tag whose release is not published yet is not the release (#2223) ─────────────────────────


# The name the bundle helper asks a release for on this machine (scripts/install_prebuilt_bundle.sh).
BUNDLE = {"x86_64": "linux-x64", "amd64": "linux-x64", "aarch64": "linux-arm64", "arm64": "linux-arm64"}.get(platform.machine())
needs_a_bundle_machine = pytest.mark.skipif(BUNDLE is None, reason="no release builds a dashboard for this machine")


def _publish(downloads: Path, version: str) -> None:
    """What release.yml uploads last, as the helper's `--available` reads it: the dashboard's checksum."""
    (downloads / f"v{version}").mkdir(parents=True, exist_ok=True)
    (downloads / f"v{version}" / f"balance-frontend-{version}-{BUNDLE}.tar.gz.sha256").write_text("0" * 64 + "\n", encoding="utf-8")


def _with_an_unpublished_tag(tmp: Path) -> tuple[Path, Path, dict[str, str], Path]:
    """_upstream's main with v0.3.0 on its tip, whose release is not published yet, while v0.1.0 and
    v0.2.0 are; returns (bare, seed, commits, the downloads directory)."""
    upstream, seed, commits = _upstream(tmp)
    _tag(seed, "v0.3.0")
    _git("push", "-q", str(upstream), "--tags", cwd=seed)
    downloads = tmp / "downloads"
    for version in ("0.1.0", "0.2.0"):
        _publish(downloads, version)
    return upstream, seed, commits, downloads


def _the_updater_reads(downloads: Path, version: str) -> int:
    """The updater's own question for a release, asked of the bundle helper (apply_update.sh's release_attaches)."""
    env = {**os.environ, "BALANCE_RELEASE_DOWNLOADS": downloads.as_uri()}
    return subprocess.run(["bash", str(INSTALL_SH.parent / "scripts" / "install_prebuilt_bundle.sh"), "--available", "--version", version],
                          env=env, capture_output=True, text=True, check=False, timeout=60).returncode


@needs_a_bundle_machine
def test_a_new_installation_passes_over_a_tag_whose_release_is_not_published_yet(tmp_path: Path) -> None:
    """The issue's proof: v0.3.0 is tagged and its release is being published (or failed to): the
    updater passes it over, and the installer now does too."""
    upstream, _, commits, downloads = _with_an_unpublished_tag(tmp_path)
    nowhere = tmp_path / "nowhere"
    nowhere.mkdir()
    assert (_the_updater_reads(downloads, "0.3.0"), _the_updater_reads(downloads, "0.2.0")) == (1, 0), "the updater's rule"

    found = _run(tmp_path, root_dir=nowhere, install_dir=tmp_path / "opt-balance", upstream=upstream, downloads=downloads)

    assert (found["HEAD"], found["BRANCH"], found["RELEASE"]) == (commits["v0.2.0"], "main", "v0.2.0"), "not the unpublished v0.3.0"


@needs_a_bundle_machine
def test_a_new_installation_takes_that_tag_once_its_release_is_published(tmp_path: Path) -> None:
    upstream, _, commits, downloads = _with_an_unpublished_tag(tmp_path)
    _publish(downloads, "0.3.0")
    nowhere = tmp_path / "nowhere"
    nowhere.mkdir()

    found = _run(tmp_path, root_dir=nowhere, install_dir=tmp_path / "opt-balance", upstream=upstream, downloads=downloads)

    assert (found["HEAD"], found["BRANCH"], found["RELEASE"]) == (commits["main"], "main", "v0.3.0")


@needs_a_bundle_machine
def test_an_installation_behind_moves_to_the_newest_published_release(tmp_path: Path) -> None:
    upstream, seed, commits, downloads = _with_an_unpublished_tag(tmp_path)
    install_dir = _installed_at(tmp_path, upstream, commits["v0.1.0"])

    found = _run(tmp_path, root_dir=seed, install_dir=install_dir, upstream=upstream, downloads=downloads)

    assert (found["HEAD"], found["BRANCH"], found["RELEASE"]) == (commits["v0.2.0"], "main", "v0.2.0")


@needs_a_bundle_machine
def test_where_no_release_attaches_a_bundle_the_newest_tag_is_taken(tmp_path: Path) -> None:
    """Releases before #2085, a fork, a private repository: none attaches one, and the newest is
    taken and built, as the updater does."""
    upstream, _, commits, _ = _with_an_unpublished_tag(tmp_path)
    nowhere = tmp_path / "nowhere"
    nowhere.mkdir()
    empty = tmp_path / "no-bundles"
    empty.mkdir()

    found = _run(tmp_path, root_dir=nowhere, install_dir=tmp_path / "opt-balance", upstream=upstream, downloads=empty)

    assert (found["HEAD"], found["RELEASE"]) == (commits["main"], "v0.3.0")


# ── The header says where the run goes ─────────────────────────────────────────────────────────


def _header(tmp: Path, install_dir: Path, upstream: Path) -> tuple[str, str]:
    fns = "".join(_block(f"{name}() {{", "}") for name in (
        "balance_version", "repo_web_url", "whats_new_lines", "whats_new", "update_would_fetch", "versions_for_update"))
    script = (
        "set -euo pipefail\n"
        'SUDO=""\n'
        f'REPO_URL_DEFAULT="{UPSTREAM}"\n'
        f'ROOT_DIR="{tmp / "elsewhere"}"\n'
        f'INSTALL_DIR="{install_dir}"\n'
        + _block("# The repository a run fetches from, and its credential", 'REPO_URL_PERSISTED="$(strip_url_credentials "$REPO_URL")"')
        + _keep_origin_piece()
        + NO_SERVICE_USER
        + _git_pieces()
        + release_pieces()
        + "FROM_VERSION='' TO_VERSION='' WHATS_LINK='' WHATS_MORE='' CHANGES_LINE=''\nWHATS_NEW=()\n"
        + fns
        + "versions_for_update >/dev/null 2>&1\n"
        + 'echo "$FROM_VERSION|$TO_VERSION"\n'
    )
    env = {k: v for k, v in os.environ.items() if k != "BALANCE_REPO_URL"}
    env.update({"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_TERMINAL_PROMPT": "0", "GH_TOKEN": "", "BALANCE_REPO_URL": str(upstream)})
    proc = subprocess.run(["bash", "-c", script], cwd=tmp, env=env, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    before, after = proc.stdout.strip().splitlines()[-1].split("|")
    return before, after


def test_the_header_of_an_update_names_the_release_it_goes_to(tmp_path: Path) -> None:
    upstream, _, commits = _upstream(tmp_path)
    assert INSTALL_SH.is_file()
    install_dir = _installed_at(tmp_path, upstream, commits["v0.1.0"])
    assert _header(tmp_path, install_dir, upstream) == ("0.1.0", "0.2.0")


def test_the_header_of_an_installation_past_the_release_names_no_move(tmp_path: Path) -> None:
    upstream, _, commits = _upstream(tmp_path)
    install_dir = _installed_at(tmp_path, upstream, commits["past"])
    before, after = _header(tmp_path, install_dir, upstream)
    assert before == after, "it stays where it is"
