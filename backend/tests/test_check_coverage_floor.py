"""The coverage-floor ratchet reads only live config, and holds each floor near CI's own meter.

The floors were pinned exactly and nothing compared them with a measurement: frontend 25/20/19/25
against a measured 64/59/55/66, backend 71 against 76. The parser also read a threshold inside a
comment, and let two equal duplicates through (#1368). The nearness check that followed compared
the floors with numbers written into the script, and stayed green while CI measured 6 to 9 points
over every floor; the backend meter also lost the lines after a database await (#1593).
"""
from __future__ import annotations

import json
import re
import sys
import tomllib
from collections.abc import Mapping
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import check_coverage_floor as gate  # noqa: E402 — the scripts directory is put on the path first

CI = gate.REPO_ROOT / ".github" / "workflows" / "ci.yml"


def _config(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "vitest.config.mts"
    path.write_text(body, encoding="utf-8")
    return path


LIVE = """
      thresholds: {
        statements: 10,
        branches: 11,
        functions: 12,
        lines: 13,
      },
"""


def test_a_threshold_inside_a_comment_is_not_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    commented = "/*\n  thresholds: {\n    statements: 99,\n  },\n*/\n// lines: 98,\n" + LIVE
    monkeypatch.setattr(gate, "VITEST_CONFIG", _config(tmp_path, commented))
    assert gate._vitest_thresholds() == {"statements": 10, "branches": 11, "functions": 12, "lines": 13}


def test_an_equal_duplicate_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gate, "VITEST_CONFIG", _config(tmp_path, LIVE + "\n        lines: 13,\n"))
    with pytest.raises(ValueError, match="more than once"):
        gate._vitest_thresholds()


def _summary(tmp_path: Path, pct: Mapping[str, object]) -> Path:
    """A vitest json-summary report whose `total` entry carries these four figures."""
    path = tmp_path / "coverage-summary.json"
    path.write_text(json.dumps({"total": {k: {"pct": v} for k, v in pct.items()}}), encoding="utf-8")
    return path


def _over_the_floors(points: int) -> dict[str, int]:
    return {k: floor + points for k, floor in gate.EXPECTED_VITEST_THRESHOLDS.items()}


def test_a_floor_three_points_under_the_ci_meter_fails(capsys: pytest.CaptureFixture[str]) -> None:
    measured = gate.EXPECTED_BACKEND_FAIL_UNDER + 3
    assert gate.main(["--backend-measured", str(measured)]) == 1
    assert "points under this run's measurement" in capsys.readouterr().out


def test_a_floor_within_the_gap_passes() -> None:
    measured = gate.EXPECTED_BACKEND_FAIL_UNDER + gate.MAX_GAP
    assert gate.main(["--backend-measured", str(measured)]) == 0


def test_the_vitest_floors_are_held_against_the_summary(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert gate.main(["--vitest-summary", str(_summary(tmp_path, _over_the_floors(3)))]) == 1
    out = capsys.readouterr().out
    for key in gate.EXPECTED_VITEST_THRESHOLDS:
        assert f"vitest thresholds.{key} " in out, key
    assert gate.main(["--vitest-summary", str(_summary(tmp_path, _over_the_floors(1)))]) == 0


def test_a_summary_without_a_measured_total_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    unknown = dict.fromkeys(gate.EXPECTED_VITEST_THRESHOLDS, "Unknown")
    assert gate.main(["--vitest-summary", str(_summary(tmp_path, unknown))]) == 1
    assert "no measured total" in capsys.readouterr().out
    assert gate.main(["--vitest-summary", str(tmp_path / "absent.json")]) == 1


@pytest.mark.parametrize("figure", ["", "nan", "101"])
def test_a_backend_figure_that_is_not_a_percentage_is_refused(figure: str) -> None:
    with pytest.raises(SystemExit) as exc:
        gate.main(["--backend-measured", figure])
    assert exc.value.code == 2


def test_a_run_without_a_measurement_holds_the_pins_and_says_so(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert gate.main([]) == 0
    assert "NOT MEASURED here" in capsys.readouterr().out


def _frontend_needs(ci: str) -> str:
    m = re.search(r"^  frontend:[ \t]*\n(.*?)(?=^  [\w-]+:[ \t]*$|\Z)", ci, flags=re.M | re.S)
    assert m, "no `frontend` job in ci.yml"
    return re.search(r"^    needs: (.*)$", m.group(1), flags=re.M).group(1)


def test_ci_hands_the_check_the_figure_its_own_run_produced() -> None:
    ci = CI.read_text(encoding="utf-8")
    for job, argument in (("backend", "--backend-measured"), ("frontend-tests", "--vitest-summary")):
        m = re.search(rf"^  {job}:[ \t]*\n(.*?)(?=^  [\w-]+:[ \t]*$|\Z)", ci, flags=re.M | re.S)
        assert m, f"no `{job}` job in ci.yml"
        run = rf"^\s+run: python3 scripts/check_coverage_floor\.py {argument} "
        assert re.search(run, m.group(1), flags=re.M), job
    # The required `frontend` job joins the suite job that holds the figure.
    assert "frontend-tests" in _frontend_needs(ci)


def test_the_backend_meter_follows_the_session_across_a_database_await() -> None:
    config = tomllib.loads(gate.PYPROJECT.read_text(encoding="utf-8"))
    assert "greenlet" in config["tool"]["coverage"]["run"].get("concurrency", [])


def test_the_merged_vitest_run_writes_the_summary_ci_reads() -> None:
    config = gate.VITEST_CONFIG.read_text(encoding="utf-8")
    assert re.search(r'^\s*reporter:\s*\[[^\]]*"json-summary"', config, flags=re.M)


def test_the_real_meters_count_the_pinned_files() -> None:
    assert gate._backend_measured_set() == gate.EXPECTED_BACKEND_MEASURED
    assert gate._vitest_measured_set() == gate.EXPECTED_VITEST_MEASURED


def test_an_omit_in_the_backend_meter_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """#1995: `omit = ["app/services/*", "app/api/*"]` passed with every floor still pinned."""
    pyproject = tmp_path / "pyproject.toml"
    text = gate.PYPROJECT.read_text(encoding="utf-8")
    pyproject.write_text(text.replace("[tool.coverage.run]\n", '[tool.coverage.run]\nomit = ["app/services/*", "app/api/*"]\n'), encoding="utf-8")
    monkeypatch.setattr(gate, "PYPROJECT", pyproject)

    assert gate.main(["--backend-measured", "90.5"]) == 1
    assert "[tool.coverage.run.omit]" in capsys.readouterr().out


def test_a_directory_added_to_the_vitest_exclude_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """#1995: `"src/components/**"` in `coverage.exclude` took the screens off the meter unseen."""
    text = gate.VITEST_CONFIG.read_text(encoding="utf-8")
    assert text.count('"src/test/**",\n') == 1
    monkeypatch.setattr(
        gate, "VITEST_CONFIG", _config(tmp_path, text.replace('"src/test/**",\n', '"src/test/**",\n        "src/components/**",\n'))
    )

    assert gate.main([]) == 1
    assert "vitest coverage.exclude" in capsys.readouterr().out


def test_a_glob_is_not_read_as_a_comment_and_a_comment_is_not_read_as_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    body = (
        "coverage: {\n  // exclude: [\"src/lib/**\"],\n  include: [\"src/**/*.{ts,tsx}\"],\n"
        "  /* include: [\"x\"] */\n  exclude: [...coverageConfigDefaults.exclude, 'src/**/*.d.ts'],\n},\n"
    )
    monkeypatch.setattr(gate, "VITEST_CONFIG", _config(tmp_path, body))

    assert gate._vitest_measured_set() == {
        "include": ["src/**/*.{ts,tsx}"],
        "exclude": ["...coverageConfigDefaults.exclude", "src/**/*.d.ts"],
    }


# ── #2111: the scope set on CI's and the preflight's command lines is pinned too ─────────────────


def _aim(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str, old: str, new: str) -> None:
    """Point the check at a copy of the live file `name` (an attribute of the gate) with one edit."""
    live: Path = getattr(gate, name)
    text = live.read_text(encoding="utf-8")
    assert old in text, f"{old!r} is no longer in {live}"
    copy = tmp_path / live.name
    copy.write_text(text.replace(old, new, 1), encoding="utf-8")
    monkeypatch.setattr(gate, name, copy)


@pytest.mark.parametrize(
    ("name", "old", "new"),
    [
        ("CI_WORKFLOW", "--cov=app ", "--cov=app/core "),
        ("PREFLIGHT", "--cov=app ", "--cov=app/services "),
        ("CI_WORKFLOW", "--cov=app ", "--cov=app --cov=app/core "),
        ("CI_WORKFLOW", "--cov=app ", "--cov app/core "),
        ("CI_WORKFLOW", "--cov=app ", "--cov=app --cov-config=other.toml "),
    ],
)
def test_a_narrower_backend_scope_on_a_command_line_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
    name: str, old: str, new: str,
) -> None:
    _aim(tmp_path, monkeypatch, name, old, new)
    assert gate.main([]) == 1
    assert "--cov" in capsys.readouterr().out


@pytest.mark.parametrize("flag", ["--coverage.include=src/lib/**", "--coverage.exclude=src/components/**"])
def test_a_vitest_scope_override_on_a_command_line_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], flag: str
) -> None:
    _aim(tmp_path, monkeypatch, "CI_WORKFLOW", "--coverage.thresholds.lines=0", f"--coverage.thresholds.lines=0 {flag}")
    assert gate.main([]) == 1
    assert "--coverage." in capsys.readouterr().out


def test_a_command_line_that_no_longer_sets_the_backend_scope_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A renamed flag must not turn the pin into one that reads nothing."""
    _aim(tmp_path, monkeypatch, "PREFLIGHT", "--cov=app ", "")
    assert gate.main([]) == 1
    assert "no --cov" in capsys.readouterr().out


def test_the_real_command_lines_measure_the_pinned_scope() -> None:
    assert gate.main([]) == 0
