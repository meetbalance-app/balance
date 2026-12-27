"""No job with a write token runs outside code, no workflow writes at its top, pip is pinned by hash, uv has one
version (install.sh's too) and arrives as a hash-checked archive, no download precedes its upload (#1366, #1771,
#1772, #1756)."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import check_workflow_hardening as gate  # noqa: E402 — scripts/ is on sys.path only from the line above

# The installer's uv block (#1366), on the version SPLIT pins: the release archive of that version, checked
# against the sha256 pinned per architecture (#1756).
INSTALL_SH = """\
UV_VERSION=0.11.17
UV_SHA256_X86_64=0017ccecaeb4d431d7f93b583ebff0c5c38e00eb734fcf13d05f72ca419125fe
UV_SHA256_AARCH64=de008880a903ac2c5654647dc19a75c0d6652313c977a2bc5ce05e1e3a93429e
if ! command -v uv >/dev/null 2>&1; then
  curl -fLsS -o "$UV_TMP/uv.tar.gz" \\
    "https://github.com/astral-sh/uv/releases/download/${UV_VERSION}/uv-${UV_TRIPLE}.tar.gz"
fi
"""
# The updater's, which reads the pins from install.sh.
UPDATE_SH = """\
UV_VERSION="$(sed -n 's/^UV_VERSION=//p' install.sh)"
curl -fLsS -o "$UV_TMP/uv.tar.gz" "https://github.com/astral-sh/uv/releases/download/${UV_VERSION}/uv-${UV_TRIPLE}.tar.gz"
"""
# The form #1756 retired: Astral's installer script piped into sh.
PIPED = 'curl -LsSf "https://astral.sh/uv/${UV_VERSION}/install.sh" | sh\n'


# The workflows' uv, pinned by version and by the hash of its file (#1772).
UV_TXT = "uv==0.11.17 \\\n    --hash=sha256:" + "0" * 64 + "\n"


@pytest.fixture
def wf(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(gate, "WORKFLOWS", tmp_path)
    monkeypatch.setattr(gate, "INSTALLER", tmp_path / "install.sh")
    monkeypatch.setattr(gate, "UPDATER", tmp_path / "apply_update.sh")
    monkeypatch.setattr(gate, "UV_REQUIREMENTS", tmp_path / "uv.txt")
    (tmp_path / "install.sh").write_text(INSTALL_SH, encoding="utf-8")
    (tmp_path / "apply_update.sh").write_text(UPDATE_SH, encoding="utf-8")
    (tmp_path / "uv.txt").write_text(UV_TXT, encoding="utf-8")
    return tmp_path


SPLIT = """\
name: release
permissions:
  contents: read
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - name: Install uv
        run: pip install --require-hashes -r .github/requirements/uv.txt
      - run: cd frontend && npm ci && npm run build
  publish:
    needs: build
    permissions:
      contents: write
    steps:
      # npm ci is what this job must never run; a comment saying so is not a run
      - uses: softprops/action-gh-release@abc
"""


# The form #1772 retired: a version, no hash.
DIRECT = SPLIT.replace("pip install --require-hashes -r .github/requirements/uv.txt", "pip install uv==0.11.17")


def _write(wf: Path, name: str, text: str) -> None:
    (wf / name).write_text(text, encoding="utf-8")


def test_the_split_and_the_pin_pass(wf: Path) -> None:
    _write(wf, "release.yml", SPLIT)
    assert gate.main() == 0


@pytest.mark.parametrize("spec", ["uv", "uv>=0.11"])
def test_an_unpinned_uv_fails(wf: Path, capsys: pytest.CaptureFixture[str], spec: str) -> None:
    _write(wf, "ci.yml", DIRECT.replace("uv==0.11.17", spec))
    assert gate.main() == 1
    assert f"ci.yml: `run: pip install {spec}` installs uv without `==<version>`" in capsys.readouterr().out


def test_two_pinned_versions_fail(wf: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _write(wf, "a.yml", SPLIT)
    _write(wf, "b.yml", DIRECT.replace("0.11.17", "0.11.18"))
    assert gate.main() == 1
    assert "more than one version: 0.11.17 (install.sh, uv.txt), 0.11.18 (b.yml)" in capsys.readouterr().out


def test_an_installer_on_another_uv_fails(wf: Path, capsys: pytest.CaptureFixture[str]) -> None:
    # #1366: install.sh fetched whatever uv Astral published last, while CI tested one version.
    _write(wf, "release.yml", SPLIT)
    _write(wf, "install.sh", INSTALL_SH.replace("0.11.17", "0.11.18"))
    assert gate.main() == 1
    assert "more than one version: 0.11.17 (uv.txt), 0.11.18 (install.sh)" in capsys.readouterr().out


@pytest.mark.parametrize("name,text", [("install.sh", INSTALL_SH), ("apply_update.sh", UPDATE_SH)])
def test_an_archive_url_without_the_pin_fails(
    wf: Path, capsys: pytest.CaptureFixture[str], name: str, text: str
) -> None:
    # Right today, and a second place to bump.
    _write(wf, "release.yml", SPLIT)
    _write(wf, name, text.replace("download/${UV_VERSION}/", "download/0.11.17/"))
    assert gate.main() == 1
    assert f"{name} fetches the uv archive of `0.11.17`" in capsys.readouterr().out


@pytest.mark.parametrize("name,text", [("install.sh", INSTALL_SH), ("apply_update.sh", UPDATE_SH)])
@pytest.mark.parametrize("url", [
    "https://astral.sh/uv/install.sh",  # the latest uv, whatever it is on the day
    "https://astral.sh/uv/${UV_VERSION}/install.sh",  # the pinned version, but a script run as it is served
])
def test_a_piped_installer_script_fails(
    wf: Path, capsys: pytest.CaptureFixture[str], name: str, text: str, url: str
) -> None:
    # #1756: the archive is checked before it is unpacked; a script piped into sh is run as served.
    _write(wf, "release.yml", SPLIT)
    _write(wf, name, text + PIPED.replace("https://astral.sh/uv/${UV_VERSION}/install.sh", url))
    assert gate.main() == 1
    assert f"{name} fetches Astral's installer script" in capsys.readouterr().out


@pytest.mark.parametrize("name", ["UV_SHA256_X86_64", "UV_SHA256_AARCH64"])
def test_an_architecture_without_its_hash_fails(wf: Path, capsys: pytest.CaptureFixture[str], name: str) -> None:
    _write(wf, "release.yml", SPLIT)
    kept = [line for line in INSTALL_SH.splitlines(keepends=True) if not line.startswith(f"{name}=")]
    _write(wf, "install.sh", "".join(kept))
    assert gate.main() == 1
    assert f"install.sh states `{name}=` with a sha256 0 times" in capsys.readouterr().out


def test_an_updater_that_fetches_no_archive_fails_closed(wf: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _write(wf, "release.yml", SPLIT)
    _write(wf, "apply_update.sh", "")
    assert gate.main() == 1
    assert "apply_update.sh fetches no uv release archive this check can read" in capsys.readouterr().out


@pytest.mark.parametrize("text", ["", INSTALL_SH.replace("UV_VERSION=0.11.17\n", "# UV_VERSION=0.11.17\n")],
                         ids=["empty", "only-in-a-comment"])
def test_an_installer_that_states_no_uv_fails_closed(wf: Path, capsys: pytest.CaptureFixture[str], text: str) -> None:
    _write(wf, "release.yml", SPLIT)
    _write(wf, "install.sh", text)
    assert gate.main() == 1
    assert "install.sh states `UV_VERSION=` 0 times" in capsys.readouterr().out


def test_a_write_job_that_runs_npx_fails(wf: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _write(wf, "release.yml", SPLIT.replace(
        "      - uses: softprops/action-gh-release@abc\n", "      - run: npx --yes something\n"))
    assert gate.main() == 1
    assert "release.yml: job `publish` can write contents and runs `npx`" in capsys.readouterr().out


def test_a_job_inherits_the_workflows_write_token(wf: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _write(wf, "release.yml", SPLIT.replace("  contents: read\n", "  contents: write\n"))
    assert gate.main() == 1
    assert "job `build` can write contents and runs `pip install`" in capsys.readouterr().out


def test_a_write_at_the_top_fails_even_when_every_job_opts_down(
    wf: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # #1771: a job that opts down is safe, but the next job added to the file inherits the write.
    _write(wf, "release.yml", SPLIT.replace("  contents: read\n", "  contents: write\n").replace(
        "    runs-on: ubuntu-latest\n", "    runs-on: ubuntu-latest\n    permissions:\n      contents: read\n"))
    assert gate.main() == 1
    out = capsys.readouterr().out
    assert "release.yml: the workflow's own `permissions:` grant `contents: write` to every job" in out
    assert "job `build` can write" not in out


@pytest.mark.parametrize("top", ["permissions: write-all\n", "permissions:\n  contents: read\n  issues: write\n"])
def test_any_write_at_the_top_fails(wf: Path, capsys: pytest.CaptureFixture[str], top: str) -> None:
    _write(wf, "release.yml", SPLIT.replace("permissions:\n  contents: read\n", top, 1))
    assert gate.main() == 1
    assert "release.yml: the workflow's own `permissions:` grant" in capsys.readouterr().out


@pytest.mark.parametrize("line", [
    "pip install uv==0.11.17",
    "pip install -r .github/requirements/uv.txt",
    "pip3 install git-cliff==2.10.1",
])
def test_a_pip_install_without_hashes_fails(wf: Path, capsys: pytest.CaptureFixture[str], line: str) -> None:
    _write(wf, "release.yml", SPLIT.replace("pip install --require-hashes -r .github/requirements/uv.txt", line))
    assert gate.main() == 1
    assert f"release.yml: `run: {line}` installs without `--require-hashes`" in capsys.readouterr().out


def test_the_hash_file_pins_uv_once(wf: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _write(wf, "release.yml", SPLIT)
    (wf / "uv.txt").write_text("# no uv here\n", encoding="utf-8")
    assert gate.main() == 1
    assert "uv.txt pins uv 0 times" in capsys.readouterr().out


def test_write_all_counts_as_write(wf: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _write(wf, "release.yml", SPLIT.replace("    permissions:\n      contents: write\n", "    permissions: write-all\n").replace(
        "      - uses: softprops/action-gh-release@abc\n", "      - run: pip install twine\n"))
    assert gate.main() == 1
    assert "job `publish` can write everything and runs `pip install`" in capsys.readouterr().out


@pytest.mark.parametrize("scope", ["issues", "pull-requests", "actions", "checks", "statuses", "packages"])
def test_every_write_scope_counts(wf: Path, capsys: pytest.CaptureFixture[str], scope: str) -> None:
    # #1594: four scopes were read, and `issues: write` beside a `pip install` passed.
    _write(wf, "release.yml", SPLIT.replace("  contents: read\n", f"  {scope}: write\n"))
    assert gate.main() == 1
    assert f"job `build` can write {scope} and runs `pip install`" in capsys.readouterr().out


def test_a_yaml_workflow_is_read(wf: Path, capsys: pytest.CaptureFixture[str]) -> None:
    # GitHub runs `.yaml` as well as `.yml`, and this gate read only the second (#1594).
    _write(wf, "release.yml", SPLIT)
    _write(wf, "other.yaml", SPLIT.replace("  contents: read\n", "  contents: write\n"))
    assert gate.main() == 1
    assert "other.yaml: job `build` can write contents" in capsys.readouterr().out


def test_no_permissions_anywhere_counts_as_write(wf: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _write(wf, "release.yml", SPLIT.replace("permissions:\n  contents: read\n", ""))
    assert gate.main() == 1
    out = capsys.readouterr().out
    assert "job `build` can write contents" in out
    assert "job `publish`" not in out


def test_the_signing_identity_counts_as_write(wf: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _write(wf, "release.yml", SPLIT.replace("      contents: write\n", "      id-token: write\n").replace(
        "      - uses: softprops/action-gh-release@abc\n", "      - run: npx --yes something\n"))
    assert gate.main() == 1
    assert "job `publish`" in capsys.readouterr().out


def test_a_file_with_no_jobs_fails_closed(wf: Path) -> None:
    _write(wf, "odd.yml", "name: odd\non: push\n")
    assert gate.main() == 1


ARTEFACTS = """\
name: release
permissions:
  contents: read
jobs:
  bundle:
    runs-on: ubuntu-latest
    steps:
      - name: Upload the bundle
        uses: actions/upload-artifact@abc # v7
        with:
          name: frontend-bundle
          path: dist/
  verify:
    needs: bundle
    runs-on: ubuntu-latest
    steps:
      - name: Download the bundle
        uses: actions/download-artifact@def # v8
        with:
          name: "frontend-bundle"
          path: artefact
  publish:
    needs: [verify]
    permissions:
      contents: write
    steps:
      - uses: actions/download-artifact@def
        with:
          name: frontend-bundle
"""

# The download #1432 removed from release.yml: in the job that builds the bundle, before its upload.
OWN_DOWNLOAD_FIRST = (
    "      - uses: actions/download-artifact@def\n"
    "        with:\n"
    "          name: frontend-bundle\n"
    "      - name: Upload the bundle\n"
)


def test_a_download_after_its_upload_passes(wf: Path) -> None:
    # `publish` waits for `bundle` through `verify`, and that counts.
    _write(wf, "release.yml", ARTEFACTS)
    assert gate.main() == 0


def test_a_download_before_its_own_upload_fails(wf: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _write(wf, "release.yml", ARTEFACTS.replace("      - name: Upload the bundle\n", OWN_DOWNLOAD_FIRST))
    assert gate.main() == 1
    out = capsys.readouterr().out
    assert "release.yml: job `bundle` downloads `frontend-bundle` before it is uploaded" in out
    assert "job `verify`" not in out


def test_a_job_that_does_not_wait_for_the_upload_fails(wf: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _write(wf, "release.yml", ARTEFACTS.replace("    needs: bundle\n", ""))
    assert gate.main() == 1
    out = capsys.readouterr().out
    assert "job `verify` downloads `frontend-bundle` before it is uploaded" in out
    assert "job `publish` downloads `frontend-bundle` before it is uploaded" in out


@pytest.mark.parametrize("needs", [
    "    needs:\n      - bundle\n",
    "    needs:\n    - bundle\n",
    # A trailing comment is not part of the job's name.
    "    needs: [bundle] # the job that uploads it\n",
    "    needs:\n      - bundle # the job that uploads it\n",
])
def test_every_spelling_of_needs_is_read(wf: Path, needs: str) -> None:
    _write(wf, "release.yml", ARTEFACTS.replace("    needs: bundle\n", needs))
    assert gate.main() == 0


@pytest.mark.parametrize("download", ["pattern: frontend-*", "name: frontend-bundle\n          run-id: 123"])
def test_a_download_of_nothing_this_run_uploads_is_not_read(wf: Path, download: str) -> None:
    _write(wf, "ci.yml", f"""\
name: ci
permissions:
  contents: read
jobs:
  report:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/download-artifact@def
        with:
          {download}
""")
    assert gate.main() == 0


def test_the_tree_passes() -> None:
    assert gate.main() == 0


# ── A matrix job uploads one artefact per value (#2085) ─────────────────────────────────────────
# release.yml builds the frontend once per architecture: the upload's name carries the matrix value,
# and a later job downloads each by its plain name. Read as the template alone, the upload matched
# no download, so the check would have refused the workflow, or pushed it to `pattern:`, which this
# check cannot read at all.

MATRIX = """\
name: release
permissions:
  contents: read
jobs:
  bundle:
    strategy:
      matrix:
        include:
          - arch: x64
            runner: ubuntu-24.04
          - arch: arm64
            runner: ubuntu-24.04-arm
    runs-on: ${{ matrix.runner }}
    steps:
      - uses: actions/upload-artifact@abc
        with:
          name: frontend-bundle-${{ matrix.arch }}
  verify:
    needs: bundle
    strategy:
      matrix:
        arch: [x64, arm64]
    runs-on: ubuntu-latest
    steps:
      - uses: actions/download-artifact@def
        with:
          name: frontend-bundle-${{ matrix.arch }}
  publish:
    needs: [verify]
    permissions:
      contents: write
    steps:
      - uses: actions/download-artifact@def
        with:
          name: frontend-bundle-x64
      - uses: actions/download-artifact@def
        with:
          name: frontend-bundle-arm64
"""


def test_a_matrix_upload_counts_once_for_each_value_of_its_matrix(wf: Path) -> None:
    _write(wf, "release.yml", MATRIX)
    assert gate.main() == 0


def test_a_download_of_a_value_the_matrix_does_not_have_fails(wf: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _write(wf, "release.yml", MATRIX.replace("name: frontend-bundle-arm64", "name: frontend-bundle-riscv64"))
    assert gate.main() == 1
    assert "job `publish` downloads `frontend-bundle-riscv64` before it is uploaded" in capsys.readouterr().out
