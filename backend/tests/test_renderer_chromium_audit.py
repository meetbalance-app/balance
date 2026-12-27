"""The dependency audit names the PDF renderer's Chromium and holds it to the fix time (#2097).

ASVS V15.2.1. The renderer drives the Chromium that Playwright's npm package downloads, and no audit
read it: osv-scanner and npm audit judge `playwright-core` the package, and no advisory database
lists a Chromium build. `scripts/check_renderer_chromium.py` reads the build out of the package the
frontend's lockfile pins, prints it, and fails once a newer `playwright-core` has been out longer
than the fix time `docs/rules/security.md` sets for a critical or high flaw. Nothing is fetched
here: each test hands it the tarball and the registry's release dates.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import sys
import tarfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))

import check_renderer_chromium as audit  # noqa: E402 — the scripts directory is put on the path first

NOW = datetime(2026, 10, 6, 12, 0, tzinfo=UTC)
TARBALL_URL = "https://registry.npmjs.org/playwright-core/-/playwright-core-1.63.0.tgz"
BROWSERS = [
    {"name": "chromium", "revision": "1243", "browserVersion": "153.0.8010.12"},
    {"name": "firefox", "revision": "1543", "browserVersion": "155.0"},
]


def _tarball(browsers: list[dict[str, str]]) -> bytes:
    data = json.dumps({"browsers": browsers}).encode()
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as tar:
        info = tarfile.TarInfo("package/browsers.json")
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))
    return out.getvalue()


def _registry(released: dict[str, timedelta], *, listed: set[str] | None = None) -> bytes:
    """The package document: each version released `age` before NOW; `listed` are still published."""
    times = {version: (NOW - age).isoformat().replace("+00:00", "Z") for version, age in released.items()}
    versions = released.keys() if listed is None else listed
    return json.dumps(
        {"versions": {v: {} for v in versions}, "time": {"created": "2020-01-01T00:00:00Z", **times}}
    ).encode()


def _run(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    *,
    registry: bytes | None = None,
    pinned: bytes | None = None,
    served: bytes | None = None,
    lock_entry: dict[str, str] | None = None,
    registry_answers: bool = True,
) -> tuple[int, str]:
    """Run the audit on a lockfile that pins `pinned`, with `served` as the tarball the URL answers."""
    pinned = _tarball(BROWSERS) if pinned is None else pinned
    entry = lock_entry if lock_entry is not None else {
        "version": "1.63.0",
        "resolved": TARBALL_URL,
        "integrity": "sha512-" + base64.b64encode(hashlib.sha512(pinned).digest()).decode(),
    }
    lockfile = tmp_path / "package-lock.json"
    lockfile.write_text(json.dumps({"packages": {"": {}, "node_modules/playwright-core": entry}}))
    monkeypatch.setattr(audit, "LOCKFILE", lockfile)
    answers = {TARBALL_URL: pinned if served is None else served}
    if registry_answers:
        answers[audit.PACKAGE_URL] = registry or _registry({"1.63.0": timedelta(days=32)})

    def fetch(url: str) -> bytes:
        if url not in answers:
            raise OSError(f"no answer for {url}")
        return answers[url]

    code = audit.main(fetch=fetch, now=NOW)
    return code, capsys.readouterr().out


def test_the_audit_names_the_chromium_the_locked_playwright_pins(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out = _run(tmp_path, monkeypatch, capsys)
    assert code == 0, out
    assert "Chromium 153.0.8010.12" in out
    assert "playwright-core 1.63.0" in out


def test_a_newer_release_out_longer_than_the_fix_time_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    registry = _registry({"1.63.0": timedelta(days=70), "1.64.0": timedelta(days=31)})
    code, out = _run(tmp_path, monkeypatch, capsys, registry=registry)
    assert code == 1, out
    assert "playwright-core 1.64.0" in out and "31 days" in out, out
    assert "Chromium 153.0.8010.12" in out


def test_a_newer_release_inside_the_fix_time_passes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    registry = _registry({"1.63.0": timedelta(days=70), "1.64.0": timedelta(days=30)})
    code, out = _run(tmp_path, monkeypatch, capsys, registry=registry)
    assert code == 0, out
    assert "1.64.0" in out, "a newer release inside the fix time is named, not hidden"


def test_the_first_newer_release_starts_the_clock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A release out for a week does not reset the clock a release out for 45 days started."""
    registry = _registry(
        {"1.63.0": timedelta(days=90), "1.64.0": timedelta(days=45), "1.65.0": timedelta(days=7)}
    )
    code, out = _run(tmp_path, monkeypatch, capsys, registry=registry)
    assert code == 1, out
    assert "playwright-core 1.64.0" in out and "45 days" in out, out


def test_pre_releases_older_lines_and_withdrawn_versions_do_not_count(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    released = {
        "1.63.0": timedelta(days=90),
        "1.64.0-alpha-2026-08-01": timedelta(days=60),  # a pre-release
        "1.62.2": timedelta(days=50),  # an older line, patched after 1.63.0
        "1.64.0": timedelta(days=40),  # withdrawn: in the dates, no longer in the versions
    }
    registry = _registry(released, listed={"1.63.0", "1.64.0-alpha-2026-08-01", "1.62.2"})
    code, out = _run(tmp_path, monkeypatch, capsys, registry=registry)
    assert code == 0, out


def test_a_tarball_that_is_not_the_locked_one_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    other = _tarball([{"name": "chromium", "revision": "1", "browserVersion": "1.0.0.0"}])
    code, out = _run(tmp_path, monkeypatch, capsys, served=other)
    assert code == 2, out
    assert "integrity" in out
    assert "1.0.0.0" not in out


def test_a_package_that_names_no_chromium_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out = _run(tmp_path, monkeypatch, capsys, pinned=_tarball(BROWSERS[1:]))
    assert code == 2, out
    assert "names no Chromium" in out


def test_an_audit_that_could_not_reach_the_registry_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out = _run(tmp_path, monkeypatch, capsys, registry_answers=False)
    assert code == 2, out
    assert "could not" in out


def test_a_lockfile_that_pins_no_playwright_core_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out = _run(tmp_path, monkeypatch, capsys, lock_entry={})
    assert code == 2, out


def test_a_tarball_from_anywhere_but_the_registry_is_not_fetched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    entry = {"version": "1.63.0", "resolved": "https://example.com/playwright-core.tgz", "integrity": "sha512-x"}
    code, out = _run(tmp_path, monkeypatch, capsys, lock_entry=entry)
    assert code == 2, out
    assert "not the registry" in out, out
    with pytest.raises(audit.CouldNotRun):
        audit._fetch("http://registry.npmjs.org/playwright-core")


def test_the_real_lockfile_pins_playwright_core_from_the_registry() -> None:
    version, url, integrity = audit.locked(audit.LOCKFILE)
    assert url == f"https://registry.npmjs.org/playwright-core/-/playwright-core-{version}.tgz"
    assert integrity.startswith("sha512-")


def test_the_dependency_audit_runs_it_every_week() -> None:
    # Weekly and by hand since 6 November 2026 (the owner), no longer on every pull request.
    workflow = yaml.safe_load((REPO / ".github" / "workflows" / "dependency-audit.yml").read_text())
    events = workflow.get("on", workflow.get(True))
    assert "schedule" in events and "workflow_dispatch" in events
    steps = [
        step
        for job in workflow["jobs"].values()
        for step in job["steps"]
        if step.get("run", "").strip() == "python3 scripts/check_renderer_chromium.py"
    ]
    assert len(steps) == 1, "no dependency-audit step runs the renderer's Chromium audit"
    assert not steps[0].get("continue-on-error"), "a step that cannot fail is no audit"
