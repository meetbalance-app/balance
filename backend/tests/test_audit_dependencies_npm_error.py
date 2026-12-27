"""The npm audit gate fails on a HIGH or CRITICAL advisory, and on anything that is not a count (#1379).

`scripts/audit_dependencies.sh` judges one `npm audit --omit=dev --json` on its counts. A registry
failure does not come back as "no JSON": npm prints JSON of its own, `{"error": {...}}`, which
parses — and with no `metadata.vulnerabilities` in it the counts read as `{}`, criticals as 0, and
the gate printed a pass for an audit that never ran. Measured here through the real script with a
stand-in `npm` on PATH that answers each shape, on the landing leg (`--only landing`: the npm block
alone — no pip-audit, no network).

The threshold was CRITICAL only while known high advisories sat in the Next.js tree. Both
production trees audited at zero on 25 September 2026, and a high now blocks too: the owner's
decision of 24 September 2026, production dependencies only.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "audit_dependencies.sh"

CLEAN = (
    '{"metadata": {"vulnerabilities": '
    '{"info": 0, "low": 0, "moderate": 0, "high": 0, "critical": 0, "total": 0}}}'
)
REGISTRY_ERROR = (
    '{"error": {"code": "ENOTFOUND", "summary": "request to '
    'https://registry.npmjs.org/-/npm/v1/security/advisories/bulk failed", "detail": ""}}'
)


def _audit_with_npm_answering(tmp_path: Path, answer: str) -> subprocess.CompletedProcess[str]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    answer_file = tmp_path / "answer.json"
    answer_file.write_text(answer, encoding="utf-8")
    npm = bin_dir / "npm"
    # npm exits non-zero on a registry failure AND on found vulnerabilities; the script reads the
    # JSON either way, so the stand-in exits 1 for every answer.
    npm.write_text(f'#!/bin/sh\ncat "{answer_file}"\nexit 1\n', encoding="utf-8")
    npm.chmod(0o755)
    env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}"}
    return subprocess.run(
        ["bash", str(SCRIPT), "--only", "landing"],
        capture_output=True, text=True, env=env, timeout=60, check=False,
    )


def test_an_npm_error_answer_is_not_a_pass(tmp_path: Path) -> None:
    result = _audit_with_npm_answering(tmp_path, REGISTRY_ERROR)
    assert result.returncode == 1, result.stdout
    assert "did not run" in result.stdout
    assert "no high or critical vulnerabilities" not in result.stdout


def test_a_clean_count_still_passes(tmp_path: Path) -> None:
    result = _audit_with_npm_answering(tmp_path, CLEAN)
    assert result.returncode == 0, result.stdout
    assert "no high or critical vulnerabilities in landing production deps" in result.stdout


def test_a_critical_still_fails(tmp_path: Path) -> None:
    critical = CLEAN.replace('"critical": 0, "total": 0', '"critical": 1, "total": 1')
    result = _audit_with_npm_answering(tmp_path, critical)
    assert result.returncode == 1, result.stdout
    assert "CRITICAL vulnerabilities" in result.stdout


def test_a_high_now_fails(tmp_path: Path) -> None:
    high = CLEAN.replace('"high": 0', '"high": 1').replace('"total": 0', '"total": 1')
    result = _audit_with_npm_answering(tmp_path, high)
    assert result.returncode == 1, result.stdout
    assert "HIGH or CRITICAL vulnerabilities" in result.stdout


def test_a_moderate_still_passes(tmp_path: Path) -> None:
    moderate = CLEAN.replace('"moderate": 0', '"moderate": 2').replace('"total": 0', '"total": 2')
    result = _audit_with_npm_answering(tmp_path, moderate)
    assert result.returncode == 0, result.stdout


def test_counts_without_numbers_are_not_a_pass(tmp_path: Path) -> None:
    """`{"vulnerabilities": {}}` parses, and every severity missing from it read as zero: a pass."""
    result = _audit_with_npm_answering(tmp_path, '{"metadata": {"vulnerabilities": {}}}')
    assert result.returncode == 1, result.stdout
    assert "did not run" in result.stdout


def test_output_that_is_not_json_is_not_a_pass(tmp_path: Path) -> None:
    result = _audit_with_npm_answering(tmp_path, "npm ERR! code ECONNRESET")
    assert result.returncode == 1, result.stdout
    assert "did not run" in result.stdout
