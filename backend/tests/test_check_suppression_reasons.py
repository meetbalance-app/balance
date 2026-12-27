"""A suppression says why, and the list of those that do not may only shrink (#1371, #1594)."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import check_suppression_reasons as gate  # noqa: E402 — the scripts directory is put on the path first

# Built from pieces, so this file does not itself carry the shapes it tests.
NOQA, IGNORE, DISABLE = "# " + "noqa", "# " + "type: ignore", "// eslint-" + "disable-next-line"


def _file(tmp_path: Path, name: str, body: str) -> Path:
    path = tmp_path / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    return path


def test_codes_alone_are_not_a_reason(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gate, "REPO", tmp_path)
    py = _file(tmp_path, "a.py", "\n".join([
        f"x = 1  {NOQA}: E501",
        f"y = 2  {IGNORE}[arg-type]",
        f"z = 3  {NOQA}: BLE001 — the page shows the error",
        f"w = 4  {IGNORE}[assignment]  # the CHECK constraint holds it",
    ]))
    ts = _file(tmp_path, "b.ts", "\n".join([
        f"{DISABLE} no-console",
        f"{DISABLE} no-console -- the finding a green run must show",
    ]))
    assert gate.bare_suppressions([py, ts]) == [
        ("a.py:1", f"a.py: {NOQA}: E501"),
        ("a.py:2", f"a.py: {IGNORE}[arg-type]"),
        ("b.ts:1", "b.ts: eslint-disable-next-line no-console"),
    ]


@pytest.fixture
def tree(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """A tree of one file under `backend/app/`, and a list that holds its one bare suppression."""
    monkeypatch.setattr(gate, "REPO", tmp_path)
    source = _file(tmp_path, "backend/app/a.py", f"x = 1  {NOQA}: E501\n")
    other = _file(tmp_path, "backend/app/b.py", "y = 2\n")
    monkeypatch.setattr(gate, "BASELINE", _file(tmp_path, "list.txt", f"# the list\nbackend/app/a.py: {NOQA}: E501\n"))
    monkeypatch.setattr(gate, "tracked_sources", lambda: [source, other])
    return source, other


def test_the_list_as_the_tree_has_it_passes(tree) -> None:
    assert gate.main([]) == 0


def test_a_suppression_swapped_for_another_is_red(tree, capsys: pytest.CaptureFixture[str]) -> None:
    """The count stays at one; the list does not (#1594). The count-based gate passed this."""
    source, _ = tree
    source.write_text(f"x = 1  {NOQA}: E501 — the URL cannot be wrapped\ny = 2  {NOQA}: F401\n", encoding="utf-8")
    assert gate.main([]) == 1
    out = capsys.readouterr().out
    assert f"backend/app/a.py:2  {NOQA}: F401" in out, "the new one is named where it is"
    assert f"backend/app/a.py: {NOQA}: E501" in out, "and the repaired one must leave the list"


def test_a_suppression_moved_to_another_file_is_red(tree) -> None:
    source, other = tree
    source.write_text("x = 1\n", encoding="utf-8")
    other.write_text(f"y = 2  {NOQA}: E501\n", encoding="utf-8")
    assert gate.main([]) == 1


def test_a_repair_must_leave_the_list(tree, capsys: pytest.CaptureFixture[str]) -> None:
    source, _ = tree
    source.write_text(f"x = 1  {NOQA}: E501 — the URL cannot be wrapped\n", encoding="utf-8")
    assert gate.main([]) == 1
    assert "Lock the gain in" in capsys.readouterr().out


def test_an_edit_above_a_suppression_moves_nothing(tree) -> None:
    source, _ = tree
    source.write_text(f"import os\n\nx = 1  {NOQA}: E501\n", encoding="utf-8")
    assert gate.main([]) == 0


def test_a_type_ignore_outside_backend_app_is_told_to_go(
    tree, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    source, other = tree
    test = _file(tmp_path, "backend/tests/test_x.py", f"z = 3  {IGNORE}[attr-defined]\n")
    monkeypatch.setattr(gate, "tracked_sources", lambda: [source, other, test])
    assert gate.main([]) == 1
    assert "suppresses nothing, delete it" in capsys.readouterr().out


def test_the_tree_matches_the_list() -> None:
    assert gate.main([]) == 0
