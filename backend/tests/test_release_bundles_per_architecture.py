"""Every release carries a ready-made frontend for x64 and arm64 and a ready-made landing (#2085).

The owner's decisions of 5 October 2026: updates follow release tags with a bundle made by the
release, nothing is built on the box, and arm64 stays supported. release.yml built one x64 frontend
bundle and no landing, so an arm64 box and every landing were still built where they run.

What these hold:
  - release.yml builds the frontend on a runner of each architecture (a GitHub-hosted arm64 runner,
    so `npm ci` installs that machine's own native packages), proves each bundle on a clean machine
    of its own architecture, builds one landing bundle with no analytics values, and attaches and
    attests every bundle with its `.sha256`;
  - pack_release_artefact.sh names a frontend bundle by its architecture and packs the landing;
  - install_prebuilt_bundle.sh asks a release for this machine's bundle, installs the landing, and
    answers whether a release has a bundle (`--available`) without installing anything.
The scripts run for real in sandboxes with `curl` and `uname` stubbed; the workflow is read as text,
since GitHub Actions cannot run here.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

from tests.test_install_prebuilt_bundle_match_tree import CURL, UNAME, landing_bundle

REPO_ROOT = Path(__file__).resolve().parents[2]
RELEASE = REPO_ROOT / ".github" / "workflows" / "release.yml"
PACK = REPO_ROOT / "scripts" / "pack_release_artefact.sh"
HELPER = REPO_ROOT / "scripts" / "install_prebuilt_bundle.sh"
SLUG = "example-owner/balance"
RELEASES = f"https://github.com/{SLUG}/releases/download"

pytestmark = pytest.mark.skipif(
    any(shutil.which(tool) is None for tool in ("git", "tar", "sha256sum")),
    reason="needs git, tar and sha256sum",
)


def _workflow() -> str:
    return RELEASE.read_text(encoding="utf-8")


def _job(name: str) -> str:
    """The lines of one job: from its key under `jobs:` to the next key at the same indent."""
    jobs = _workflow().split("\njobs:\n", 1)[1]
    body = jobs.split(f"\n  {name}:\n", 1)[1]
    end = next((i for i, line in enumerate(body.splitlines())
                if line.startswith("  ") and not line.startswith("   ") and line.strip().endswith(":")
                and not line.lstrip().startswith("#")), None)
    return "\n".join(body.splitlines()[:end])


def _assets() -> list[str]:
    head = _workflow().split("\njobs:\n", 1)[0]
    block = head.split("RELEASE_ASSETS: |\n", 1)[1].splitlines()
    return [line.strip() for line in block if line.startswith("    ") and line.strip()]


# ── release.yml ─────────────────────────────────────────────────────────────────────────────────


def test_the_frontend_is_built_on_a_runner_of_each_architecture() -> None:
    bundle = _job("bundle")
    assert "runs-on: ${{ matrix.runner }}" in bundle
    pairs = re.findall(r"- arch: (\S+)\n\s+runner: (\S+)", bundle)
    assert sorted(pairs) == [("arm64", "ubuntu-24.04-arm"), ("x64", "ubuntu-24.04")]
    assert 'bash scripts/pack_release_artefact.sh --version "${{ steps.version.outputs.version }}" --arch "linux-${{ matrix.arch }}"' in bundle
    assert "name: frontend-bundle-${{ matrix.arch }}" in bundle


def test_each_bundle_is_proven_on_a_clean_machine_of_its_own_architecture() -> None:
    verify = _job("verify-bundle")
    assert "runs-on: ${{ matrix.runner }}" in verify
    assert sorted(re.findall(r"- arch: (\S+)\n\s+runner: (\S+)", verify)) == [
        ("arm64", "ubuntu-24.04-arm"), ("x64", "ubuntu-24.04")]
    assert "name: frontend-bundle-${{ matrix.arch }}" in verify
    assert "actions/checkout" not in verify, "a machine with no repository"
    # The bundle names the machine it was built for, and this machine is that one.
    assert '"arch": "linux-${{ matrix.arch }}"' in verify
    assert "node server.mjs" in verify


def test_one_landing_bundle_is_built_with_no_analytics_and_its_pages_prerendered() -> None:
    landing = _job("landing-bundle")
    assert "PRERENDER_STRICT=1 npm run build" in landing
    assert "VITE_" not in landing, "no analytics value reaches the release's landing"
    assert "data-website-id" in landing, "the built pages are checked for an analytics tag"
    assert "--landing" in landing and "name: landing-bundle" in landing


def test_the_release_attaches_every_bundle_with_its_checksum() -> None:
    assets = _assets()
    for name in ("dist-artefacts/balance-frontend-*-linux-x64.tar.gz", "dist-artefacts/balance-frontend-*-linux-arm64.tar.gz",
                 "dist-artefacts/balance-landing-*.tar.gz"):
        assert name in assets and f"{name}.sha256" in assets, name
    # Each one named on its own: the publication check refuses a name that matched nothing, so a
    # release missing one architecture cannot publish.
    assert "dist-artefacts/balance-frontend-*.tar.gz" not in assets


@pytest.mark.parametrize("job", ["sbom", "publish"])
def test_the_jobs_that_read_or_publish_the_bundles_download_all_three(job: str) -> None:
    body = _job(job)
    for name in ("frontend-bundle-x64", "frontend-bundle-arm64", "landing-bundle"):
        assert f"name: {name}\n" in body + "\n", (job, name)
    needs = body.split("needs:", 1)[1].split("\n", 1)[0]
    assert "landing-bundle" in needs and "verify-bundle" in needs


def test_every_tarball_is_attested() -> None:
    subject = _job("publish").split("subject-path:", 1)[1].split("\n", 1)[0]
    assert "dist-artefacts/*.tar.gz" in subject, "the frontend bundles and the landing bundle"


def test_the_workflow_passes_the_repositorys_own_hardening_check() -> None:
    proc = subprocess.run([sys.executable, str(REPO_ROOT / "scripts" / "check_workflow_hardening.py")],
                          capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stdout


# ── pack_release_artefact.sh ───────────────────────────────────────────────────────────────────


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A repository with a built frontend bundle and a built landing, as the release jobs leave them."""
    root = tmp_path / "repo"
    (root / "scripts").mkdir(parents=True)
    shutil.copy(PACK, root / "scripts" / PACK.name)
    standalone = root / "frontend" / ".next" / "standalone"
    standalone.mkdir(parents=True)
    (standalone / "server.mjs").write_text("// server\n", encoding="utf-8")
    (standalone / "balance-bundle.json").write_text("{}\n", encoding="utf-8")
    (root / "frontend" / ".next" / "BUILD_ID").write_text("build-1\n", encoding="utf-8")
    (root / "landing" / "dist" / "nl").mkdir(parents=True)
    (root / "landing" / "dist" / "index.html").write_text("<html>the landing</html>\n", encoding="utf-8")
    (root / "landing" / "dist" / "nl" / "index.html").write_text("<html>de landing</html>\n", encoding="utf-8")
    env = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null"}
    subprocess.run(["git", "init", "-q"], cwd=root, check=True, env=env)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false",
                    "commit", "-q", "--allow-empty", "-m", "one"], cwd=root, check=True, env=env)
    return root


def _pack(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["bash", str(repo / "scripts" / PACK.name), "--version", "1.2.3", *args],
                          capture_output=True, text=True, check=False, env={**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null"})


def _members(tarball: Path) -> dict[str, bytes]:
    found: dict[str, bytes] = {}
    with tarfile.open(tarball) as tar:
        for member in tar.getmembers():
            handle = tar.extractfile(member) if member.isfile() else None
            if handle is not None:
                found[member.name] = handle.read()
    return found


def test_a_frontend_bundle_is_named_and_marked_by_its_architecture(repo: Path) -> None:
    proc = _pack(repo, "--arch", "linux-arm64")
    assert proc.returncode == 0, proc.stderr
    tarball = repo / "dist-artefacts" / "balance-frontend-1.2.3-linux-arm64.tar.gz"
    assert tarball.is_file() and (repo / "dist-artefacts" / f"{tarball.name}.sha256").is_file()
    manifest = json.loads(_members(tarball)["standalone/balance-artefact.json"])
    assert manifest["component"] == "frontend" and manifest["arch"] == "linux-arm64"


def test_an_unknown_architecture_is_refused(repo: Path) -> None:
    proc = _pack(repo, "--arch", "linux-riscv64")
    assert proc.returncode == 2
    assert not (repo / "dist-artefacts").exists()


def test_the_landing_is_packed_with_its_manifest_beside_the_pages(repo: Path) -> None:
    proc = _pack(repo, "--landing")
    assert proc.returncode == 0, proc.stderr
    tarball = repo / "dist-artefacts" / "balance-landing-1.2.3.tar.gz"
    members = _members(tarball)
    assert set(members) == {"balance-artefact.json", "dist/index.html", "dist/nl/index.html"}
    manifest = json.loads(members["balance-artefact.json"])
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True, check=True).stdout.strip()
    assert (manifest["component"], manifest["version"], manifest["commit"]) == ("landing", "1.2.3", head)
    assert not (repo / "landing" / "dist" / "balance-artefact.json").exists(), "nothing added to what the landing serves"


def test_a_landing_that_was_not_built_is_not_packed(repo: Path) -> None:
    shutil.rmtree(repo / "landing" / "dist")
    proc = _pack(repo, "--landing")
    assert proc.returncode == 1
    assert "no built landing" in proc.stderr


# ── install_prebuilt_bundle.sh ─────────────────────────────────────────────────────────────────


# Logged in and verifying: these tests are about which bundle is asked for, not who built it.
GH = '#!/bin/sh\ncase "$1 ${2:-}" in\n  "attestation --help" | "auth status" | "attestation verify") exit 0 ;;\nesac\nexit 1\n'


def _helper(tmp_path: Path, *args: str, machine: str = "x86_64") -> tuple[subprocess.CompletedProcess[str], list[str]]:
    root = tmp_path / "install"
    (root / "scripts").mkdir(parents=True, exist_ok=True)
    shutil.copy(HELPER, root / "scripts" / HELPER.name)
    stubs = tmp_path / "stubs"
    stubs.mkdir(exist_ok=True)
    for name, body in (("curl", CURL), ("uname", UNAME), ("gh", GH)):
        (stubs / name).write_text(body, encoding="utf-8")
        (stubs / name).chmod(0o755)
    log = tmp_path / "calls.log"
    log.write_text("", encoding="utf-8")
    env = {**os.environ, "PATH": f"{stubs}:{os.environ['PATH']}", "CALLS_LOG": str(log), "SERVE": str(tmp_path / "release"),
           "FAKE_MACHINE": machine, "BALANCE_REPO_SLUG": SLUG, "BALANCE_SERVICE_USER": "no-such-user-2085"}
    proc = subprocess.run(["bash", str(root / "scripts" / HELPER.name), *args], env=env, capture_output=True, text=True, check=False)
    return proc, log.read_text(encoding="utf-8").splitlines()


@pytest.mark.parametrize(("machine", "arch"), [("x86_64", "x64"), ("aarch64", "arm64"), ("arm64", "arm64")])
def test_a_version_asks_the_release_for_this_machines_bundle(tmp_path: Path, machine: str, arch: str) -> None:
    _, calls = _helper(tmp_path, "--version", "1.2.3", machine=machine)
    assert calls[0] == f"curl {RELEASES}/v1.2.3/balance-frontend-1.2.3-linux-{arch}.tar.gz"


def test_a_machine_no_release_builds_for_is_refused_before_any_download(tmp_path: Path) -> None:
    proc, calls = _helper(tmp_path, "--version", "1.2.3", machine="riscv64")
    assert proc.returncode == 1
    assert "riscv64" in proc.stderr
    assert calls == []


def test_available_answers_from_the_checksum_and_installs_nothing(tmp_path: Path) -> None:
    release = tmp_path / "release"
    release.mkdir()
    (release / "balance-frontend-1.2.3-linux-x64.tar.gz.sha256").write_text("0" * 64 + "\n", encoding="utf-8")

    there, calls = _helper(tmp_path, "--available", "--version", "1.2.3")
    assert there.returncode == 0, there.stderr
    assert calls == [f"curl {RELEASES}/v1.2.3/balance-frontend-1.2.3-linux-x64.tar.gz.sha256"]
    missing, _ = _helper(tmp_path, "--available", "--version", "1.2.3", machine="aarch64")
    assert missing.returncode == 1
    landing, _ = _helper(tmp_path, "--available", "--landing", "--version", "1.2.3")
    assert landing.returncode == 1
    assert not (tmp_path / "install" / "frontend").exists()


def test_the_landing_of_a_release_goes_into_landing_dist(tmp_path: Path) -> None:
    landing_bundle(tmp_path / "release", "balance-landing-1.2.3.tar.gz", "0" * 40, "the release's landing")
    (tmp_path / "install" / "landing" / "dist").mkdir(parents=True)
    (tmp_path / "install" / "landing" / "dist" / "old.html").write_text("old\n", encoding="utf-8")

    proc, calls = _helper(tmp_path, "--landing", "--version", "1.2.3")

    assert proc.returncode == 0, proc.stderr
    assert calls[0] == f"curl {RELEASES}/v1.2.3/balance-landing-1.2.3.tar.gz"
    dist = tmp_path / "install" / "landing" / "dist"
    assert (dist / "index.html").read_text(encoding="utf-8") == "the release's landing"
    assert not (dist / "old.html").exists(), "swapped whole, not merged"
    assert not (dist / "balance-artefact.json").exists(), "the manifest is not served"


def test_a_release_without_the_bundle_says_how_to_name_an_older_one(tmp_path: Path) -> None:
    """v0.4.0 and older attach one x64 dashboard without the architecture in its name."""
    proc, calls = _helper(tmp_path, "--version", "0.4.0")
    assert proc.returncode == 1
    assert calls == [f"curl {RELEASES}/v0.4.0/balance-frontend-0.4.0-linux-x64.tar.gz"]
    assert "balance-frontend-<version>.tar.gz: name that file with --url" in proc.stderr
    assert not (tmp_path / "install" / "frontend").exists()
