"""A release attaches no notes file, and the publication check reads what a release publishes (#1990).

`release.yml` wrote `release-notes-full.md` with git-cliff and attached it to the release. The first
tag's held the whole history: old commit messages, trailers with internal host names, paths that are
not in the tree. No check read a release's files: `check_public_tree.py` reads the tree and a commit
range. The capped body is now all the notes a release carries, the publication check reads the body
and every attached file (the bundle's files inside its tarball too) before the publishing job may
run, and a manual dry run on a test tag runs every job but that one.

The planted strings are assembled, never written out: this file is scanned by the same checker.
"""

from __future__ import annotations

import importlib.util
import io
import re
import sys
import tarfile
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
RELEASE = REPO_ROOT / ".github" / "workflows" / "release.yml"


def _load_module(name: str, path: Path):
    """Import a repo-level script by path, registered in sys.modules before exec (@dataclass needs it)."""
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


GUARD = _load_module("check_public_tree", REPO_ROOT / "scripts" / "check_public_tree.py")
PRIVATE_POINTER = "pri" + "vate/notes/plan.md"  # an R1 finding once joined
SYNTHETIC = "zz-test-only-host-51aa"  # an R2 name for the wordlist these tests write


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


def _block(text: str, key: str) -> list[str]:
    """The entries of the `key: |` block scalar in `text`, one per line."""
    after = text.split(f"{key}: |\n", 1)[1].splitlines()
    indent = len(after[0]) - len(after[0].lstrip())
    entries: list[str] = []
    for line in after:
        if line.strip() and len(line) - len(line.lstrip()) < indent:
            break
        entries.append(line.strip())
    return [entry for entry in entries if entry]


def _attached() -> list[str]:
    """What the publishing job attaches, the workflow's list of release files expanded."""
    files = _job("publish").split("files: ", 1)[1].split("\n", 1)[0].strip()
    assert files == "${{ env.RELEASE_ASSETS }}", "publish attaches the one list the check reads"
    return _block(_workflow().split("\njobs:\n", 1)[0], "RELEASE_ASSETS")


# ── The release attaches no notes file ─────────────────────────────────────────────────────────


def test_the_release_attaches_no_notes_file() -> None:
    attached = _attached()
    assert attached, "the release attaches its SBOMs and the bundle"
    assert not [name for name in attached if "notes" in name]
    handed = _job("sbom").split("name: release-files", 1)[1].split("retention-days:", 1)[0]
    assert "release-notes.md" in handed.split()  # the body, which becomes the release text
    assert "release-notes-full.md" not in _workflow()


def test_git_cliff_writes_its_notes_outside_the_workspace() -> None:
    # What the cap script cuts never lands where an upload or an attach could pick it up.
    text = _workflow()
    assert 'git-cliff --current --strip header -o "$RUNNER_TEMP/release-notes-generated.md"' in text
    assert ('python3 scripts/cap_release_notes.py "$RUNNER_TEMP/release-notes-generated.md" '
            'release-notes.md "docs/releases/${RELEASE_TAG}.md"') in text


# ── The publication check reads what the release publishes ────────────────────────────────────


def test_the_publication_check_reads_the_body_and_every_attached_file_before_publish() -> None:
    sbom = _job("sbom")
    check = "python3 scripts/check_public_tree.py --release-files release-notes.md $RELEASE_ASSETS"
    assert check in sbom
    # It reads the bundle where publish finds it, after it was downloaded, and before the hand-over.
    download = sbom.index("name: frontend-bundle")
    assert "path: dist-artefacts" in sbom[download:download + 120]
    assert download < sbom.index(check) < sbom.index("name: Hand the files to the publishing job")
    # The wordlist comes from the secret, so R2 reads internal names here as it does in CI.
    assert "secrets.PUBLIC_TREE_WORDLIST" in sbom
    needs = _job("publish").split("needs:", 1)[1].split("\n", 1)[0]
    assert "sbom" in needs


def _tarball(path: Path, members: dict[str, bytes]) -> Path:
    with tarfile.open(path, "w:gz") as tar:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return path


def _token_re():
    return re.compile(rf"\b{re.escape(SYNTHETIC)}\b", re.IGNORECASE)


def test_a_leak_in_the_body_or_inside_the_bundle_is_found(tmp_path: Path) -> None:
    body = tmp_path / "release-notes.md"
    body.write_text(f"- import: one change\n\nCo-authored-by: x <x@{SYNTHETIC}>\n", encoding="utf-8")
    bundle = _tarball(tmp_path / "balance-frontend-9.9.9.tar.gz", {
        "standalone/server.mjs": b"// clean\n",
        "standalone/chunk.js": f'const a = "see {PRIVATE_POINTER}";\n'.encode(),
        "standalone/data/left.db": GUARD.SQLITE_MAGIC + b"\x00" * 64,
        "standalone/logo.png": b"\x89PNG\x00" + PRIVATE_POINTER.encode(),
    })
    findings, read = GUARD.scan_release_files([body, bundle], _token_re())
    found = {(f.path, f.line_no, f.rule_id) for f in findings}
    assert found == {
        (str(body), 3, "internal_token"),
        (f"{bundle}!standalone/chunk.js", 1, "private_path"),
        (f"{bundle}!standalone/data/left.db", 0, "release_database"),
    }
    assert read == 4  # the body and the three files inside the bundle that are not an image


def test_clean_release_files_pass_and_say_how_many_were_read(tmp_path: Path) -> None:
    body = tmp_path / "release-notes.md"
    body.write_text("## What's changed\n\n- import: one change\n", encoding="utf-8")
    sbom = tmp_path / "sbom-backend.cdx.json"
    sbom.write_text('{"bomFormat": "CycloneDX", "components": []}\n', encoding="utf-8")
    bundle = _tarball(tmp_path / "balance-frontend-9.9.9.tar.gz", {"standalone/server.mjs": b"// clean\n"})
    assert GUARD.scan_release_files([body, sbom, bundle], _token_re()) == ([], 3)


def test_a_release_file_that_does_not_exist_is_a_finding(tmp_path: Path) -> None:
    # A glob that matched nothing reaches the checker as itself: it must never read as clean.
    missing = tmp_path / "dist-artefacts" / "balance-frontend-*.tar.gz"
    findings, read = GUARD.scan_release_files([missing])
    assert [(f.path, f.rule_id) for f in findings] == [(str(missing), "release_file_missing")]
    assert read == 0


def test_the_checker_exits_1_on_a_leak_in_a_release_file_and_0_without_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    wordlist = tmp_path / "wordlist.txt"
    wordlist.write_text(f"{SYNTHETIC}\n", encoding="utf-8")
    body = tmp_path / "release-notes.md"
    body.write_text(f"- one change on {SYNTHETIC}\n", encoding="utf-8")
    monkeypatch.setenv(GUARD.WORDLIST_ENV, str(wordlist))
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.setattr(sys, "argv", ["check_public_tree.py", "--release-files", str(body)])

    assert GUARD.main() == 1
    out = capsys.readouterr().out
    assert f"{body}:1 [internal_token]" in out
    assert "the release is not safe to publish" in out

    body.write_text("- one change\n", encoding="utf-8")
    assert GUARD.main() == 0
    assert "1 release file(s) read" in capsys.readouterr().out


def test_release_files_with_no_text_to_read_are_not_clean(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    image = tmp_path / "logo.png"
    image.write_bytes(b"\x89PNG\x00")
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.setattr(sys, "argv", ["check_public_tree.py", "--release-files", str(image)])
    assert GUARD.main() == 1
    assert "nothing was checked" in capsys.readouterr().out


# ── The dry run: every job but publish, on a test tag that is never pushed ─────────────────────


def test_a_manual_dry_run_runs_every_job_but_publish() -> None:
    head = _workflow().split("\njobs:\n", 1)[0]
    dispatch = head.split("workflow_dispatch:", 1)[1].split("\npermissions:", 1)[0]
    assert "tag:" in dispatch and "required: true" in dispatch
    assert "RELEASE_TAG: ${{ inputs.tag || github.ref_name }}" in head
    assert "if: github.event_name == 'push'" in _job("publish").split("steps:", 1)[0]
    for job in ("bundle", "verify-bundle", "sbom"):
        assert "if:" not in _job(job).split("steps:", 1)[0], f"{job} runs in the dry run too"
        # On a dry run the ref is a branch: the version and the notes come from the test tag.
        assert "GITHUB_REF_NAME" not in _job(job)


@pytest.mark.parametrize("job", ["bundle", "sbom"])
def test_the_version_comes_from_the_tag_being_released(job: str) -> None:
    assert 'echo "version=${RELEASE_TAG#v}" >> "$GITHUB_OUTPUT"' in _job(job)


def test_the_dry_runs_test_tag_is_made_on_the_runner_and_never_pushed() -> None:
    sbom = _job("sbom")
    step = sbom.split("name: The dry run's test tag", 1)[1].split("- name:", 1)[0]
    assert "if: github.event_name == 'workflow_dispatch'" in step
    assert 'run: git tag "$RELEASE_TAG"' in step
    assert sbom.index("name: The dry run's test tag") < sbom.index("git-cliff --current")
    assert "git push" not in _workflow()
    # Its token can only read: the workflow's default, and no permissions of its own.
    assert "permissions:" not in sbom.split("steps:", 1)[0]
