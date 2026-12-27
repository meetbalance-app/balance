"""A prebuilt frontend bundle goes in only with a checksum that matches it (#1366).

`install_prebuilt_bundle.sh` used to warn about a missing `.sha256` and install the archive
anyway. It refuses now, and install-test.yml asserts that in a container that runs weekly or on a
path filter, so a regression could stay unseen for days. These tests run the REAL script, copied
into a sandbox so that the `frontend/` it derives from its own location is the sandbox's, against
a bundle packed here. The first test installs, so a refusal below comes from the checksum and not
from a broken fixture.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import tarfile
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "install_prebuilt_bundle.sh"

pytestmark = pytest.mark.skipif(
    shutil.which("sha256sum") is None or shutil.which("tar") is None, reason="needs sha256sum and tar"
)


@pytest.fixture
def sandbox(tmp_path: Path) -> Path:
    (tmp_path / "scripts").mkdir()
    shutil.copy(SCRIPT, tmp_path / "scripts" / SCRIPT.name)
    standalone = tmp_path / "staging" / "standalone"
    standalone.mkdir(parents=True)
    (standalone / "server.mjs").write_text("// server\n", encoding="utf-8")
    (standalone / "balance-bundle.json").write_text("{}\n", encoding="utf-8")
    with tarfile.open(tmp_path / "bundle.tar.gz", "w:gz") as tar:
        tar.add(standalone, arcname="standalone")
    return tmp_path


def _checksum(sandbox: Path, digest: str | None = None) -> None:
    bundle = sandbox / "bundle.tar.gz"
    digest = digest if digest is not None else hashlib.sha256(bundle.read_bytes()).hexdigest()
    (sandbox / "bundle.tar.gz.sha256").write_text(f"{digest}  bundle.tar.gz\n", encoding="utf-8")


def _install(sandbox: Path) -> subprocess.CompletedProcess[str]:
    # A user that does not exist, so the script skips its chown instead of reaching for `balance`.
    env = {**os.environ, "BALANCE_SERVICE_USER": "no-such-user-1366"}
    return subprocess.run(
        ["bash", str(sandbox / "scripts" / SCRIPT.name), "--file", str(sandbox / "bundle.tar.gz")],
        env=env, capture_output=True, text=True, check=False,
    )


def test_a_bundle_with_its_checksum_installs(sandbox: Path) -> None:
    _checksum(sandbox)
    proc = _install(sandbox)
    assert proc.returncode == 0, proc.stderr
    assert (sandbox / "frontend" / ".next" / "standalone" / "server.mjs").is_file()


@pytest.mark.parametrize("empty", [False, True], ids=["missing", "empty"])
def test_a_bundle_without_a_checksum_is_refused(sandbox: Path, empty: bool) -> None:
    if empty:
        (sandbox / "bundle.tar.gz.sha256").write_text("", encoding="utf-8")
    proc = _install(sandbox)
    assert proc.returncode == 1
    assert "no .sha256 beside the artefact" in proc.stderr
    assert not (sandbox / "frontend" / ".next").exists()


def test_a_checksum_that_does_not_match_is_refused(sandbox: Path) -> None:
    _checksum(sandbox, "0" * 64)
    proc = _install(sandbox)
    assert proc.returncode == 1
    assert "checksum mismatch" in proc.stderr
    assert not (sandbox / "frontend" / ".next").exists()
