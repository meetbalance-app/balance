"""A new installation refuses a frontend bundle that was not built from the tree it installs (#2085).

install.sh called install_prebuilt_bundle.sh without `--match-tree`, so a new installation with
BALANCE_PREBUILT_FRONTEND naming another version served that version's dashboard over this tree's
backend, and nothing said so. It now passes `--match-tree` on both routes that deploy a bundle: the
artefact the operator names, and the bundle of the release the tree stands on, which a new
installation takes by itself since it installs the newest release tag. A release without a bundle
for this machine, or a tree whose helper cannot say (every release before #2085), is built from
source as before.

These tests run install.sh's REAL step 5, cut from `step_build() {` to its closing brace with the
helpers above the steps, and the REAL bundle helper, in a sandbox git tree whose frontend moved
after the commit a stale bundle names. `npm`, `curl` (it serves the files of a directory by name),
`uname` and `gh` (logged in, its attestation verifying, unless a test logs it out) are stubs that
write down how they were called.
`INSTALL_SH_UNDER_TEST` points them at another copy of the installer (main's, to show them red).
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

from tests.test_install_proxy_and_passkeys import _functions

REPO_ROOT = Path(__file__).resolve().parents[2]
INSTALL_SH = Path(os.environ.get("INSTALL_SH_UNDER_TEST") or REPO_ROOT / "install.sh")
HELPER = REPO_ROOT / "scripts" / "install_prebuilt_bundle.sh"
SLUG = "example-owner/balance"
RELEASES = f"https://github.com/{SLUG}/releases/download"
REFUSED = "refusing: this tree's frontend is not the one this bundle was built from"

pytestmark = pytest.mark.skipif(
    any(shutil.which(tool) is None for tool in ("git", "tar", "sha256sum")),
    reason="needs git, tar and sha256sum",
)

# Serves the file of $SERVE named like the URL's last part, as GitHub serves a release's files; a
# name that is not there is curl's -f failure (22). `-o /dev/null` is a probe and copies nothing.
CURL = """#!/usr/bin/env bash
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
name="${url##*/}"
[ -f "$SERVE/$name" ] || exit 22
[ "$out" = /dev/null ] || cp "$SERVE/$name" "$out"
"""
NPM = '#!/bin/sh\necho "npm $(basename "$PWD") $*" >> "$CALLS_LOG"\n'
UNAME = '#!/bin/sh\nif [ "${1:-}" = -m ]; then echo "$FAKE_MACHINE"; else command -p uname "$@"; fi\n'
# Logged in, and every attestation verifies: these tests are about the routes, not who built a
# bundle (test_install_prebuilt_bundle_attestation.py). Logged out, a release's bundle is not taken.
GH = '#!/bin/sh\ncase "$1 ${2:-}" in\n  "attestation --help" | "auth status" | "attestation verify") exit 0 ;;\nesac\nexit 1\n'
GH_LOGGED_OUT = '#!/bin/sh\n[ "$1 ${2:-}" = "attestation --help" ] && exit 0\nexit 1\n'


def _git(*args: str, cwd: Path) -> str:
    env = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_TERMINAL_PROMPT": "0"}
    return subprocess.run(["git", *args], cwd=cwd, env=env, check=True, capture_output=True, text=True).stdout.strip()


def _commit(tree: Path, message: str) -> str:
    _git("add", "-A", cwd=tree)
    _git("-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", "commit", "-q", "-m", message, cwd=tree)
    return _git("rev-parse", "HEAD", cwd=tree)


# No service user, whatever this host has: step 5 lends a build from source to that user (#2220),
# and ends its processes after; these tests are about the routes, not about who builds.
NO_SERVICE_USER = '#!/bin/bash\n[[ "$*" == "-u balance" ]] && exit 1\nexec /usr/bin/id "$@"\n'


def _cut(text: str, opener: str) -> str:
    """A function of install.sh as written: from `opener` to the first `}` at column 0 after it."""
    lines = text.splitlines()
    start = lines.index(opener)
    return "\n".join(lines[start : lines.index("}", start + 1) + 1]) + "\n"


def make_tree(tmp_path: Path) -> tuple[Path, str, str]:
    """An installation whose frontend and landing changed after a first commit; returns (tree,
    the first commit, HEAD). backend/.env holds a key and nothing about the routes."""
    tree = tmp_path / "opt-balance"
    for sub in ("backend/scripts", "frontend", "landing", "scripts"):
        (tree / sub).mkdir(parents=True)
    (tree / ".gitignore").write_text("frontend/.next/\nfrontend/.env.local\nlanding/dist/\nbackend/.env\n", encoding="utf-8")
    shutil.copy(HELPER, tree / "scripts" / HELPER.name)
    (tree / "scripts" / "install_pdf_renderer_deps.sh").write_text("true\n", encoding="utf-8")
    (tree / "backend" / "scripts" / "install_scalar_assets.sh").write_text("true\n", encoding="utf-8")
    (tree / "frontend" / ".env.local.example").write_text("NEXT_PUBLIC_API_URL=\n", encoding="utf-8")
    (tree / "frontend" / "page.tsx").write_text("the dashboard, before\n", encoding="utf-8")
    (tree / "landing" / "index.html").write_text("the landing, before\n", encoding="utf-8")
    _git("init", "-q", cwd=tree)
    before = _commit(tree, "before")
    (tree / "frontend" / "page.tsx").write_text("the dashboard, after\n", encoding="utf-8")
    (tree / "landing" / "index.html").write_text("the landing, after\n", encoding="utf-8")
    after = _commit(tree, "after")
    (tree / "backend" / ".env").write_text("SECRET_KEY=kept\n", encoding="utf-8")
    return tree, before, after


def _pack(out_dir: Path, name: str, top: str, files: dict[str, str], manifest: dict[str, str]) -> Path:
    """A tarball holding `top/` with `files`, the manifest where pack_release_artefact.sh puts it,
    and its `.sha256` beside it."""
    staging = out_dir / f"staging-{name}"
    for rel, body in files.items():
        (staging / top / rel).parent.mkdir(parents=True, exist_ok=True)
        (staging / top / rel).write_text(body, encoding="utf-8")
    where = staging / top if top == "standalone" else staging
    (where / "balance-artefact.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    bundle = out_dir / name
    with tarfile.open(bundle, "w:gz") as tar:
        for member in sorted(staging.iterdir()):
            tar.add(member, arcname=member.name)
    digest = hashlib.sha256(bundle.read_bytes()).hexdigest()
    (out_dir / f"{name}.sha256").write_text(f"{digest}  {name}\n", encoding="utf-8")
    return bundle


def frontend_bundle(out_dir: Path, name: str, commit: str, marker: str) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    files = {"server.mjs": "// server\n", "balance-bundle.json": "{}\n", "marker.txt": marker}
    return _pack(out_dir, name, "standalone", files, {"component": "frontend", "version": marker, "commit": commit})


def landing_bundle(out_dir: Path, name: str, commit: str, marker: str) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    return _pack(out_dir, name, "dist", {"index.html": marker}, {"component": "landing", "version": marker, "commit": commit})


def run_step_5(tmp_path: Path, tree: Path, *, release_tag: str = "", machine: str = "x86_64",
               env: dict[str, str] | None = None, origin: str = f"https://github.com/{SLUG}",
               gh: str = GH) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    """install.sh's real step 5 on `tree`, as step 3 leaves it (`release_tag` is the release HEAD
    stands on); returns the run and every npm and curl call."""
    stubs = tmp_path / "stubs"
    stubs.mkdir(exist_ok=True)
    for name, body in (("npm", NPM), ("curl", CURL), ("uname", UNAME), ("gh", gh), ("id", NO_SERVICE_USER)):
        (stubs / name).write_text(body, encoding="utf-8")
        (stubs / name).chmod(0o755)
    log = tmp_path / "calls.log"
    log.write_text("", encoding="utf-8")
    text = INSTALL_SH.read_text(encoding="utf-8")
    script = (
        "set -euo pipefail\nSUDO=''\n"
        + _functions(text)
        + _cut(text, "repo_web_url() {")
        + 'log_step() { echo "==> $1"; }\n'
        + 'ui_jobs() { echo "JOBS: $*" >> "$CALLS_LOG"; }\nui_job() { :; }\n'
        + f'ROOT_DIR="{tree}"\nBACKEND_DIR="{tree}/backend"\nFRONTEND_DIR="{tree}/frontend"\n'
        + "FRONTEND_HOST=192.0.2.35\nusable_mb=8000\n"
        + f'REPO_URL_PERSISTED="{origin}"\n'
        + f'RELEASE_TAG="{release_tag}"\n'
        + _cut(text, "step_build() {")
        + "step_build\n"
        + 'for note in ${NOTE_TEXT[@]+"${NOTE_TEXT[@]}"}; do echo "NOTE: $note"; done\n'
    )
    full_env = {k: v for k, v in os.environ.items()
                if k not in ("BALANCE_PREBUILT_FRONTEND", "BALANCE_RELEASE_DOWNLOADS") and not k.startswith("VITE_")}
    full_env.update({
        "PATH": f"{stubs}:{os.environ['PATH']}", "CALLS_LOG": str(log), "SERVE": str(tmp_path / "release"),
        "FAKE_MACHINE": machine, "GIT_CONFIG_GLOBAL": "/dev/null",
        # A user that does not exist, so the helper skips its chown instead of reaching for `balance`.
        "BALANCE_SERVICE_USER": "no-such-user-2085",
        **(env or {}),
    })
    proc = subprocess.run(["bash", "-c", script], cwd=tmp_path, env=full_env, capture_output=True, text=True)
    return proc, log.read_text(encoding="utf-8").splitlines()


def served(tree: Path) -> str | None:
    marker = tree / "frontend" / ".next" / "standalone" / "marker.txt"
    return marker.read_text(encoding="utf-8") if marker.exists() else None


def recorded(tree: Path) -> list[str]:
    text = (tree / "backend" / ".env").read_text(encoding="utf-8")
    return [line for line in text.splitlines() if line.startswith("BALANCE_PREBUILT_FRONTEND=")]


def npm_in(calls: list[str], folder: str) -> list[str]:
    return [call for call in calls if call.startswith(f"npm {folder} ")]


# ── The artefact the operator names ──────────────────────────────────────────────────────────


def test_a_named_bundle_built_from_another_frontend_is_refused_and_not_recorded(tmp_path: Path) -> None:
    tree, before, _ = make_tree(tmp_path)
    bundle = frontend_bundle(tmp_path / "artefacts", "balance-frontend-0.3.9.tar.gz", before, "stale")

    proc, calls = run_step_5(tmp_path, tree, env={"BALANCE_PREBUILT_FRONTEND": str(bundle)})

    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert REFUSED in proc.stderr
    assert served(tree) is None, "a refused bundle never reaches the directory the service starts from"
    assert recorded(tree) == [], "and is not recorded for the updates either"
    assert not npm_in(calls, "frontend"), "nor is the dashboard built behind the operator's back"


def test_a_named_bundle_built_from_this_frontend_installs_and_is_recorded(tmp_path: Path) -> None:
    tree, _, after = make_tree(tmp_path)
    bundle = frontend_bundle(tmp_path / "artefacts", "balance-frontend-0.3.9.tar.gz", after, "fits")

    proc, calls = run_step_5(tmp_path, tree, env={"BALANCE_PREBUILT_FRONTEND": str(bundle)})

    assert proc.returncode == 0, proc.stderr
    assert served(tree) == "fits"
    assert recorded(tree) == [f"BALANCE_PREBUILT_FRONTEND={bundle}"]
    assert "built from" in proc.stdout and "the frontend this tree holds" in proc.stdout, "--match-tree was asked"
    assert not npm_in(calls, "frontend")


# ── The bundle of the release the tree stands on ───────────────────────────────────────────────


def test_a_new_installation_on_a_release_takes_that_releases_bundle_for_this_machine(tmp_path: Path) -> None:
    tree, _, after = make_tree(tmp_path)
    frontend_bundle(tmp_path / "release", "balance-frontend-9.9.9-linux-x64.tar.gz", after, "release")

    proc, calls = run_step_5(tmp_path, tree, release_tag="v9.9.9")

    assert proc.returncode == 0, proc.stderr
    assert served(tree) == "release"
    assert not npm_in(calls, "frontend"), "nothing is built on the box"
    assert f"curl {RELEASES}/v9.9.9/balance-frontend-9.9.9-linux-x64.tar.gz" in calls
    assert recorded(tree) == [], "the release's own bundle is not an artefact the updates must keep taking"
    assert "JOBS: Prebuilt dashboard PDF renderer" in calls


def test_without_a_logged_in_gh_a_new_installation_on_a_release_builds_from_source_and_says_why(
    tmp_path: Path,
) -> None:
    """#2221: the checksum beside the bundle proves only that the download is whole. Without the GitHub
    CLI, logged in, nobody checks who built it, so the release's bundle is not taken."""
    tree, _, after = make_tree(tmp_path)
    frontend_bundle(tmp_path / "release", "balance-frontend-9.9.9-linux-x64.tar.gz", after, "release")

    proc, calls = run_step_5(tmp_path, tree, release_tag="v9.9.9", gh=GH_LOGGED_OUT)

    assert proc.returncode == 0, proc.stderr
    assert served(tree) is None, "no bundle went in on its checksum alone"
    assert npm_in(calls, "frontend") == ["npm frontend ci", "npm frontend run build"]
    assert f"curl {RELEASES}/v9.9.9/balance-frontend-9.9.9-linux-x64.tar.gz" not in calls
    assert "JOBS: Dashboard packages PDF renderer Dashboard build" in calls
    assert "built from source" in proc.stdout, proc.stdout
    notes = [line for line in proc.stdout.splitlines() if line.startswith("NOTE: ")]
    assert any("gh" in note and "built here" in note for note in notes), proc.stdout


def test_release_downloads_names_where_a_releases_bundles_come_from_on_any_origin(tmp_path: Path) -> None:
    """BALANCE_RELEASE_DOWNLOADS (#2085): a mirror, or install-test.yml's directory, in place of
    GitHub's release page, also for an origin that is not GitHub, which otherwise has no releases."""
    tree, _, after = make_tree(tmp_path)
    frontend_bundle(tmp_path / "release", "balance-frontend-9.9.9-linux-x64.tar.gz", after, "mirrored")

    proc, calls = run_step_5(tmp_path, tree, release_tag="v9.9.9", origin="/srv/upstream.git",
                             env={"BALANCE_RELEASE_DOWNLOADS": "https://mirror.example/balance/"})

    assert proc.returncode == 0, proc.stderr
    assert served(tree) == "mirrored"
    assert "curl https://mirror.example/balance/v9.9.9/balance-frontend-9.9.9-linux-x64.tar.gz" in calls
    assert not npm_in(calls, "frontend")

    proc, calls = run_step_5(tmp_path, tree, release_tag="v9.9.9", origin="/srv/upstream.git")
    assert proc.returncode == 0, proc.stderr
    assert npm_in(calls, "frontend"), "without it, an origin that is not GitHub has no release to fetch from"


def test_on_a_bundle_the_packages_an_earlier_build_left_go_and_a_build_keeps_its_own(tmp_path: Path) -> None:
    """The PDF renderer's browser helper, and the landing prerender, take Playwright from
    frontend/node_modules before the bundle's: left from a build of an older release, they would
    install that release's browser, and the deployed dashboard would look for another (#2085)."""
    tree, _, after = make_tree(tmp_path)
    (tree / "frontend" / "node_modules" / "playwright").mkdir(parents=True)
    frontend_bundle(tmp_path / "release", "balance-frontend-9.9.9-linux-x64.tar.gz", after, "release")

    proc, _ = run_step_5(tmp_path, tree, release_tag="v9.9.9")
    assert proc.returncode == 0, proc.stderr
    assert served(tree) == "release"
    assert not (tree / "frontend" / "node_modules").exists()

    (tree / "frontend" / "node_modules" / "playwright").mkdir(parents=True)
    proc, calls = run_step_5(tmp_path, tree)
    assert proc.returncode == 0, proc.stderr
    assert npm_in(calls, "frontend")
    assert (tree / "frontend" / "node_modules" / "playwright").is_dir(), "a build keeps the packages it builds with"


def test_a_release_bundle_built_from_another_frontend_is_refused(tmp_path: Path) -> None:
    tree, before, _ = make_tree(tmp_path)
    frontend_bundle(tmp_path / "release", "balance-frontend-9.9.9-linux-x64.tar.gz", before, "stale")

    proc, calls = run_step_5(tmp_path, tree, release_tag="v9.9.9")

    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert REFUSED in proc.stderr
    assert served(tree) is None
    assert not npm_in(calls, "frontend"), "a refusal is not a reason to build instead"


def test_an_arm64_machine_asks_for_the_arm64_bundle_and_builds_without_one(tmp_path: Path) -> None:
    tree, _, after = make_tree(tmp_path)
    frontend_bundle(tmp_path / "release", "balance-frontend-9.9.9-linux-x64.tar.gz", after, "x64 only")

    proc, calls = run_step_5(tmp_path, tree, release_tag="v9.9.9", machine="aarch64")

    assert proc.returncode == 0, proc.stderr
    assert f"curl {RELEASES}/v9.9.9/balance-frontend-9.9.9-linux-arm64.tar.gz.sha256" in calls
    assert served(tree) is None, "never another architecture's bundle"
    assert npm_in(calls, "frontend") == ["npm frontend ci", "npm frontend run build"]


def test_a_release_whose_helper_cannot_answer_is_built_from_source(tmp_path: Path) -> None:
    """Every release before #2085 carries a helper that knows no `--available` and stops on it with
    exit 2, and attaches no bundle per architecture: such a release is built from source."""
    tree, _, _ = make_tree(tmp_path)
    (tree / "scripts" / HELPER.name).write_text(
        'echo "helper $*" >> "$CALLS_LOG"\n'
        'case " $* " in *" --available "*) echo "unknown argument" >&2; exit 2 ;; esac\n', encoding="utf-8")

    proc, calls = run_step_5(tmp_path, tree, release_tag="v0.4.0")

    assert proc.returncode == 0, proc.stderr
    assert npm_in(calls, "frontend") == ["npm frontend ci", "npm frontend run build"]
    assert all("--available" in call for call in calls if call.startswith("helper ")), calls
