"""A bundle downloaded from a release goes in only when its attestation verifies (#1366, #2221).

The checksum is published beside the tarball, so it proves the download arrived whole and not who
built it. Every release attests the tarball, and install_prebuilt_bundle.sh asks
`gh attestation verify` about a bundle it downloads from this repository's releases; without the
GitHub CLI, logged in, such a bundle is refused (#2221). These tests run the REAL script in a
sandbox, with a `curl` that serves a bundle packed here and a `gh` whose answers the test chooses;
both write down how they were called. A local pack has no attestation, so a --file or a --url
elsewhere must never be asked.
"""

from __future__ import annotations

import hashlib
import os
import platform
import shutil
import subprocess
import tarfile
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "install_prebuilt_bundle.sh"
SLUG = "example-owner/balance"
# A release names each dashboard by its architecture (#2085); a version asks for this machine's.
ARCH = {"x86_64": "x64", "amd64": "x64", "aarch64": "arm64", "arm64": "arm64"}.get(platform.machine().lower(), "unknown")
RELEASE_URL = f"https://github.com/{SLUG}/releases/download/v0.3.9/balance-frontend-0.3.9-linux-{ARCH}.tar.gz"

pytestmark = pytest.mark.skipif(
    shutil.which("sha256sum") is None or shutil.which("tar") is None, reason="needs sha256sum and tar"
)

# Serves the bundle the test packed for any URL, and its checksum for the `.sha256`.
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
case "$url" in
  *.sha256) cp "$SERVE/bundle.tar.gz.sha256" "$out" ;;
  *) cp "$SERVE/bundle.tar.gz" "$out" ;;
esac
"""

# A GitHub CLI whose login and verdict the test sets.
GH = """#!/usr/bin/env bash
echo "gh $*" >> "$CALLS_LOG"
case "$1 ${2:-}" in
  "attestation --help") exit 0 ;;
  "auth status") exit "$FAKE_GH_AUTH" ;;
  "attestation verify")
    [ "$FAKE_GH_VERIFY" = 0 ] || echo "no attestations found for this artifact" >&2
    exit "$FAKE_GH_VERIFY" ;;
esac
exit 1
"""


@pytest.fixture
def sandbox(tmp_path: Path) -> Path:
    (tmp_path / "scripts").mkdir()
    shutil.copy(SCRIPT, tmp_path / "scripts" / SCRIPT.name)
    standalone = tmp_path / "staging" / "standalone"
    standalone.mkdir(parents=True)
    (standalone / "server.mjs").write_text("// server\n", encoding="utf-8")
    (standalone / "balance-bundle.json").write_text("{}\n", encoding="utf-8")
    bundle = tmp_path / "bundle.tar.gz"
    with tarfile.open(bundle, "w:gz") as tar:
        tar.add(standalone, arcname="standalone")
    digest = hashlib.sha256(bundle.read_bytes()).hexdigest()
    (tmp_path / "bundle.tar.gz.sha256").write_text(f"{digest}  bundle.tar.gz\n", encoding="utf-8")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, body in (("curl", CURL), ("gh", GH)):
        (bin_dir / name).write_text(body, encoding="utf-8")
        (bin_dir / name).chmod(0o755)
    return tmp_path


def _install(sandbox: Path, *args: str, auth: int = 0, verify: int = 0) -> subprocess.CompletedProcess[str]:
    env = {
        **os.environ,
        "PATH": f"{sandbox / 'bin'}{os.pathsep}{os.environ['PATH']}",
        "CALLS_LOG": str(sandbox / "calls.log"),
        "SERVE": str(sandbox),
        "FAKE_GH_AUTH": str(auth),
        "FAKE_GH_VERIFY": str(verify),
        "BALANCE_REPO_SLUG": SLUG,
        # A user that does not exist, so the script skips its chown instead of reaching for `balance`.
        "BALANCE_SERVICE_USER": "no-such-user-1366",
    }
    return subprocess.run(
        ["bash", str(sandbox / "scripts" / SCRIPT.name), *args],
        env=env, capture_output=True, text=True, check=False,
    )


def _calls(sandbox: Path) -> list[str]:
    log = sandbox / "calls.log"
    return log.read_text(encoding="utf-8").splitlines() if log.exists() else []


def _installed(sandbox: Path) -> bool:
    return (sandbox / "frontend" / ".next" / "standalone" / "server.mjs").is_file()


def test_a_release_bundle_whose_attestation_verifies_installs(sandbox: Path) -> None:
    proc = _install(sandbox, "--version", "0.3.9")
    assert proc.returncode == 0, proc.stderr
    assert _installed(sandbox)
    assert f"curl {RELEASE_URL}" in _calls(sandbox)
    verify = [c for c in _calls(sandbox) if c.startswith("gh attestation verify ")]
    assert len(verify) == 1
    assert verify[0].endswith(f"--repo {SLUG}")
    assert "attestation verified" in proc.stdout


def test_a_release_bundle_whose_attestation_fails_is_refused(sandbox: Path) -> None:
    proc = _install(sandbox, "--version", "0.3.9", verify=1)
    assert proc.returncode == 1
    assert "attestation does not verify" in proc.stderr
    assert "no attestations found for this artifact" in proc.stderr
    assert not (sandbox / "frontend" / ".next").exists()


def test_a_release_url_is_checked_like_a_version(sandbox: Path) -> None:
    proc = _install(sandbox, "--url", RELEASE_URL, verify=1)
    assert proc.returncode == 1
    assert "attestation does not verify" in proc.stderr
    assert not (sandbox / "frontend" / ".next").exists()


def test_without_a_logged_in_gh_a_release_bundle_is_refused_before_any_download(sandbox: Path) -> None:
    """#2221: the checksum is published beside the bundle, so it alone proves nothing about who built
    it. #1366 and #1997 let the bundle in on it with a warning; a box, which never has a logged-in
    gh, installed every release bundle that way."""
    proc = _install(sandbox, "--version", "0.3.9", auth=1)
    assert proc.returncode == 1, proc.stdout
    assert not _installed(sandbox)
    assert "refusing" in proc.stderr and "gh auth login" in proc.stderr, proc.stderr
    assert not any(c.startswith("curl ") for c in _calls(sandbox)), "nothing is downloaded"
    assert not any(c.startswith("gh attestation verify") for c in _calls(sandbox))


def test_without_gh_at_all_a_release_bundle_is_refused(sandbox: Path) -> None:
    (sandbox / "bin" / "gh").unlink()
    tools = sandbox / "tools"
    tools.mkdir()
    for tool in ("bash", "dirname", "uname", "mktemp", "rm", "cp", "mkdir", "mv", "cat", "sed", "awk", "tar", "gzip",
                 "sha256sum", "id", "chown"):
        found = shutil.which(tool)
        if found:
            (tools / tool).symlink_to(found)
    proc = subprocess.run(
        [shutil.which("bash") or "/bin/bash", str(sandbox / "scripts" / SCRIPT.name), "--version", "0.3.9"],
        env={"PATH": f"{sandbox / 'bin'}{os.pathsep}{tools}", "CALLS_LOG": str(sandbox / "calls.log"),
             "SERVE": str(sandbox), "BALANCE_REPO_SLUG": SLUG, "BALANCE_SERVICE_USER": "no-such-user-1366"},
        capture_output=True, text=True, check=False,
    )
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert not _installed(sandbox)
    assert "gh auth login" in proc.stderr, proc.stderr


@pytest.mark.parametrize(("auth", "expected"), [(0, 0), (1, 3)])
def test_available_answers_three_for_a_release_bundle_whose_provenance_cannot_be_checked(
    sandbox: Path, auth: int, expected: int,
) -> None:
    """install.sh and apply_update.sh take any answer but 0 as "build from source", as for a release
    that attaches no bundle; 3 says why, on the line the update and the installer show."""
    proc = _install(sandbox, "--available", "--version", "0.3.9", auth=auth)
    assert proc.returncode == expected, proc.stdout + proc.stderr
    if expected == 3:
        assert "built from source" in proc.stdout and "gh auth login" in proc.stdout, proc.stdout
    assert not _installed(sandbox)


@pytest.mark.parametrize("source", ["--file", "--url"])
def test_a_bundle_from_elsewhere_is_not_asked_for_an_attestation(sandbox: Path, source: str) -> None:
    # A local pack (pack_release_artefact.sh) is never attested; a gh that would refuse is not asked.
    where = str(sandbox / "bundle.tar.gz") if source == "--file" else "https://mirror.example/balance-frontend-0.3.9.tar.gz"
    proc = _install(sandbox, source, where, verify=1)
    assert proc.returncode == 0, proc.stderr
    assert _installed(sandbox)
    assert not any(c.startswith("gh ") for c in _calls(sandbox))
