"""The fast test mode's plans (`scripts/run_changed_tests.py`, the Stop hook's command).

The selection itself is `backend_test_select.py`'s and is measured in
`test_backend_test_select.py`. What is measured here is what the runner does with an answer: a
FULL or a failed selection runs the whole suite and says why, a list runs that list with the
workers sized to it, a frontend change outside what `vitest related` can see runs the whole
frontend suite. The danger is the same one-sided one: a plan that runs too little is a silent skip.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))

import backend_test_select as sel  # noqa: E402 — the scripts directory is put on the path first
import run_changed_tests as run  # noqa: E402 — the scripts directory is put on the path first

# -- backend --------------------------------------------------------------------------------------


@pytest.mark.parametrize(("n", "cores", "want"), [
    (1, 20, 0), (2, 20, 0), (3, 20, 2), (8, 20, 2), (9, 20, 3), (40, 20, 10), (400, 20, 20),
    (400, 1, 2),
])
def test_workers_follow_the_selection(n: int, cores: int, want: int) -> None:
    assert run.workers(n, cores) == want


@pytest.mark.parametrize("answer", [
    None,
    sel.Answer(True, "backend/app/core/config.py is on the always-full list", ("tests/test_a.py",)),
])
def test_full_or_no_answer_runs_the_whole_suite_and_says_why(answer: sel.Answer | None) -> None:
    line, args = run.backend_plan(["backend/app/core/config.py"], answer)
    assert args == ["-q"]
    assert line.startswith("backend: FULL: ")
    if answer is not None:
        assert answer.reason in line


def test_an_unreadable_diff_runs_the_whole_suite() -> None:
    line, args = run.backend_plan(None, sel.Answer(True, "the diff could not be read", ()))
    assert args == ["-q"]
    assert "could not be read" in line


def test_a_list_runs_that_list_first_failures_first() -> None:
    files = tuple(f"tests/test_{i}.py" for i in range(9))
    line, args = run.backend_plan(["backend/app/services/x.py"],
                                  sel.Answer(False, "9 of 1286 test files reach the change", files))
    assert args is not None
    assert args[:4] == ["-q", "--ff", "-n", str(run.workers(9))]
    assert tuple(args[4:]) == files
    assert "9 of 1286" in line
    assert "--cov" not in " ".join(args)


def test_one_file_runs_in_process() -> None:
    _, args = run.backend_plan(["backend/tests/test_a.py"],
                               sel.Answer(False, "1 of 1286", ("tests/test_a.py",)))
    assert args == ["-q", "--ff", "-n", "0", "tests/test_a.py"]


def test_no_reach_and_no_diff_run_nothing_but_say_so() -> None:
    line, args = run.backend_plan(["backend/scripts/x.py"], sel.Answer(False, "0 of 1286", ()))
    assert args is None
    assert "none runs" in line
    line, args = run.backend_plan([], None)
    assert args is None
    assert "nothing differs" in line


def test_a_selection_that_raises_runs_the_whole_suite(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def boom(base: str = "HEAD") -> list[str]:
        raise RuntimeError("no git")

    monkeypatch.setattr(sel, "worktree_base", lambda: "HEAD")
    monkeypatch.setattr(sel, "worktree_changes", boom)
    assert run.run_backend(dry_run=True) == 0
    assert "backend: FULL: the selection failed (RuntimeError: no git)" in capsys.readouterr().out


@pytest.mark.parametrize("code", [0, 99])
def test_a_selection_that_exits_runs_the_whole_suite(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], code: int
) -> None:
    # SystemExit is no Exception: a `sys.exit` inside the selection must still be a selection that
    # could not be made, not a green exit, nor a 99 that reads as a missing tool.
    def leave() -> str:
        raise SystemExit(code)

    monkeypatch.setattr(sel, "worktree_base", leave)
    monkeypatch.setattr(sel, "worktree_files", lambda: [])
    assert run.run_backend(dry_run=True) == 0
    assert run.run_frontend(dry_run=True) == 0
    out = capsys.readouterr().out
    assert f"backend: FULL: the selection failed (SystemExit: {code})" in out
    assert f"frontend: FULL: the selection failed (SystemExit: {code})" in out


# -- frontend -------------------------------------------------------------------------------------


@pytest.mark.parametrize(("changed", "why"), [
    (None, "could not be read"),
    (["frontend/vite.config.ts"], "vite.config.ts is no module"),
    (["frontend/package.json"], "package.json is no module"),
    (["frontend/src/test/setup.ts"], "src/test/setup.ts is no module"),
    (["frontend/src/assets/logo.svg"], "logo.svg is no module"),
    (["frontend/src/does_not_exist_anywhere.ts"], "was deleted"),
])
def test_a_frontend_change_vitest_cannot_relate_runs_the_whole_suite(
    changed: list[str] | None, why: str
) -> None:
    line, args = run.frontend_plan(changed, [])
    assert args == ["run"]
    assert line.startswith("frontend: FULL: ")
    assert why in line


def test_no_frontend_path_runs_nothing() -> None:
    line, args = run.frontend_plan(["backend/app/main.py", "docs/x.md"], [])
    assert args is None
    assert "nothing under frontend/" in line


def test_a_source_change_runs_related_plus_every_test_that_reads_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src = tmp_path / "frontend/src"
    src.mkdir(parents=True)
    (src / "page.tsx").write_text("export const x = 1\n")
    (src / "reader.test.ts").write_text("import { readFileSync } from 'node:fs'\n")
    (src / "plain.test.ts").write_text("import { x } from './page'\n")
    monkeypatch.setattr(run, "ROOT", tmp_path)
    line, args = run.frontend_plan(["frontend/src/page.tsx"],
                                   ["src/reader.test.ts", "src/plain.test.ts"])
    assert args == ["related", "--run", "--passWithNoTests", "src/page.tsx", "src/reader.test.ts"]
    assert "1 changed file(s)" in line
    assert "1 test files that read files" in line


def test_a_reader_outside_src_runs_too(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # `scripts/i18n-spelling.test.mjs` reads the messages as text: a change to `nl.json` must run it.
    (tmp_path / "frontend/src/messages").mkdir(parents=True)
    (tmp_path / "frontend/src/messages/nl.json").write_text("{}\n")
    (tmp_path / "frontend/scripts").mkdir(parents=True)
    (tmp_path / "frontend/scripts/spelling.test.mjs").write_text("import { readFileSync } from 'node:fs'\n")
    monkeypatch.setattr(run, "ROOT", tmp_path)
    _, args = run.frontend_plan(["frontend/src/messages/nl.json"], ["scripts/spelling.test.mjs"])
    assert args == ["related", "--run", "--passWithNoTests", "scripts/spelling.test.mjs",
                    "src/messages/nl.json"]


@pytest.mark.parametrize(("path", "is_test"), [
    ("frontend/src/a.test.ts", True), ("frontend/src/a.spec.tsx", True),
    ("frontend/scripts/a.test.mjs", True), ("frontend/lib/a.test.cjs", True),
    ("frontend/src/a.ts", False), ("frontend/src/test/setup.ts", False),
])
def test_vitests_own_include_is_the_test_pattern(path: str, is_test: bool) -> None:
    assert bool(run.FRONTEND_TEST.search(path)) is is_test


def test_the_browser_suites_are_not_vitests(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[list[str]] = []
    monkeypatch.setattr(sel, "worktree_files", lambda: [
        "frontend/src/a.test.ts", "frontend/scripts/b.test.mjs", "frontend/e2e/c.spec.ts",
        "frontend/e2e-tls/d.spec.ts", "frontend/.next/e.test.js", "backend/tests/test_x.py"])
    monkeypatch.setattr(sel, "worktree_base", lambda: "HEAD")
    monkeypatch.setattr(sel, "worktree_changes", lambda base: [])
    monkeypatch.setattr(run, "frontend_plan",
                        lambda changed, tests: (seen.append(tests), ("frontend: x", None))[1])
    assert run.run_frontend(dry_run=True) == 0
    assert seen == [["src/a.test.ts", "scripts/b.test.mjs"]]


@pytest.mark.parametrize("text", [
    "readFileSync(p)", "await readFile(p)", "readdirSync(d)", "existsSync(p)",
    "import.meta.glob('./*.tsx')", "import fs from 'fs'", "from \"fs/promises\"", "from 'node:fs'",
])
def test_every_way_a_test_reads_a_file_counts(text: str) -> None:
    assert run.READS_FILES.search(text)


def test_the_real_frontend_has_readers_the_module_graph_cannot_see() -> None:
    tests = [p[len("frontend/"):] for p in sel.worktree_files()
             if p.startswith("frontend/src/") and run.FRONTEND_TEST.search(p)]
    if not tests:
        pytest.skip("no frontend in this checkout")
    readers = [t for t in tests if run.READS_FILES.search(run._read(REPO / "frontend" / t))]
    assert readers, "no frontend test reads a file: the reader rule would never be exercised"


# -- the command ----------------------------------------------------------------------------------


def test_an_unknown_flag_is_refused(capsys: pytest.CaptureFixture[str]) -> None:
    assert run.main(["run_changed_tests.py", "--all"]) == 2
    assert "usage:" in capsys.readouterr().err


def test_no_part_named_runs_both_and_the_first_failure_wins(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    monkeypatch.setattr(run, "run_backend", lambda dry: calls.append(f"b{dry}") or 0)
    monkeypatch.setattr(run, "run_frontend", lambda dry: calls.append(f"f{dry}") or 1)
    assert run.main(["x", "--dry-run"]) == 1
    assert calls == ["bTrue", "fTrue"]
    calls.clear()
    assert run.main(["x", "--backend"]) == 0
    assert calls == ["bFalse"]


def test_no_full_names_a_full_part_and_runs_nothing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # `make dev-check`: a FULL part prints its reason and that it did not run; nothing starts.
    def no_run(*a: object, **k: object) -> None:
        raise AssertionError("a suite started")

    monkeypatch.setattr(run, "NO_FULL", True)
    monkeypatch.setattr(run.subprocess, "run", no_run)
    monkeypatch.setattr(run, "_frontend_selection", lambda: ("frontend: FULL: x", ["run"]))
    monkeypatch.setattr(sel, "worktree_base", lambda: "HEAD")
    monkeypatch.setattr(sel, "worktree_changes", lambda base: ["install.sh"])
    monkeypatch.setattr(sel, "select_worktree", lambda base, changed: sel.Answer(True, "why", ()))
    assert run.run_backend(dry_run=False) == 0
    assert run.run_frontend(dry_run=False) == 0
    out = capsys.readouterr().out
    assert "backend: FULL: why" in out and "backend: NOT RUN (--no-full)" in out
    assert "frontend: NOT RUN (--no-full)" in out


def test_no_full_is_off_unless_asked(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(run, "run_backend", lambda dry: 0)
    monkeypatch.setattr(run, "run_frontend", lambda dry: 0)
    run.main(["x", "--no-full"])
    assert run.NO_FULL
    run.main(["x"])
    assert not run.NO_FULL


def test_a_missing_vitest_is_the_tooling_case(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(run, "ROOT", tmp_path)
    monkeypatch.setattr(run, "frontend_plan", lambda changed, tests: ("frontend: FULL: x", ["run"]))
    assert run.run_frontend(dry_run=False) == run.TOOLING


def test_a_missing_uv_is_the_tooling_case(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sel, "worktree_base", lambda: "HEAD")
    monkeypatch.setattr(sel, "worktree_changes", lambda base: ["backend/app/core/config.py"])
    monkeypatch.setattr(sel, "select_worktree", lambda base, changed: sel.Answer(True, "x", ()))
    monkeypatch.setenv("PATH", "/nonexistent")
    assert run.run_backend(dry_run=False) == run.TOOLING


def test_the_selection_is_taken_against_the_branchs_base_and_reads_the_diff_once(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    seen: list[tuple[str, object]] = []
    monkeypatch.setattr(sel, "worktree_base", lambda: "abc123")

    def changes(base: str) -> list[str]:
        seen.append(("changes", base))
        return ["backend/tests/test_a.py"]

    def select(base: str, changed: list[str]) -> sel.Answer:
        seen.append(("select", (base, tuple(changed))))
        return sel.Answer(False, "1 of 1286", ("tests/test_a.py",))

    monkeypatch.setattr(sel, "worktree_changes", changes)
    monkeypatch.setattr(sel, "select_worktree", select)
    assert run.run_backend(dry_run=True) == 0
    assert seen == [("changes", "abc123"), ("select", ("abc123", ("backend/tests/test_a.py",)))]
    assert "backend: 1 of 1286; -n 0: tests/test_a.py" in capsys.readouterr().out


@pytest.mark.parametrize(("rc", "want"), [(0, 0), (1, 1), (2, 2), (5, 5), (99, 1)])
def test_a_test_runs_own_99_is_a_failure_not_a_missing_tool(rc: int, want: int) -> None:
    assert run._code(rc) == want


@pytest.mark.parametrize(("codes", "want"), [
    ((0, 0), 0), ((99, 0), 99), ((0, 99), 99), ((99, 1), 1), ((1, 99), 1), ((99, 99), 99), ((2, 1), 2),
])
def test_a_failure_outranks_a_runner_that_could_not_start(
    codes: tuple[int, int], want: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(run, "run_backend", lambda dry: codes[0])
    monkeypatch.setattr(run, "run_frontend", lambda dry: codes[1])
    assert run.main(["x"]) == want


def test_a_red_pytest_exiting_99_is_reported_as_a_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    shim = tmp_path / "uv"
    shim.write_text("#!/bin/sh\nexit 99\n")
    shim.chmod(0o755)
    monkeypatch.setattr(sel, "worktree_base", lambda: "HEAD")
    monkeypatch.setattr(sel, "worktree_changes", lambda base: ["backend/app/core/config.py"])
    monkeypatch.setattr(sel, "select_worktree", lambda base, changed: sel.Answer(True, "x", ()))
    monkeypatch.setenv("PATH", str(tmp_path))
    assert run.run_backend(dry_run=False) == 1


def test_a_selector_that_does_not_load_runs_both_whole_suites(tmp_path: Path) -> None:
    # A syntax error mid-edit in the selector: the runner still loads, and both parts run FULL.
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts/run_changed_tests.py").write_text((REPO / "scripts/run_changed_tests.py").read_text())
    (tmp_path / "scripts/backend_test_select.py").write_text("def broken(:\n")
    proc = subprocess.run([sys.executable, str(tmp_path / "scripts/run_changed_tests.py"), "--dry-run"],
                          capture_output=True, text=True, check=False, timeout=60)
    assert proc.returncode == 0, proc.stderr
    lines = proc.stdout.splitlines()
    assert lines[0].startswith("backend: FULL: the selector did not load (SyntaxError")
    assert lines[1].startswith("frontend: FULL: the selector did not load (SyntaxError")


def test_an_unreadable_test_file_counts_as_a_reader(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "frontend/src").mkdir(parents=True)
    (tmp_path / "frontend/src/page.tsx").write_text("export const x = 1\n")
    monkeypatch.setattr(run, "ROOT", tmp_path)
    _, args = run.frontend_plan(["frontend/src/page.tsx"], ["src/gone.test.ts"])
    assert args is not None and "src/gone.test.ts" in args
