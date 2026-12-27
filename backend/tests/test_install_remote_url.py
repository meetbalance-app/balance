"""The remote an install leaves behind is the repository it installed FROM (#755).

Three defects were read in install.sh and reproduced with the same git commands on 4 September
2026: a private fork's origin was reset to upstream after the fetch, BALANCE_REPO_URL was reset
the same way, and "clone and run" left origin on the directory the operator stood in. These tests
run the REAL clone/reset block of install.sh — extracted by its own fences, with the two database
guards stubbed and SUDO empty — against sandbox repositories, and read `git remote get-url origin`
afterwards. A test that only grepped for the new variable would pass a script that never ran it.

INSTALL_SH_UNDER_TEST points them at another copy of the installer (main's, to show a test red).
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
INSTALL_SH = Path(os.environ.get("INSTALL_SH_UNDER_TEST") or REPO_ROOT / "install.sh")
UPSTREAM = "https://github.com/meetbalance-app/balance"

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")


def _block(start_marker: str, end_line: str) -> str:
    """The lines of install.sh from the line holding `start_marker` to the next line equal to `end_line`."""
    lines = INSTALL_SH.read_text(encoding="utf-8").splitlines()
    start = next(i for i, line in enumerate(lines) if start_marker in line)
    end = next(i for i in range(start + 1, len(lines)) if lines[i] == end_line)
    return "\n".join(lines[start : end + 1]) + "\n"


# What step 1 runs before any fetch (#2043): without BALANCE_REPO_URL an existing install keeps its
# own origin. Cut out only when the installer under test has it, and called only when defined, so an
# installer without it fails these tests on what they assert, not on a missing command.
KEEP_ORIGIN = "repo_url_from_existing_origin"


def _keep_origin_piece() -> str:
    fn = _block(f"{KEEP_ORIGIN}() {{", "}") if f"\n{KEEP_ORIGIN}() {{\n" in INSTALL_SH.read_text(encoding="utf-8") else ""
    return fn + f"declare -F {KEEP_ORIGIN} >/dev/null && {KEEP_ORIGIN}\n"


def _install_sh_pieces() -> str:
    """The URL derivation (with strip_url_credentials), step 1's origin rule, the release helpers
    and the clone/reset block, verbatim."""
    derivation = _block("# The repository a run fetches from, and its credential", 'REPO_URL_PERSISTED="$(strip_url_credentials "$REPO_URL")"')
    # From the `NOT_UPDATED=""` the script sets just above the fence: the #1148 block READS it
    # under `set -u`, and a harness that starts at the fence ran the block without it.
    clone_block = _block('NOT_UPDATED=""', "fi")
    return derivation + _keep_origin_piece() + _git_pieces() + release_pieces() + clone_block


# Where step 3 puts main (#2085): the newest release tag, or origin/main on the update channel `main`.
# Cut out only when the installer under test has them, like the origin rule above, so main's
# installer fails the release tests on what they assert.
RELEASE_HELPERS = ("env_value", "follows_main", "newest_release_tag", "install_target", "to_newest_release", "release_at_head")


def release_pieces() -> str:
    text = INSTALL_SH.read_text(encoding="utf-8")
    return "".join(_block(f"{name}() {{", "}") for name in RELEASE_HELPERS if f"\n{name}() {{\n" in text)


# Whether a tag's release is published (#2223), asked over the network: cut only by a harness that
# names where to ask (BALANCE_RELEASE_DOWNLOADS), so no other harness reaches GitHub. Without it a tag
# reads as unpublished, and the newest is taken, as before.
PUBLISHED_HELPERS = ("repo_web_url", "release_published")


def published_pieces() -> str:
    text = INSTALL_SH.read_text(encoding="utf-8")
    return "".join(_block(f"{name}() {{", "}") for name in PUBLISHED_HELPERS if f"\n{name}() {{\n" in text)


# The installer's git in the installation, and the hand-back before it (#2190), cut when present.
GIT_PIECES = ("repo_git", "repo_back_to_the_service_user")


def _git_pieces() -> str:
    text = INSTALL_SH.read_text(encoding="utf-8")
    return "".join(_block(f"{name}() {{", "}") for name in GIT_PIECES if f"\n{name}() {{\n" in text)


# A box with no service user, whatever the host has: these tests are about where the run fetches
# from; that the service user runs the git once it exists is test_install_git_runs_as_the_service_user.py.
NO_SERVICE_USER = 'id() { if [[ "$*" == "-u balance" ]]; then return 1; fi; command id "$@"; }\n'


def _git(*args: str, cwd: Path) -> str:
    env = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_TERMINAL_PROMPT": "0"}
    return subprocess.run(["git", *args], cwd=cwd, env=env, check=True, capture_output=True, text=True).stdout.strip()


def _bare_with_main(path: Path, seed: Path) -> None:
    _git("init", "-q", "--bare", str(path), cwd=seed.parent)
    _git("push", "-q", str(path), "main", cwd=seed)


@pytest.fixture
def sandbox(tmp_path: Path) -> dict[str, Path]:
    seed = tmp_path / "seed"
    seed.mkdir()
    _git("init", "-q", cwd=seed)
    _git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "seed", cwd=seed)
    _git("branch", "-M", "main", cwd=seed)
    fork = tmp_path / "fork.git"
    _bare_with_main(fork, seed)
    return {"seed": seed, "fork": fork, "tmp": tmp_path}


def _run_install_block(tmp: Path, *, root_dir: Path, install_dir: Path, env: dict[str, str]) -> str:
    """Run install.sh's real URL derivation + clone/reset block with the DB guards stubbed."""
    script = (
        "set -euo pipefail\n"
        'SUDO=""\n'
        + NO_SERVICE_USER
        + f'REPO_URL_DEFAULT="{UPSTREAM}"\n'
        "snapshot_db_before_reset() { :; }\n"
        "refuse_wipe_if_db_present() { :; }\n"
        f'ROOT_DIR="{root_dir}"\n'
        f'INSTALL_DIR="{install_dir}"\n'
        + _install_sh_pieces()
        + 'git -C "$INSTALL_DIR" remote get-url origin\n'
    )
    full_env = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_TERMINAL_PROMPT": "0", **env}
    proc = subprocess.run(["bash", "-c", script], cwd=tmp, env=full_env, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    return proc.stdout.strip().splitlines()[-1]


def test_strip_url_credentials_drops_only_the_credential_of_an_http_url() -> None:
    fn = _block("strip_url_credentials() {", "}")
    cases = {
        "https://ghp_secret@github.com/me/balance": "https://github.com/me/balance",
        "https://user:ghp_secret@github.com/me/balance.git": "https://github.com/me/balance.git",
        "https://github.com/meetbalance-app/balance": "https://github.com/meetbalance-app/balance",
        "ssh://git@git.example.org/me/balance.git": "ssh://git@git.example.org/me/balance.git",
        "git@github.com:me/balance.git": "git@github.com:me/balance.git",
        "/srv/upstream.git": "/srv/upstream.git",
    }
    for url, expected in cases.items():
        out = subprocess.run(["bash", "-c", fn + f'strip_url_credentials "{url}"'], capture_output=True, text=True, check=True)
        assert out.stdout.strip() == expected, url


def test_a_private_fork_with_a_token_keeps_the_fork_as_origin_without_the_token(sandbox: dict[str, Path]) -> None:
    """Defect A: the existing-repo path used to reset origin to upstream after the fetch."""
    install_dir = sandbox["tmp"] / "opt-balance"
    _git("clone", "-q", str(sandbox["fork"]), str(install_dir), cwd=sandbox["tmp"])
    fork_url_with_token = f"https://ghp_secret@localhost/{sandbox['fork']}"
    # The fetch must reach a real repository: the token URL is unreachable, so the run reads the
    # scrubbed value through BALANCE_REPO_URL's path instead — REPO_URL carries what the user gave.
    origin = _run_install_block(
        sandbox["tmp"], root_dir=sandbox["seed"], install_dir=install_dir,
        env={"GH_TOKEN": "", "BALANCE_REPO_URL": str(sandbox["fork"])},
    )
    assert origin == str(sandbox["fork"])
    # And with a credential in the URL, the credential is the only thing that goes.
    fn = _block("strip_url_credentials() {", "}")
    out = subprocess.run(["bash", "-c", fn + f'strip_url_credentials "{fork_url_with_token}"'], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == f"https://localhost/{sandbox['fork']}"


def test_balance_repo_url_survives_the_clone_from_url_path(sandbox: dict[str, Path]) -> None:
    """Defect B: the clone-from-URL path used to reset origin to upstream."""
    install_dir = sandbox["tmp"] / "opt-balance"
    root_dir = sandbox["tmp"] / "nowhere"  # no .git here: the fixed-URL branch is taken
    root_dir.mkdir()
    origin = _run_install_block(
        sandbox["tmp"], root_dir=root_dir, install_dir=install_dir,
        env={"GH_TOKEN": "", "BALANCE_REPO_URL": str(sandbox["fork"])},
    )
    assert origin == str(sandbox["fork"])


def test_clone_and_run_points_origin_at_where_the_checkout_came_from(sandbox: dict[str, Path]) -> None:
    """Defect C: the clone-from-local-checkout path left origin on the operator's directory."""
    checkout = sandbox["tmp"] / "operator-checkout"
    _git("clone", "-q", str(sandbox["fork"]), str(checkout), cwd=sandbox["tmp"])
    install_dir = sandbox["tmp"] / "opt-balance"
    origin = _run_install_block(
        sandbox["tmp"], root_dir=checkout, install_dir=install_dir, env={"GH_TOKEN": ""},
    )
    assert origin == str(sandbox["fork"])
    assert origin != str(checkout)


def test_a_checkout_without_an_origin_falls_back_to_the_public_repository(sandbox: dict[str, Path]) -> None:
    install_dir = sandbox["tmp"] / "opt-balance"
    origin = _run_install_block(
        sandbox["tmp"], root_dir=sandbox["seed"], install_dir=install_dir, env={"GH_TOKEN": ""},
    )
    assert origin == UPSTREAM


# RUN FROM INSIDE ITS OWN INSTALL (ROOT_DIR == INSTALL_DIR). Measured 5 September 2026 on the
# website host: `bash install.sh <token>` from /opt/balance rebuilt yesterday's code twice and said
# nothing, and the site served the previous installer all morning. The block now updates a clean
# main and says loudly when it does not. These run the real block against a sandbox origin that
# is one commit ahead.


def _run_in_place(tmp: Path, *, install_dir: Path, env: dict[str, str]) -> tuple[str, str, str]:
    """Run the block with ROOT_DIR == INSTALL_DIR; returns (HEAD, NOT_UPDATED, stderr)."""
    script = (
        "set -euo pipefail\n"
        'SUDO=""\n'
        + NO_SERVICE_USER
        + f'REPO_URL_DEFAULT="{UPSTREAM}"\n'
        "snapshot_db_before_reset() { :; }\n"
        "refuse_wipe_if_db_present() { :; }\n"
        f'ROOT_DIR="{install_dir}"\n'
        f'INSTALL_DIR="{install_dir}"\n'
        + _install_sh_pieces()
        + 'echo "HEAD=$(git -C "$INSTALL_DIR" rev-parse HEAD)"\n'
        + 'echo "NOT_UPDATED=${NOT_UPDATED:-}"\n'
    )
    full_env = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_TERMINAL_PROMPT": "0", **env}
    proc = subprocess.run(["bash", "-c", script], cwd=tmp, env=full_env, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    values = dict(line.split("=", 1) for line in proc.stdout.strip().splitlines()[-2:])
    return values["HEAD"], values["NOT_UPDATED"], proc.stderr


def _install_one_behind(sandbox: dict[str, Path]) -> tuple[Path, str]:
    """A clone of the fork, then one more commit pushed to the fork; returns (clone, fork head)."""
    install_dir = sandbox["tmp"] / "opt-balance"
    _git("clone", "-q", str(sandbox["fork"]), str(install_dir), cwd=sandbox["tmp"])
    # The bare fork's HEAD names a branch it does not have (init.defaultBranch is not `main`
    # under GIT_CONFIG_GLOBAL=/dev/null), so the clone starts without a checked-out branch.
    # A real install always stands on main; put the sandbox in the same state.
    _git("checkout", "-q", "main", cwd=install_dir)
    _git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "newer", cwd=sandbox["seed"])
    _git("push", "-q", str(sandbox["fork"]), "main", cwd=sandbox["seed"])
    return install_dir, _git("rev-parse", "HEAD", cwd=sandbox["seed"])


def _seed_commits_a_file(sandbox: dict[str, Path], name: str, content: str) -> str:
    """Commit one tracked file to the seed and push it to the fork; returns the new head."""
    (sandbox["seed"] / name).write_text(content, encoding="utf-8")
    _git("add", name, cwd=sandbox["seed"])
    _git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", f"adds {name}", cwd=sandbox["seed"])
    _git("push", "-q", str(sandbox["fork"]), "main", cwd=sandbox["seed"])
    return _git("rev-parse", "HEAD", cwd=sandbox["seed"])


def test_run_from_inside_the_install_on_a_clean_main_updates_it(sandbox: dict[str, Path]) -> None:
    install_dir, newest = _install_one_behind(sandbox)
    head, not_updated, _ = _run_in_place(
        sandbox["tmp"], install_dir=install_dir, env={"GH_TOKEN": "", "BALANCE_REPO_URL": str(sandbox["fork"])}
    )
    assert head == newest, "a clean main inside the install is an update, not a rebuild"
    assert not_updated == ""


def _run_to_the_build(sandbox: dict[str, Path], install_dir: Path) -> subprocess.CompletedProcess[str]:
    """Run the block with ROOT_DIR == INSTALL_DIR and one line after it, where the build begins."""
    script = (
        "set -euo pipefail\n"
        'SUDO=""\n'
        + NO_SERVICE_USER
        + f'REPO_URL_DEFAULT="{UPSTREAM}"\n'
        "snapshot_db_before_reset() { :; }\n"
        "refuse_wipe_if_db_present() { :; }\n"
        f'ROOT_DIR="{install_dir}"\n'
        f'INSTALL_DIR="{install_dir}"\n'
        + _install_sh_pieces()
        + 'echo "REACHED-THE-BUILD"\n'
    )
    full_env = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_TERMINAL_PROMPT": "0",
                "GH_TOKEN": "", "BALANCE_REPO_URL": str(sandbox["fork"])}
    return subprocess.run(["bash", "-c", script], cwd=sandbox["tmp"], env=full_env, capture_output=True, text=True)


def test_run_from_inside_the_install_with_local_changes_stops_before_it_builds(sandbox: dict[str, Path]) -> None:
    """A changed TRACKED file: the one thing `reset --hard` would destroy, so it is never updated —
    and since #1362 (27 September 2026) the backend unit does not start from a main with changes
    either, while the migration after this block would move the database to them first. So the run
    stops here, and keeps the edit."""
    _seed_commits_a_file(sandbox, "a.txt", "one\n")
    install_dir, newest = _install_one_behind(sandbox)
    before = _git("rev-parse", "HEAD", cwd=install_dir)
    (install_dir / "a.txt").write_text("edited\n", encoding="utf-8")
    proc = _run_to_the_build(sandbox, install_dir)
    assert proc.returncode == 1, proc.stderr
    assert "REACHED-THE-BUILD" not in proc.stdout
    assert _git("rev-parse", "HEAD", cwd=install_dir) == before != newest, "local changes are never reset away"
    assert (install_dir / "a.txt").read_text(encoding="utf-8") == "edited\n"
    assert f"NOT UPDATING (local changes in {install_dir}), and not installing either" in proc.stderr
    assert "stops here (#1362)" in proc.stderr and "status" in proc.stderr
    assert "one-liner" in proc.stderr and "discard" in proc.stderr, "the message says what the one-liner does, not that it is a way out"


# #1148 — an untracked file used to read as "local changes" and block the update, though
# `reset --hard` leaves untracked files alone. Measured 14 September 2026 on the website host:
# one stray file, and the site stayed on the old code. The one untracked file the reset WOULD
# overwrite is one on a path origin/main now tracks; that one refuses by name.


def test_run_from_inside_the_install_with_an_untracked_file_updates_and_names_it(sandbox: dict[str, Path]) -> None:
    install_dir, newest = _install_one_behind(sandbox)
    (install_dir / "notitie.txt").write_text("kept\n", encoding="utf-8")
    head, not_updated, _ = _run_in_place(
        sandbox["tmp"], install_dir=install_dir, env={"GH_TOKEN": "", "BALANCE_REPO_URL": str(sandbox["fork"])}
    )
    assert head == newest, "an untracked file cannot be lost by reset --hard, so it does not block the update"
    assert not_updated == ""
    assert (install_dir / "notitie.txt").read_text(encoding="utf-8") == "kept\n"


def test_run_from_inside_the_install_refuses_an_untracked_file_the_update_would_overwrite(sandbox: dict[str, Path]) -> None:
    install_dir = sandbox["tmp"] / "opt-balance"
    _git("clone", "-q", str(sandbox["fork"]), str(install_dir), cwd=sandbox["tmp"])
    _git("checkout", "-q", "main", cwd=install_dir)
    # The newer main adds `b.txt`; the install already holds an untracked `b.txt` of its own.
    newest = _seed_commits_a_file(sandbox, "b.txt", "theirs\n")
    before = _git("rev-parse", "HEAD", cwd=install_dir)
    (install_dir / "b.txt").write_text("mine\n", encoding="utf-8")
    head, not_updated, stderr = _run_in_place(
        sandbox["tmp"], install_dir=install_dir, env={"GH_TOKEN": "", "BALANCE_REPO_URL": str(sandbox["fork"])}
    )
    assert head == before != newest
    assert "b.txt" in not_updated, "the collision is refused BY NAME"
    assert "NOT UPDATING" in stderr
    assert (install_dir / "b.txt").read_text(encoding="utf-8") == "mine\n", "the file the reset would have overwritten is untouched"


def test_run_from_inside_the_install_on_another_branch_stops_before_it_builds(sandbox: dict[str, Path]) -> None:
    """#1362: the unit refuses a named branch other than main, and this run would migrate the
    database to the branch's schema before the restart that refuses — so it stops in the clone
    block, before anything after it (the build, the migration) can run."""
    install_dir, newest = _install_one_behind(sandbox)
    _git("switch", "-q", "-c", "feature", cwd=install_dir)
    before = _git("rev-parse", "HEAD", cwd=install_dir)
    proc = _run_to_the_build(sandbox, install_dir)
    assert proc.returncode == 1, proc.stderr
    assert "REACHED-THE-BUILD" not in proc.stdout
    assert _git("rev-parse", "HEAD", cwd=install_dir) == before != newest
    assert _git("branch", "--show-current", cwd=install_dir) == "feature"
    assert "NOT UPDATING (on branch 'feature', not main), and not installing either" in proc.stderr
    assert "stops here (#1362)" in proc.stderr and "switch main" in proc.stderr


def test_run_from_inside_the_install_on_a_detached_head_stops_before_it_builds(sandbox: dict[str, Path]) -> None:
    """#1362, the owner's decision of 27 September 2026: the unit refuses a detached HEAD too (a
    release tag, one checked-out commit), so the run stops before it builds and migrates, as on a
    named branch. It used to build, and the restart then refused."""
    install_dir, newest = _install_one_behind(sandbox)
    _git("checkout", "-q", "--detach", cwd=install_dir)
    before = _git("rev-parse", "HEAD", cwd=install_dir)
    proc = _run_to_the_build(sandbox, install_dir)
    assert proc.returncode == 1, proc.stderr
    assert "REACHED-THE-BUILD" not in proc.stdout
    assert _git("rev-parse", "HEAD", cwd=install_dir) == before != newest
    assert "NOT UPDATING (on a detached HEAD, not main), and not installing either" in proc.stderr
    assert "stops here (#1362)" in proc.stderr and "switch main" in proc.stderr


def test_run_from_inside_the_install_with_an_untracked_collision_still_builds(sandbox: dict[str, Path]) -> None:
    """An untracked file does not brake the unit, so the one case that is not updated and still
    built is the file on a path the update writes: refused by name, the rest built as before."""
    install_dir = sandbox["tmp"] / "opt-balance"
    _git("clone", "-q", str(sandbox["fork"]), str(install_dir), cwd=sandbox["tmp"])
    _git("checkout", "-q", "main", cwd=install_dir)
    _seed_commits_a_file(sandbox, "c.txt", "theirs\n")
    (install_dir / "c.txt").write_text("mine\n", encoding="utf-8")
    proc = _run_to_the_build(sandbox, install_dir)
    assert proc.returncode == 0, proc.stderr
    assert "REACHED-THE-BUILD" in proc.stdout
    assert "stops here" not in proc.stderr


# ── A run without BALANCE_REPO_URL keeps the origin an install has (#2043) ──────────────────────
# Found at the release test of 4 October 2026: the installer took REPO_URL from the variable or else
# the public repository, set origin to it, fetched and reset to its main, so a re-run without the
# variable (the one-liner, or /opt/balance/install.sh) moved a fork install onto the public main.
# REPO_URL_DEFAULT is a sandbox `upstream.git` here, with a main of its own, so a run that went
# there instead of to the fork shows in HEAD and in origin without any network.


def _repo(sandbox: dict[str, Path], name: str) -> tuple[Path, Path]:
    """A bare repository `<name>.git` whose main is a commit of its own; returns (bare, seed)."""
    seed = sandbox["tmp"] / f"{name}-seed"
    seed.mkdir()
    _git("init", "-q", cwd=seed)
    _git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", name, cwd=seed)
    _git("branch", "-M", "main", cwd=seed)
    bare = sandbox["tmp"] / f"{name}.git"
    _bare_with_main(bare, seed)
    return bare, seed


def _one_more_commit(seed: Path, bare: Path) -> str:
    _git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "newer", cwd=seed)
    _git("push", "-q", str(bare), "main", cwd=seed)
    return _git("rev-parse", "HEAD", cwd=seed)


def _run_reading_git(sandbox: dict[str, Path], *, upstream: Path, root_dir: Path, install_dir: Path,
                     env: dict[str, str] | None = None, body: str | None = None) -> dict[str, str]:
    """Run the real pieces (`body`, else the derivation, the origin rule and the clone/reset block)
    with no BALANCE_REPO_URL unless `env` gives one; returns the install's raw origin, HEAD and
    origin/main afterwards."""
    script = (
        "set -euo pipefail\n"
        'SUDO=""\n'
        + NO_SERVICE_USER
        + f'REPO_URL_DEFAULT="{upstream}"\n'
        "snapshot_db_before_reset() { :; }\n"
        "refuse_wipe_if_db_present() { :; }\n"
        f'ROOT_DIR="{root_dir}"\n'
        f'INSTALL_DIR="{install_dir}"\n'
        + (body if body is not None else _install_sh_pieces())
        + 'echo "ORIGIN=$(git -C "$INSTALL_DIR" config --get remote.origin.url)"\n'
        + 'echo "HEAD=$(git -C "$INSTALL_DIR" rev-parse HEAD)"\n'
        + 'echo "ORIGIN_MAIN=$(git -C "$INSTALL_DIR" rev-parse origin/main)"\n'
    )
    base = {k: v for k, v in os.environ.items() if k != "BALANCE_REPO_URL"}
    full_env = {**base, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_TERMINAL_PROMPT": "0", "GH_TOKEN": "", **(env or {})}
    proc = subprocess.run(["bash", "-c", script], cwd=sandbox["tmp"], env=full_env, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    return dict(line.split("=", 1) for line in proc.stdout.strip().splitlines()[-3:])


def test_a_rerun_without_the_variable_keeps_a_fork_install_on_the_fork(sandbox: dict[str, Path]) -> None:
    """(a) An existing checkout, run from elsewhere (the one-liner)."""
    upstream, _ = _repo(sandbox, "upstream")
    install_dir, newest = _install_one_behind(sandbox)
    found = _run_reading_git(sandbox, upstream=upstream, root_dir=sandbox["seed"], install_dir=install_dir)
    assert found["ORIGIN"] == str(sandbox["fork"]), "origin is still the fork"
    assert found["HEAD"] == newest, "the reset went to the fork's main"


def test_a_rerun_from_inside_without_the_variable_keeps_a_fork_install_on_the_fork(sandbox: dict[str, Path]) -> None:
    """(b) The same, run in place (/opt/balance/install.sh on a clean main)."""
    upstream, _ = _repo(sandbox, "upstream")
    install_dir, newest = _install_one_behind(sandbox)
    found = _run_reading_git(sandbox, upstream=upstream, root_dir=install_dir, install_dir=install_dir)
    assert found["ORIGIN"] == str(sandbox["fork"])
    assert found["HEAD"] == newest


def test_an_install_of_the_public_repository_still_updates_from_it(sandbox: dict[str, Path]) -> None:
    """(c) Origin is the public repository and no variable is given: as before."""
    upstream, upstream_seed = _repo(sandbox, "upstream")
    install_dir = sandbox["tmp"] / "opt-balance"
    _git("clone", "-q", str(upstream), str(install_dir), cwd=sandbox["tmp"])
    _git("checkout", "-q", "main", cwd=install_dir)
    newest = _one_more_commit(upstream_seed, upstream)
    found = _run_reading_git(sandbox, upstream=upstream, root_dir=sandbox["seed"], install_dir=install_dir)
    assert found["ORIGIN"] == str(upstream)
    assert found["HEAD"] == found["ORIGIN_MAIN"] == newest


def test_the_variable_still_wins_over_the_origin_an_install_has(sandbox: dict[str, Path]) -> None:
    """(d) BALANCE_REPO_URL names a third repository: origin and HEAD follow it."""
    upstream, _ = _repo(sandbox, "upstream")
    third, third_seed = _repo(sandbox, "third")
    install_dir, _ = _install_one_behind(sandbox)
    found = _run_reading_git(sandbox, upstream=upstream, root_dir=sandbox["seed"], install_dir=install_dir,
                             env={"BALANCE_REPO_URL": str(third)})
    assert found["ORIGIN"] == str(third)
    assert found["HEAD"] == _git("rev-parse", "HEAD", cwd=third_seed)


def test_a_credential_in_the_origin_is_used_for_the_fetch_and_not_kept(sandbox: dict[str, Path]) -> None:
    """(e) A raw origin with a token, reached through a rewrite in the install's own config. The
    token is taken out of the address before git sees it, so the rewrite matches the bare address."""
    upstream, _ = _repo(sandbox, "upstream")
    install_dir, newest = _install_one_behind(sandbox)
    _git("config", f"url.{sandbox['fork']}.insteadOf", "https://example.invalid/fork", cwd=install_dir)
    _git("remote", "set-url", "origin", "https://tok@example.invalid/fork", cwd=install_dir)
    found = _run_reading_git(sandbox, upstream=upstream, root_dir=sandbox["seed"], install_dir=install_dir)
    assert found["HEAD"] == newest, "the fetch went through the rewrite to the fork"
    assert found["ORIGIN"] == "https://example.invalid/fork", "the token is not left in .git/config"


def test_the_origin_is_read_raw_so_a_rewrite_is_not_persisted(sandbox: dict[str, Path]) -> None:
    """(f) The deploy key's rewrite (docs/self-hosting/updating.md) must not become the origin:
    `git remote get-url` would hand the run the rewritten address, and the run would keep it."""
    upstream, _ = _repo(sandbox, "upstream")
    install_dir, newest = _install_one_behind(sandbox)
    _git("config", f"url.{sandbox['fork']}.insteadOf", "https://example.invalid/fork", cwd=install_dir)
    _git("remote", "set-url", "origin", "https://example.invalid/fork", cwd=install_dir)
    found = _run_reading_git(sandbox, upstream=upstream, root_dir=sandbox["seed"], install_dir=install_dir)
    assert found["ORIGIN"] == "https://example.invalid/fork", "the raw value, not the expanded path"
    assert found["HEAD"] == newest


def test_the_header_fetch_of_step_1_keeps_a_fork_install_on_the_fork(sandbox: dict[str, Path]) -> None:
    """(g) versions_for_update, which fetches before step 3 does, after the origin rule ran."""
    upstream, _ = _repo(sandbox, "upstream")
    install_dir, newest = _install_one_behind(sandbox)
    fns = "".join(_block(f"{name}() {{", "}") for name in (
        "balance_version", "repo_web_url", "whats_new_lines", "whats_new", "update_would_fetch", "versions_for_update")) + _git_pieces()
    body = (
        _block("# The repository a run fetches from, and its credential", 'REPO_URL_PERSISTED="$(strip_url_credentials "$REPO_URL")"')
        + _keep_origin_piece()
        + release_pieces()
        + "FROM_VERSION='' TO_VERSION='' WHATS_LINK='' WHATS_MORE='' CHANGES_LINE=''\nWHATS_NEW=()\n"
        + fns
        + "versions_for_update >/dev/null 2>&1\n"
    )
    found = _run_reading_git(sandbox, upstream=upstream, root_dir=sandbox["tmp"] / "elsewhere", install_dir=install_dir, body=body)
    assert found["ORIGIN"] == str(sandbox["fork"])
    assert found["ORIGIN_MAIN"] == newest, "origin/main is the fork's main"


@pytest.mark.parametrize(
    ("origin", "env", "url", "persisted"),
    [
        # The public repository, with `.git` or a credential: the run is what it was; a token is the
        # credential helper's, never part of the address (test_install_token_never_in_argv.py).
        (UPSTREAM + ".git", {}, UPSTREAM, UPSTREAM),
        ("https://x@github.com/meetbalance-app/balance", {"GH_TOKEN": "ghp_t"}, UPSTREAM, UPSTREAM),
        (None, {}, UPSTREAM, UPSTREAM),
        # A fork: its own URL, never a token in it (the token is the helper's, below), its own
        # credential taken out for the helper.
        ("https://github.com/me/balance.git", {"GH_TOKEN": "ghp_t"}, "https://github.com/me/balance.git", "https://github.com/me/balance.git"),
        ("https://tok@git.example.org/me/balance", {}, "https://git.example.org/me/balance", "https://git.example.org/me/balance"),
        ("https://github.com/me/balance", {"BALANCE_REPO_URL": "https://git.example.org/mirror"}, "https://git.example.org/mirror", "https://git.example.org/mirror"),
    ],
)
def test_the_rule_for_the_repository_a_run_uses(tmp_path: Path, origin: str | None, env: dict[str, str], url: str, persisted: str) -> None:
    install_dir = tmp_path / "opt-balance"
    _git("init", "-q", str(install_dir), cwd=tmp_path)
    if origin is not None:
        _git("remote", "add", "origin", origin, cwd=install_dir)
    script = (
        f'set -euo pipefail\nSUDO=""\nREPO_URL_DEFAULT="{UPSTREAM}"\nINSTALL_DIR="{install_dir}"\n'
        + _block("# The repository a run fetches from, and its credential", 'REPO_URL_PERSISTED="$(strip_url_credentials "$REPO_URL")"')
        + _keep_origin_piece()
        + 'printf "%s\\n%s\\n" "$REPO_URL" "$REPO_URL_PERSISTED"\n'
    )
    base = {k: v for k, v in os.environ.items() if k != "BALANCE_REPO_URL"}
    out = subprocess.run(["bash", "-c", script], env={**base, "GIT_CONFIG_GLOBAL": "/dev/null", "GH_TOKEN": "", **env},
                         capture_output=True, text=True, check=True).stdout.splitlines()
    assert out == [url, persisted]


@pytest.mark.parametrize(
    ("origin", "env", "host", "used", "warning"),
    [
        # #2336: the token is the credential of an https github.com address that holds none of its own.
        (None, {"GH_TOKEN": "ghp_t"}, "github.com", True, None),
        ("https://github.com/me/balance.git", {"GH_TOKEN": "ghp_t"}, "github.com", True, None),
        # git asks for the host as the address writes it (#2382).
        (None, {"GH_TOKEN": "ghp_t", "BALANCE_REPO_URL": "HTTPS://GitHub.com/me/balance"}, "GitHub.com", True, None),
        # Otherwise it is not used, and a warning says why, without the token.
        ("https://tok@github.com/me/balance", {"GH_TOKEN": "ghp_t"}, "github.com", False, "a credential of its own"),
        (None, {"GH_TOKEN": "ghp_t", "BALANCE_REPO_URL": "https://u:p@github.com/me/balance"}, "github.com", False, "a credential of its own"),
        ("https://git.example.org/me/balance", {"GH_TOKEN": "ghp_t"}, "", False, "the repository is https://git.example.org/me/balance"),
        (None, {"GH_TOKEN": "ghp_t", "BALANCE_REPO_URL": "git@github.com:me/balance.git"}, "", False, "the repository is git@github.com:me/balance.git"),
        (None, {"GH_TOKEN": "ghp_t", "BALANCE_REPO_URL": "http://github.com/me/balance"}, "", False, "it is for https://github.com"),
        # The warning prints the address without its userinfo, whatever the scheme (#2382).
        (None, {"GH_TOKEN": "ghp_t", "BALANCE_REPO_URL": "ssh://u:pw@git.example.org/me/balance"}, "", False, "the repository is ssh://git.example.org/me/balance."),
        # Only an ASCII github.com: a UTF-8 locale lowercases a dotted capital I to a plain i (#2382).
        (None, {"GH_TOKEN": "ghp_t", "LC_ALL": "C.UTF-8", "BALANCE_REPO_URL": "https://g\u0130thub.com/me/balance"}, "", False,
         "the repository is https://g\u0130thub.com/me/balance"),
        # No token: nothing to use, nothing to say.
        ("https://git.example.org/me/balance", {}, "", False, None),
    ],
)
def test_the_token_is_used_for_github_over_https_or_a_warning_says_why_not(
    tmp_path: Path, origin: str | None, env: dict[str, str], host: str, used: bool, warning: str | None
) -> None:
    install_dir = tmp_path / "opt-balance"
    _git("init", "-q", str(install_dir), cwd=tmp_path)
    if origin is not None:
        _git("remote", "add", "origin", origin, cwd=install_dir)
    script = (
        f'set -euo pipefail\nSUDO=""\nREPO_URL_DEFAULT="{UPSTREAM}"\nINSTALL_DIR="{install_dir}"\n'
        + _block("# The repository a run fetches from, and its credential", 'REPO_URL_PERSISTED="$(strip_url_credentials "$REPO_URL")"')
        + _keep_origin_piece()
        + 'printf "%s\\n%s\\n" "$GIT_CRED_HOST" "$([[ -n "$GIT_CRED_PASS" && "$GIT_CRED_PASS" == "$GH_TOKEN" ]] && echo used || echo unused)"\n'
    )
    base = {k: v for k, v in os.environ.items() if k != "BALANCE_REPO_URL"}
    run = subprocess.run(["bash", "-c", script], env={**base, "GIT_CONFIG_GLOBAL": "/dev/null", "GH_TOKEN": "", **env},
                         capture_output=True, text=True, check=True)
    assert run.stdout.splitlines() == [host, "used" if used else "unused"]
    if warning is None:
        assert "WARNING" not in run.stderr
    else:
        assert run.stderr.count("WARNING: the token is not used") == 1, run.stderr
        assert warning in run.stderr
    assert "ghp_t" not in run.stdout + run.stderr
    assert ":pw@" not in run.stderr


def test_without_a_checkout_the_rule_makes_no_git_call(tmp_path: Path) -> None:
    """A new install, and the screen harness, which runs main without a .git: git is not called."""
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    calls = tmp_path / "git-calls"
    (stubs / "git").write_text(f'#!/bin/bash\necho "$*" >> "{calls}"\nexit 1\n')
    (stubs / "git").chmod(0o755)
    script = (
        f'set -euo pipefail\nSUDO=""\nREPO_URL_DEFAULT="{UPSTREAM}"\nINSTALL_DIR="{tmp_path / "opt-balance"}"\n'
        + _block("# The repository a run fetches from, and its credential", 'REPO_URL_PERSISTED="$(strip_url_credentials "$REPO_URL")"')
        + _keep_origin_piece()
        + 'printf "%s\\n" "$REPO_URL"\n'
    )
    out = subprocess.run(["bash", "-c", script], env={"PATH": f"{stubs}:/usr/bin:/bin", "GH_TOKEN": ""},
                         capture_output=True, text=True, check=True).stdout
    assert out.strip() == UPSTREAM
    assert not calls.exists()


# ── snapshot_db_before_reset: pruned, and recursive (#1109, #1113) ────────────────────────────


def _run_snapshot_function(tmp: Path, *, install_dir: Path, keep: int | None = None) -> str:
    """Run install.sh's real `snapshot_db_before_reset` — the function and the PRE_UPGRADE_KEEP line
    above it, and `app_database`, extracted by their own fences — against a sandbox install
    directory; returns stdout."""
    script = (
        "set -euo pipefail\n"
        'SUDO=""\n'
        + (f"PRE_UPGRADE_KEEP={keep}\n" if keep is not None else "")
        + (_block("env_value() {", "}") if "\nenv_value() {\n" in INSTALL_SH.read_text(encoding="utf-8") else "")
        + _block("app_database() {", "}")
        + _block('PRE_UPGRADE_KEEP="${PRE_UPGRADE_KEEP:-5}"', "}")
        + f'snapshot_db_before_reset "{install_dir}"\n'
    )
    proc = subprocess.run(["bash", "-c", script], cwd=tmp, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    return proc.stdout


def _sqlite_file(path: Path) -> None:
    import sqlite3

    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(path))
    con.execute("CREATE TABLE t (id INTEGER PRIMARY KEY)")
    con.commit()
    con.close()


def _plant_snapshots(dest: Path, name: str, days: list[int]) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    for day in days:
        (dest / f"{name}_202609{day:02d}T000000Z.db").write_bytes(b"old")


def test_the_newest_five_pre_upgrade_snapshots_survive_and_the_rest_are_named_as_pruned(tmp_path: Path) -> None:
    install_dir = tmp_path / "opt-balance"
    _sqlite_file(install_dir / "backend" / "data" / "balance.db")
    dest = install_dir / "backend" / "data" / "backups" / "pre-upgrade"
    _plant_snapshots(dest, "balance", [1, 2, 3, 4, 5])

    out = _run_snapshot_function(tmp_path, install_dir=install_dir)

    left = sorted(p.name for p in dest.glob("balance_*.db"))
    assert len(left) == 5, left
    assert "balance_20260901T000000Z.db" not in left, "the oldest planted snapshot is gone"
    assert left[-1] > "balance_20260905T000000Z.db", "the run's own snapshot is the newest"
    assert "pre-upgrade DB snapshot pruned" in out and "balance_20260901T000000Z.db" in out


def test_the_retention_is_per_database_and_reads_the_environment(tmp_path: Path) -> None:
    install_dir = tmp_path / "opt-balance"
    data = install_dir / "backend" / "data"
    _sqlite_file(data / "balance.db")
    _sqlite_file(data / "balance_demo.db")
    dest = data / "backups" / "pre-upgrade"
    _plant_snapshots(dest, "balance", [1, 2, 3, 4])
    _plant_snapshots(dest, "balance_demo", [1])

    _run_snapshot_function(tmp_path, install_dir=install_dir, keep=3)

    # `balance_[0-9]*` and not `balance_*`: the neighbour's snapshots are neither counted
    # towards balance's three nor pruned by it.
    assert len(list(dest.glob("balance_[0-9]*.db"))) == 3
    assert len(list(dest.glob("balance_demo_[0-9]*.db"))) == 2


def test_a_database_in_a_subdirectory_is_snapshotted_and_a_snapshot_is_not(tmp_path: Path) -> None:
    install_dir = tmp_path / "opt-balance"
    data = install_dir / "backend" / "data"
    _sqlite_file(data / "customer37" / "balance.db")
    (data / "backups" / "auto").mkdir(parents=True)
    (data / "backups" / "auto" / "balance_20260901.db").write_bytes(b"a daily snapshot, not a database")

    out = _run_snapshot_function(tmp_path, install_dir=install_dir)

    dest = data / "backups" / "pre-upgrade"
    # Named from its path under backend/data (#1930), so a balance.db in another folder has a name of its own.
    assert len(list(dest.glob("customer37_balance_*.db"))) == 1, "the subdirectory's database got its snapshot"
    assert "backups/auto" not in out, "a snapshot under backups/ is never snapshotted again"
    assert len(list(data.rglob("*.db"))) == 3, "the database, the daily snapshot and the new pre-upgrade copy"


def test_an_install_without_a_data_directory_snapshots_nothing_and_does_not_fail(tmp_path: Path) -> None:
    install_dir = tmp_path / "opt-balance"
    install_dir.mkdir()

    out = _run_snapshot_function(tmp_path, install_dir=install_dir)

    assert "pre-upgrade" not in out
    assert not (install_dir / "backend").exists()


# ── env_last: a line of backend/.env as the services read it (#1997) ─────────────────────────────
# `TLS_CERT_FILE=""` is empty to systemd's EnvironmentFile and to the backend, and `env_last` handed
# the installer the two quotes: an explicit "local TLS off" read as a certificate path. One pair of
# quotes around the value is not part of it.


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ('TLS_CERT_FILE=""', ""),
        ("TLS_CERT_FILE=''", ""),
        ("TLS_CERT_FILE=", ""),
        ('TLS_CERT_FILE="/etc/balance/tls/server.crt"', "/etc/balance/tls/server.crt"),
        ("TLS_CERT_FILE=  '/etc/ssl/own.crt'  ", "/etc/ssl/own.crt"),
        ("TLS_CERT_FILE=/etc/ssl/own.crt", "/etc/ssl/own.crt"),
    ],
)
def test_env_last_reads_the_value_without_its_quotes(tmp_path: Path, line: str, expected: str) -> None:
    backend = tmp_path / "backend"
    backend.mkdir()
    (backend / ".env").write_text(f"TLS_CERT_FILE=/an/earlier/line\n{line}\nOTHER=x\n", encoding="utf-8")
    reader = _block("env_value() {", "}") if "\nenv_value() {\n" in INSTALL_SH.read_text(encoding="utf-8") else ""
    script = (f'set -euo pipefail\nSUDO=""\nBACKEND_DIR="{backend}"\n' + reader + _block("env_last() {", "}")
              + 'printf "[%s]" "$(env_last TLS_CERT_FILE)"')
    out = subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=True)
    assert out.stdout == f"[{expected}]", line
