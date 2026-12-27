"""#2085 — an update goes to the newest release and deploys its bundles; the channel `main` follows main.

The owner's decision of 5 October 2026: installations follow the release tags, each with a bundle
the release made, so nothing is built on the box; DEV keeps following `main` and building.
apply_update.sh pulled origin/main on every run and built the dashboard and the landing there. It
now moves the local `main` to the newest `vX.Y.Z` tag origin/main holds (a `main` on the tag's
commit, so the backend's live-branch brake passes, #1362), deploys that release's dashboard for
this machine and its landing through install_prebuilt_bundle.sh --match-tree, and on a rollback
puts back the bundles that served before. BALANCE_UPDATE_CHANNEL=main, in backend/.env or in the
environment of one run, follows origin/main and builds, as before.

These run the REAL blocks of apply_update.sh (the route and channel readings, the release helpers,
the pull step, the frontend and landing steps, on_error and recover_to_previous, cut out by their
own lines, under the script's own ERR trap) and the REAL bundle helper, against a sandbox upstream
with release tags and releases served from a directory (BALANCE_RELEASE_DOWNLOADS, a file:// base).
`npm` and `uv` only write down how they were called.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tarfile
from pathlib import Path

import pytest

from tests.test_update_stops_on_a_branch import APPLY_UPDATE

REPO_ROOT = Path(__file__).resolve().parents[2]
HELPER = REPO_ROOT / "scripts" / "install_prebuilt_bundle.sh"
SMOKE_FAILS = 'trap - ERR\nrecover_to_previous "smoke check failed"\n'
ARCH = {"x86_64": "linux-x64", "aarch64": "linux-arm64"}.get(os.uname().machine)
# What the environment of a run may carry that would change its route; each test sets its own.
CLEARED = ("BALANCE_PREBUILT_FRONTEND", "BALANCE_UPDATE_CHANNEL", "BALANCE_RELEASE_DOWNLOADS", "BALANCE_REPO_SLUG")

pytestmark = pytest.mark.skipif(
    any(shutil.which(tool) is None for tool in ("git", "tar", "sha256sum", "curl")) or ARCH is None,
    reason="needs git, tar, sha256sum and curl on x86_64 or aarch64",
)


def _git(*args: str, cwd: Path) -> str:
    env = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_TERMINAL_PROMPT": "0"}
    return subprocess.run(["git", *args], cwd=cwd, env=env, check=True, capture_output=True, text=True).stdout.strip()


def _commit(tree: Path, message: str, files: dict[str, str]) -> str:
    for name, body in files.items():
        (tree / name).parent.mkdir(parents=True, exist_ok=True)
        (tree / name).write_text(body, encoding="utf-8")
    _git("add", "-A", cwd=tree)
    _git("-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", "commit", "-q", "--allow-empty",
         "-m", message, cwd=tree)
    return _git("rev-parse", "HEAD", cwd=tree)


def _tag(tree: Path, name: str) -> None:
    _git("-c", "user.name=t", "-c", "user.email=t@t", "tag", "-a", name, "-m", name, cwd=tree)


# ── apply_update.sh, cut by its own lines ──────────────────────────────────────────────────────


def _lines() -> list[str]:
    return APPLY_UPDATE.read_text(encoding="utf-8").splitlines()


def _fn(name: str) -> str:
    """The function `name`, to its closing brace; nothing where the updater under test has none."""
    lines = _lines()
    starts = [i for i, line in enumerate(lines) if line.startswith(f"{name}() {{")]
    if not starts:
        return ""
    return "\n".join(lines[starts[0] : lines.index("}", starts[0] + 1) + 1]) + "\n"


def _fenced(marker: str, end: str) -> str:
    """From the line holding `marker` to the next line equal to `end`; nothing where it is absent."""
    lines = _lines()
    starts = [i for i, line in enumerate(lines) if marker in line]
    if not starts:
        return ""
    return "\n".join(lines[starts[0] : lines.index(end, starts[0] + 1) + 1]) + "\n"


def _cut(start: str, stop: str) -> str:
    """From the first line starting with `start` up to, not including, the next one holding `stop`."""
    lines = _lines()
    first = next(i for i, line in enumerate(lines) if line.startswith(start))
    last = next(i for i in range(first + 1, len(lines)) if stop in lines[i])
    return "\n".join(lines[first:last]) + "\n"


def _frontend_and_landing_steps() -> str:
    lines = _lines()
    first = next(i for i, line in enumerate(lines) if line.startswith("update_step ") and line.endswith(" frontend_build"))
    last = next(i for i in range(first + 1, len(lines)) if 'update_step "Applying hardened service setup' in lines[i])
    return "\n".join(lines[first:last]) + "\n"


def _script(tree: Path, then: str) -> str:
    return (
        "set -Eeuo pipefail\n"
        + f'REPO_ROOT="{tree}"\ncd "{tree}"\n'
        + 'PREV_COMMIT="$(git rev-parse HEAD)"\nSTAMP="20261006T000000Z"\n'
        + 'UPDATE_STATUS_FILE="$REPO_ROOT/backend/data/update_status.json"\nCURRENT_STAGE="starting"\n'
        + 'READ_ACCESS="the deploy-key section"\nFRONTEND_BUILT_FORWARD=0\n'
        + 'restart_services() { echo "RESTARTED"; }\nrestore_units() { :; }\n'
        + 'ensure_playwright_browser() { echo "playwright" >> "$CALLS_LOG"; }\n'
        + "".join(_fn(name) for name in ("json_escape", "write_status", "step_done", "update_step",
                                         "recover_to_previous", "on_error"))
        + _fn("env_value")
        + _fenced("# THE ROUTE THE INSTALL TOOK (#1523).", "fi")
        + _fenced("# THE LANDING ONLY WHERE IT IS SERVED (#2085).", "esac")
        + _fenced("# THE UPDATE CHANNEL (#2085", "fi")
        + "".join(_fn(name) for name in ("newest_release_tag", "release_slug", "landing_build_values",
                                         "release_attaches", "choose_routes"))
        + "trap 'on_error $LINENO $?' ERR\n"
        + _cut('update_step "Pulling latest code" pull', 'update_step "Checking uv against')
        + _frontend_and_landing_steps()
        + 'echo "SERVING: $(cat frontend/.next/standalone/marker.txt 2>/dev/null || echo none)"\n'
        + 'echo "LANDING: $(cat landing/dist/index.html 2>/dev/null || echo none)"\n'
        + then
    )


# ── A repository with releases, an installation, and the releases' bundles ────────────────────


def _upstream(tmp: Path, *, tags: bool = True) -> tuple[Path, dict[str, str]]:
    """main runs v0.1.0, v0.2.0, a pre-release past it and one commit more, with a v0.9.0 on a side
    branch main never merged; every commit carries the real bundle helper. Returns (bare, commits)."""
    seed = tmp / "seed"
    seed.mkdir()
    _git("init", "-q", cwd=seed)
    (seed / "scripts").mkdir()
    shutil.copy(HELPER, seed / "scripts" / HELPER.name)
    commits = {"v0.1.0": _commit(seed, "first release", {
        ".gitignore": "frontend/.next/\nbackend/.env\nbackend/data/\nlanding/dist/\nlanding/dist.before-update/\n",
        "install.sh": "# the installer\n",
        "frontend/page.tsx": "dashboard 0.1.0\n",
        "landing/index.tsx": "landing 0.1.0\n",
    })}
    _git("branch", "-M", "main", cwd=seed)
    commits["v0.2.0"] = _commit(seed, "second release", {"frontend/page.tsx": "dashboard 0.2.0\n",
                                                         "landing/index.tsx": "landing 0.2.0\n"})
    commits["rc"] = _commit(seed, "a candidate", {"backend/next.py": "# a candidate\n"})
    commits["main"] = _commit(seed, "main, past the release", {"frontend/page.tsx": "dashboard on main\n"})
    _git("switch", "-q", "-c", "side", commits["v0.2.0"], cwd=seed)
    commits["side"] = _commit(seed, "never merged", {"frontend/page.tsx": "dashboard 0.9.0\n"})
    _git("switch", "-q", "main", cwd=seed)
    if tags:
        for name, at in (("v0.1.0", "v0.1.0"), ("v0.2.0", "v0.2.0"), ("v0.3.0-rc.1", "rc"), ("v0.9.0", "side")):
            _git("-c", "user.name=t", "-c", "user.email=t@t", "tag", "-a", name, commits[at], "-m", name, cwd=seed)
    bare = tmp / "upstream.git"
    _git("init", "-q", "--bare", "-b", "main", str(bare), cwd=tmp)
    _git("push", "-q", str(bare), "main", "side", "--tags", cwd=seed)
    return bare, commits


def _install(tmp: Path, bare: Path, at: str, env_lines: str = "") -> Path:
    """An installation from `bare` whose main stands on `at`, serving a dashboard and a landing."""
    tree = tmp / "install"
    _git("clone", "-q", str(bare), str(tree), cwd=tmp)
    _git("checkout", "-q", "-B", "main", at, cwd=tree)
    (tree / "backend" / "data").mkdir(parents=True)
    (tree / "backend" / ".env").write_text("SECRET_KEY=kept\n" + env_lines, encoding="utf-8")
    standalone = tree / "frontend" / ".next" / "standalone"
    standalone.mkdir(parents=True)
    (standalone / "server.mjs").write_text("// server\n", encoding="utf-8")
    (standalone / "marker.txt").write_text("serving-before", encoding="utf-8")
    (tree / "landing" / "dist").mkdir(parents=True)
    (tree / "landing" / "dist" / "index.html").write_text("landing-before", encoding="utf-8")
    return tree


def _checksum(bundle: Path, *, corrupt: bool = False) -> None:
    digest = "0" * 64 if corrupt else hashlib.sha256(bundle.read_bytes()).hexdigest()
    (bundle.parent / f"{bundle.name}.sha256").write_text(f"{digest}  {bundle.name}\n", encoding="utf-8")


def _publish(tmp: Path, version: str, commit: str, *, marker: str | None = None, corrupt: bool = False,
             landing: bool = True) -> Path:
    """What release.yml attaches to `v<version>`: this machine's dashboard and the landing, each with
    its checksum, built from `commit` (their manifests name it, as pack_release_artefact.sh writes)."""
    out = tmp / "releases" / f"v{version}"
    out.mkdir(parents=True, exist_ok=True)
    stage = tmp / f"stage-{version}-{marker or 'release'}"
    standalone = stage / "standalone"
    standalone.mkdir(parents=True)
    (standalone / "server.mjs").write_text("// server\n", encoding="utf-8")
    (standalone / "balance-bundle.json").write_text("{}\n", encoding="utf-8")
    (standalone / "marker.txt").write_text(marker or f"release {version}", encoding="utf-8")
    manifest = {"component": "frontend", "version": version, "commit": commit}
    (standalone / "balance-artefact.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    bundle = out / f"balance-frontend-{version}-{ARCH}.tar.gz"
    with tarfile.open(bundle, "w:gz") as tar:
        tar.add(standalone, arcname="standalone")
    _checksum(bundle, corrupt=corrupt)
    if landing:
        (stage / "dist").mkdir()
        (stage / "dist" / "index.html").write_text(f"release landing {version}", encoding="utf-8")
        landing_manifest = {"component": "landing", "version": version, "commit": commit}
        (stage / "balance-artefact.json").write_text(json.dumps(landing_manifest, indent=2) + "\n", encoding="utf-8")
        landing_bundle = out / f"balance-landing-{version}.tar.gz"
        with tarfile.open(landing_bundle, "w:gz") as tar:
            tar.add(stage / "dist", arcname="dist")
            tar.add(stage / "balance-artefact.json", arcname="balance-artefact.json")
        _checksum(landing_bundle)
    return bundle


def _update(tmp: Path, tree: Path, then: str = "", **env: str) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    """The update's blocks on `tree`; returns the run and every npm and uv call, as
    `<tool> <directory> <arguments>`."""
    stubs = tmp / "stubs"
    stubs.mkdir(exist_ok=True)
    for tool in ("npm", "npx", "uv"):
        stub = stubs / tool
        stub.write_text(f'#!/bin/sh\necho "{tool} $(basename "$PWD") $*" >> "$CALLS_LOG"\n', encoding="utf-8")
        stub.chmod(0o755)
    log = tmp / "calls.log"
    log.write_text("", encoding="utf-8")
    base = {k: v for k, v in os.environ.items() if k not in CLEARED and not k.startswith("VITE_")}
    base.update({
        "PATH": f"{stubs}:{os.environ['PATH']}",
        "CALLS_LOG": str(log),
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_TERMINAL_PROMPT": "0",
        "BALANCE_SERVICE_USER": "no-such-user-2085",
        "BALANCE_RELEASE_DOWNLOADS": f"file://{tmp / 'releases'}",
    })
    base.update(env)
    proc = subprocess.run(["bash", "-c", _script(tree, then)], cwd=tree, env=base, capture_output=True, text=True)
    return proc, log.read_text(encoding="utf-8").splitlines()


def _head(tree: Path) -> str:
    return _git("rev-parse", "HEAD", cwd=tree)


def _branch(tree: Path) -> str:
    return _git("rev-parse", "--abbrev-ref", "HEAD", cwd=tree)


def _status(tree: Path) -> dict[str, str]:
    return json.loads((tree / "backend" / "data" / "update_status.json").read_text(encoding="utf-8"))


def _npm(calls: list[str]) -> list[str]:
    return [call for call in calls if call.startswith(("npm ", "npx "))]


def _served(tree: Path) -> str:
    return (tree / "frontend" / ".next" / "standalone" / "marker.txt").read_text(encoding="utf-8")


def _landing(tree: Path) -> str:
    return (tree / "landing" / "dist" / "index.html").read_text(encoding="utf-8")


# ── The release channel, the default ───────────────────────────────────────────────────────────


def test_an_update_moves_to_the_newest_release_and_deploys_its_bundles_without_npm(tmp_path: Path) -> None:
    bare, commits = _upstream(tmp_path)
    tree = _install(tmp_path, bare, commits["v0.1.0"], "LANDING_PAGE=true\n")
    _publish(tmp_path, "0.2.0", commits["v0.2.0"])

    proc, calls = _update(tmp_path, tree)

    assert proc.returncode == 0, proc.stderr
    assert _head(tree) == commits["v0.2.0"], "neither main, the candidate past it, nor the tag main never merged"
    assert _branch(tree) == "main", "a main on the release's commit, where the backend unit starts (#1362)"
    assert "SERVING: release 0.2.0" in proc.stdout
    assert "LANDING: release landing 0.2.0" in proc.stdout
    assert proc.stdout.count("[prebuilt] checksum verified") == 2, "the dashboard's and the landing's checksums"
    assert "the frontend this tree holds" in proc.stdout and "the landing this tree holds" in proc.stdout, \
        "both went in with --match-tree"
    assert not _npm(calls), calls


def test_the_packages_an_earlier_build_left_go_so_the_browser_is_the_bundles(tmp_path: Path) -> None:
    """The PDF renderer's browser helper, and the landing prerender, take Playwright from
    frontend/node_modules before the bundle's: left from a build of an older release, they would
    install that release's browser, and the deployed dashboard would look for another."""
    bare, commits = _upstream(tmp_path)
    tree = _install(tmp_path, bare, commits["v0.1.0"])
    (tree / "frontend" / "node_modules" / "playwright").mkdir(parents=True)
    _publish(tmp_path, "0.2.0", commits["v0.2.0"])

    proc, calls = _update(tmp_path, tree)

    assert proc.returncode == 0, proc.stderr
    assert "SERVING: release 0.2.0" in proc.stdout
    assert not (tree / "frontend" / "node_modules").exists()
    assert calls == ["playwright"], "the browser is reconciled after the packages went"


def test_a_failed_update_goes_back_to_the_previous_release_with_its_bundles(tmp_path: Path) -> None:
    bare, commits = _upstream(tmp_path)
    tree = _install(tmp_path, bare, commits["v0.1.0"], "LANDING_PAGE=true\n")
    _publish(tmp_path, "0.2.0", commits["v0.2.0"])

    proc, calls = _update(tmp_path, tree, SMOKE_FAILS)

    assert proc.returncode == 0, proc.stderr
    assert "SERVING: release 0.2.0" in proc.stdout, "the forward run deployed the release's"
    assert _head(tree) == commits["v0.1.0"] and _branch(tree) == "main"
    assert _served(tree) == "serving-before", "the dashboard that served the previous release is back"
    assert _landing(tree) == "landing-before", "and its landing"
    assert not (tree / "frontend" / ".next" / "standalone.before-update").exists()
    assert not (tree / "landing" / "dist.before-update").exists()
    assert not _npm(calls), calls
    status = _status(tree)
    assert (status["stage"], status["status"], status["detail"]) == ("rolled-back", "failed", "smoke check failed")


def test_a_release_bundle_not_built_from_the_release_is_refused_and_the_update_rolls_back(tmp_path: Path) -> None:
    bare, commits = _upstream(tmp_path)
    tree = _install(tmp_path, bare, commits["v0.1.0"])
    _publish(tmp_path, "0.2.0", commits["v0.1.0"])  # its manifest names a commit with another dashboard

    proc, calls = _update(tmp_path, tree)

    assert proc.returncode == 1, proc.stderr
    assert "refusing: this tree's frontend is not the one this bundle was built from" in proc.stderr
    assert _served(tree) == "serving-before"
    assert _head(tree) == commits["v0.1.0"]
    assert _status(tree)["detail"].startswith("failed during frontend_build"), _status(tree)
    assert not _npm(calls), calls


def test_a_release_bundle_whose_checksum_does_not_match_is_refused(tmp_path: Path) -> None:
    bare, commits = _upstream(tmp_path)
    tree = _install(tmp_path, bare, commits["v0.1.0"])
    _publish(tmp_path, "0.2.0", commits["v0.2.0"], corrupt=True)

    proc, calls = _update(tmp_path, tree)

    assert proc.returncode == 1, proc.stderr
    assert "checksum mismatch" in proc.stderr
    assert _served(tree) == "serving-before"
    assert _head(tree) == commits["v0.1.0"]
    assert not _npm(calls), calls


def test_an_update_interrupted_after_its_move_finishes_when_it_runs_again(tmp_path: Path) -> None:
    """A run killed after it moved main to the release (#1569) left the release's code over the
    previous release's dashboard and landing; the next run deploys the release's own, as the no-op
    pull before #2085 let every later step run again."""
    bare, commits = _upstream(tmp_path)
    tree = _install(tmp_path, bare, commits["v0.2.0"], "LANDING_PAGE=true\n")
    _publish(tmp_path, "0.2.0", commits["v0.2.0"])

    proc, calls = _update(tmp_path, tree)

    assert proc.returncode == 0, proc.stderr
    assert _head(tree) == commits["v0.2.0"] and _branch(tree) == "main"
    assert "Already on v0.2.0, the newest release" in proc.stdout
    assert "SERVING: release 0.2.0" in proc.stdout
    assert "LANDING: release landing 0.2.0" in proc.stdout
    assert not _npm(calls), calls


def test_a_newer_tag_whose_release_attaches_no_bundle_yet_is_not_taken(tmp_path: Path) -> None:
    """release.yml is still publishing it, or failed to: the update check does not offer it yet, and
    the update takes the newest release that attaches this machine's dashboard instead of building."""
    bare, commits = _upstream(tmp_path)
    _git("-c", "user.name=t", "-c", "user.email=t@t", "tag", "-a", "v0.2.1", commits["main"], "-m", "v0.2.1",
         cwd=bare)
    _publish(tmp_path, "0.2.0", commits["v0.2.0"])

    tree = _install(tmp_path, bare, commits["v0.1.0"])
    proc, calls = _update(tmp_path, tree)
    assert proc.returncode == 0, proc.stderr
    assert _head(tree) == commits["v0.2.0"], "not the unpublished v0.2.1"
    assert "SERVING: release 0.2.0" in proc.stdout
    assert not _npm(calls), calls

    (tmp_path / "on").mkdir()
    on_release = _install(tmp_path / "on", bare, commits["v0.2.0"])
    proc2, calls2 = _update(tmp_path, on_release)
    assert proc2.returncode == 0, proc2.stderr
    assert _head(on_release) == commits["v0.2.0"], "an install on the published release stays on it"
    assert "SERVING: release 0.2.0" in proc2.stdout
    assert not _npm(calls2), calls2


def test_an_installation_past_the_newest_release_is_never_moved_back_nor_on_to_main(tmp_path: Path) -> None:
    """It followed main before #2085: its database may carry a migration the release's code cannot
    start on. It stays until a newer release."""
    bare, commits = _upstream(tmp_path)
    tree = _install(tmp_path, bare, commits["rc"])

    proc, calls = _update(tmp_path, tree)

    assert proc.returncode == 0, proc.stderr
    assert _head(tree) == commits["rc"]
    assert "SERVING:" not in proc.stdout
    assert "past v0.2.0, the newest release" in proc.stdout
    assert (_status(tree)["stage"], _status(tree)["status"]) == ("done", "ok")
    assert not calls


def test_a_release_that_attaches_no_bundle_for_this_machine_is_built_as_before(tmp_path: Path) -> None:
    """v0.4.0 and the releases before it attach none; a private repository serves none without a token."""
    bare, commits = _upstream(tmp_path)
    tree = _install(tmp_path, bare, commits["v0.1.0"], "LANDING_PAGE=true\n")

    proc, calls = _update(tmp_path, tree)

    assert proc.returncode == 0, proc.stderr
    assert _head(tree) == commits["v0.2.0"]
    assert "npm frontend run build" in calls and "npm landing run build" in calls, calls


def test_a_recorded_artefact_yields_to_the_releases_own_bundle_and_one_in_the_environment_wins(tmp_path: Path) -> None:
    """The record pins one artefact (#1523): after the move it is another release's, and
    --match-tree would refuse it on every update. A value given to this run is the operator's choice."""
    bare, commits = _upstream(tmp_path)
    stale = _publish(tmp_path / "elsewhere", "0.1.0", commits["v0.1.0"], marker="recorded")
    tree = _install(tmp_path, bare, commits["v0.1.0"], f"BALANCE_PREBUILT_FRONTEND={stale}\n")
    _publish(tmp_path, "0.2.0", commits["v0.2.0"])

    proc, _ = _update(tmp_path, tree)
    assert proc.returncode == 0, proc.stderr
    assert "SERVING: release 0.2.0" in proc.stdout

    (tmp_path / "again").mkdir()
    bare2, commits2 = _upstream(tmp_path / "again")
    tree2 = _install(tmp_path / "again", bare2, commits2["v0.1.0"])
    _publish(tmp_path / "again", "0.2.0", commits2["v0.2.0"])
    named = _publish(tmp_path / "named", "0.2.0", commits2["v0.2.0"], marker="named for this run")
    proc2, calls2 = _update(tmp_path / "again", tree2, BALANCE_PREBUILT_FRONTEND=str(named))
    assert proc2.returncode == 0, proc2.stderr
    assert "SERVING: named for this run" in proc2.stdout
    assert not _npm(calls2), calls2


def test_a_landing_built_with_values_of_its_own_is_built_on_the_box_and_the_dashboard_still_comes_ready_made(
    tmp_path: Path,
) -> None:
    bare, commits = _upstream(tmp_path)
    tree = _install(tmp_path, bare, commits["v0.1.0"], "LANDING_PAGE=true\n")
    (tree / "landing" / ".env.local").write_text("VITE_UMAMI_ID=site\n", encoding="utf-8")
    _publish(tmp_path, "0.2.0", commits["v0.2.0"])

    proc, calls = _update(tmp_path, tree)

    assert proc.returncode == 0, proc.stderr
    assert "SERVING: release 0.2.0" in proc.stdout
    assert _npm(calls) == ["npm landing ci --prefer-offline", "npm landing run build"], calls


def test_without_any_release_an_update_follows_origin_main_and_builds_as_before(tmp_path: Path) -> None:
    bare, commits = _upstream(tmp_path, tags=False)
    tree = _install(tmp_path, bare, commits["v0.1.0"])

    proc, calls = _update(tmp_path, tree)

    assert proc.returncode == 0, proc.stderr
    assert _head(tree) == commits["main"]
    assert "npm frontend run build" in calls, calls


# ── Who built the release's bundle, and which tags are releases (#2221) ───────────────────────

GITHUB_RELEASES = "https://github.com/meetbalance-app/balance/releases/download"
# Serves `<GITHUB_RELEASES>/<tag>/<name>` from the test's release directory, as GitHub serves a
# release's files; a name that is not there is curl's -f failure (22). `-o /dev/null` is a probe.
GITHUB_CURL = """#!/usr/bin/env bash
out=""; url=""
while [ $# -gt 0 ]; do
  case "$1" in
    -o) out="$2"; shift 2 ;;
    --retry) shift 2 ;;
    -*) shift ;;
    *) url="$1"; shift ;;
  esac
done
echo "curl $url" >> "$CALLS_LOG"
file="$RELEASES/${url#https://github.com/meetbalance-app/balance/releases/download/}"
[ -f "$file" ] || exit 22
[ "$out" = /dev/null ] || cp "$file" "$out"
"""
GH_LOGGED_OUT = '#!/bin/sh\n[ "$1 ${2:-}" = "attestation --help" ] && exit 0\nexit 1\n'
GH_VERIFIES = '#!/bin/sh\ncase "$1 ${2:-}" in\n  "attestation --help" | "auth status") exit 0 ;;\n  "attestation verify") echo "gh $*" >> "$CALLS_LOG"; exit 0 ;;\nesac\nexit 1\n'


def _from_github(tmp: Path, gh: str) -> dict[str, str]:
    """The releases come from GitHub's address, where a bundle carries an attestation, through a
    `curl` that serves the test's release directory and a `gh` whose login the test chooses."""
    stubs = tmp / "stubs"
    stubs.mkdir(exist_ok=True)
    for name, body in (("curl", GITHUB_CURL), ("gh", gh)):
        (stubs / name).write_text(body, encoding="utf-8")
        (stubs / name).chmod(0o755)
    return {"BALANCE_RELEASE_DOWNLOADS": GITHUB_RELEASES, "RELEASES": str(tmp / "releases")}


def test_without_a_logged_in_gh_the_release_is_built_from_source_and_the_update_says_why(tmp_path: Path) -> None:
    """The checksum beside the bundle proves only that the download is whole; a box seldom has a
    logged-in gh, and installed every release bundle on its checksum and a warning."""
    bare, commits = _upstream(tmp_path)
    tree = _install(tmp_path, bare, commits["v0.1.0"], "LANDING_PAGE=true\n")
    _publish(tmp_path, "0.2.0", commits["v0.2.0"])

    proc, calls = _update(tmp_path, tree, **_from_github(tmp_path, GH_LOGGED_OUT))

    assert proc.returncode == 0, proc.stderr
    assert _head(tree) == commits["v0.2.0"], "the release is still the one the update goes to"
    assert "npm frontend run build" in calls and "npm landing run build" in calls, calls
    assert "SERVING: serving-before" in proc.stdout, "no bundle went in"
    assert "[prebuilt] checksum verified" not in proc.stdout
    assert "built from source" in proc.stdout and "gh auth login" in proc.stdout, proc.stdout
    assert not any(call.endswith(".tar.gz") for call in calls), "nothing but the checksums was fetched"


def test_with_a_logged_in_gh_the_release_bundle_is_verified_and_deployed(tmp_path: Path) -> None:
    bare, commits = _upstream(tmp_path)
    tree = _install(tmp_path, bare, commits["v0.1.0"])
    _publish(tmp_path, "0.2.0", commits["v0.2.0"])

    proc, calls = _update(tmp_path, tree, **_from_github(tmp_path, GH_VERIFIES))

    assert proc.returncode == 0, proc.stderr
    assert "SERVING: release 0.2.0" in proc.stdout
    assert "attestation verified" in proc.stdout
    assert any(call.startswith("gh attestation verify ") for call in calls), calls
    assert not _npm(calls), calls


def test_without_a_logged_in_gh_a_newer_tag_whose_release_attaches_no_bundle_yet_is_still_not_taken(
    tmp_path: Path,
) -> None:
    """Without a logged-in gh every published release answers 3, not 0: the update took that for
    "attaches none" and moved every such box onto a tag still being published, or failed to publish."""
    bare, commits = _upstream(tmp_path)
    _git("-c", "user.name=t", "-c", "user.email=t@t", "tag", "-a", "v0.2.1", commits["main"], "-m", "v0.2.1",
         cwd=bare)
    _publish(tmp_path, "0.2.0", commits["v0.2.0"])

    tree = _install(tmp_path, bare, commits["v0.1.0"])
    proc, calls = _update(tmp_path, tree, **_from_github(tmp_path, GH_LOGGED_OUT))
    assert proc.returncode == 0, proc.stderr
    assert _head(tree) == commits["v0.2.0"], "not the unpublished v0.2.1"
    assert "npm frontend run build" in calls, calls

    (tmp_path / "on").mkdir()
    on_release = _install(tmp_path / "on", bare, commits["v0.2.0"])
    proc2, calls2 = _update(tmp_path, on_release, **_from_github(tmp_path, GH_LOGGED_OUT))
    assert proc2.returncode == 0, proc2.stderr
    assert _head(on_release) == commits["v0.2.0"], "an install on the published release stays on it"
    assert "npm frontend run build" in calls2, calls2


def test_without_a_logged_in_gh_a_recorded_release_version_yields_to_a_build_of_the_release(tmp_path: Path) -> None:
    """A version recorded as BALANCE_PREBUILT_FRONTEND (the small-box route) is a release's bundle,
    which the helper refuses without a logged-in gh: taking it failed and rolled back every update."""
    bare, commits = _upstream(tmp_path)
    _publish(tmp_path, "0.1.0", commits["v0.1.0"])
    _publish(tmp_path, "0.2.0", commits["v0.2.0"])
    tree = _install(tmp_path, bare, commits["v0.1.0"], "BALANCE_PREBUILT_FRONTEND=0.1.0\n")

    proc, calls = _update(tmp_path, tree, **_from_github(tmp_path, GH_LOGGED_OUT))

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert _head(tree) == commits["v0.2.0"]
    assert "npm frontend run build" in calls, calls
    assert "Deploying the ready-made frontend bundle" not in proc.stdout, proc.stdout
    assert "built from source" in proc.stdout and "gh auth login" in proc.stdout, proc.stdout
    assert not any(call.endswith(".tar.gz") for call in calls), "nothing but the checksums was fetched"


def _notes_on_main(tmp: Path, bare: Path, *versions: str) -> None:
    """main carries the hand-written notes release.yml requires before it publishes a tag (#2161)."""
    seed = tmp / "seed"
    _commit(seed, "the release notes", {f"docs/releases/v{v}.md": f"v{v}\n" for v in versions})
    _git("push", "-q", str(bare), "main", cwd=seed)


def test_a_stray_tag_without_its_notes_on_main_does_not_stop_the_update(tmp_path: Path) -> None:
    """A `v9.9.9` pushed by hand on an old commit of main was the newest release: every box past
    that commit said it was past v9.9.9, and never updated again."""
    bare, commits = _upstream(tmp_path)
    _notes_on_main(tmp_path, bare, "0.1.0", "0.2.0")
    _git("-c", "user.name=t", "-c", "user.email=t@t", "tag", "-a", "v9.9.9", commits["v0.1.0"], "-m", "stray", cwd=bare)
    _publish(tmp_path, "0.2.0", commits["v0.2.0"])

    tree = _install(tmp_path, bare, commits["v0.1.0"])
    proc, calls = _update(tmp_path, tree)
    assert proc.returncode == 0, proc.stderr
    assert "v9.9.9" not in proc.stdout, proc.stdout
    assert _head(tree) == commits["v0.2.0"]
    assert "SERVING: release 0.2.0" in proc.stdout

    (tmp_path / "unpublished").mkdir()
    bare2, commits2 = _upstream(tmp_path / "unpublished")
    _notes_on_main(tmp_path / "unpublished", bare2, "0.1.0", "0.2.0")
    _git("-c", "user.name=t", "-c", "user.email=t@t", "tag", "-a", "v9.9.9", commits2["v0.1.0"], "-m", "stray",
         cwd=bare2)
    tree2 = _install(tmp_path / "unpublished", bare2, commits2["v0.1.0"])
    proc2, calls2 = _update(tmp_path / "unpublished", tree2)
    assert proc2.returncode == 0, proc2.stderr
    assert _head(tree2) == commits2["v0.2.0"], "a release that attaches no bundle is still the release, built"
    assert "npm frontend run build" in calls2, calls2


# ── The channel `main` (DEV) ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("value", ["main", '"main"', "Main"])
def test_on_the_channel_main_an_update_follows_origin_main_and_builds(tmp_path: Path, value: str) -> None:
    bare, commits = _upstream(tmp_path)
    tree = _install(tmp_path, bare, commits["v0.1.0"], f"LANDING_PAGE=true\nBALANCE_UPDATE_CHANNEL={value}\n")
    _publish(tmp_path, "0.2.0", commits["v0.2.0"])

    proc, calls = _update(tmp_path, tree)

    assert proc.returncode == 0, proc.stderr
    assert _head(tree) == commits["main"], "origin/main, past every release"
    assert "npm frontend run build" in calls and "npm landing run build" in calls, calls
    assert "[prebuilt]" not in proc.stdout


def test_the_channel_in_the_environment_wins_for_one_run(tmp_path: Path) -> None:
    bare, commits = _upstream(tmp_path)
    tree = _install(tmp_path, bare, commits["v0.1.0"])

    proc, calls = _update(tmp_path, tree, BALANCE_UPDATE_CHANNEL="main")

    assert proc.returncode == 0, proc.stderr
    assert _head(tree) == commits["main"]
    assert "npm frontend run build" in calls, calls


# ── Where the bundles come from ────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(("origin", "slug"), [
    ("https://github.com/meetbalance-app/balance.git", "meetbalance-app/balance"),
    ("https://github.com/a-fork/balance", "a-fork/balance"),
    ("git@github.com:meetbalance-app/balance.git", "meetbalance-app/balance"),
    ("ssh://git@github.com/meetbalance-app/balance.git", "meetbalance-app/balance"),
    ("https://git.example.org/mirror/balance.git", ""),
    ("/srv/upstream.git", ""),
])
def test_the_releases_are_those_of_the_github_repository_origin_names(tmp_path: Path, origin: str, slug: str) -> None:
    tree = tmp_path / "tree"
    tree.mkdir()
    _git("init", "-q", cwd=tree)
    _git("remote", "add", "origin", origin, cwd=tree)
    script = "set -Eeuo pipefail\n" + _fn("release_slug") + "release_slug\n"
    proc = subprocess.run(["bash", "-c", script], cwd=tree, env={**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null"},
                          capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == slug
