"""One resolver for the data directory, and nothing else spells it (#1155).

`backend/data/` was not one setting but a row of constants and defaults that each spelled
`BASE_DIR / "data"` for themselves, so nothing could point them elsewhere together. Measured on
14 and 19 September 2026: a review backend on :8010, started from the same checkout with only
`DATABASE_URL` overridden, wrote `data/logs/balance.jsonl` as root and the live service could
not open its own log any more. `config.data_dir()` reads `BALANCE_DATA_DIR` or falls back to
`backend/data`; everything that writes derives from it.

Two things are asserted. The resolver follows the variable, and the structured log's path follows
the resolver (that is the file the review stack took over). And a sweep: no CODE under `app/`
spells `BASE_DIR / "data"` any more except the resolver's own fallback — comments and docstrings
may still name the old shape, because two of them explain a defect by it. Shown able to fail:
putting one `BASE_DIR / "data"` back in `capability_health.py` turns the sweep red.
"""

from __future__ import annotations

import ast
import re
import tokenize
from pathlib import Path

import pytest

from app.core import config
from app.core import logging as app_logging

APP = Path(config.__file__).resolve().parents[1]
SPELLING = re.compile(r'BASE_DIR\s*/\s*"data"')


def test_the_resolver_follows_the_variable_and_defaults_to_backend_data(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("BALANCE_DATA_DIR", raising=False)
    assert config.data_dir() == config.BASE_DIR / "data"
    monkeypatch.setenv("BALANCE_DATA_DIR", "")
    assert config.data_dir() == config.BASE_DIR / "data", "empty means the default, like BALANCE_ENV_FILE"
    monkeypatch.setenv("BALANCE_DATA_DIR", str(tmp_path / "x"))
    assert config.data_dir() == tmp_path / "x"


def test_the_structured_log_lives_under_the_resolved_directory(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The file the review stack took over: it follows the variable, so a second backend keeps its own."""
    monkeypatch.setenv("BALANCE_DATA_DIR", str(tmp_path / "x"))
    assert app_logging.default_log_file() == tmp_path / "x" / "logs" / "balance.jsonl"


def _code_lines(path: Path) -> set[int]:
    """Line numbers that carry code — not a docstring, and the part before any `#`."""
    source = path.read_text(encoding="utf-8")
    prose: set[int] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            prose.update(range(node.lineno, (node.end_lineno or node.lineno) + 1))
    return {n for n in range(1, source.count("\n") + 2) if n not in prose}


def _spellings_in_code(path: Path) -> list[int]:
    hits: list[int] = []
    code_lines = _code_lines(path)
    with path.open("rb") as handle:
        comment_starts = {
            tok.start[0]: tok.start[1]
            for tok in tokenize.tokenize(handle.readline)
            if tok.type == tokenize.COMMENT
        }
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if number not in code_lines:
            continue
        code_part = line[: comment_starts[number]] if number in comment_starts else line
        if SPELLING.search(code_part):
            hits.append(number)
    return hits


def test_nothing_under_app_spells_the_data_directory_but_the_resolver() -> None:
    offenders = {
        str(path.relative_to(APP.parent)): lines
        for path in sorted(APP.rglob("*.py"))
        if (lines := _spellings_in_code(path))
    }
    resolver = str(Path(config.__file__).relative_to(APP.parent))
    assert set(offenders) == {resolver}, f"code still spells BASE_DIR / \"data\" outside the resolver: {offenders}"
    assert len(offenders[resolver]) == 1, f"config.py spells it more than once: {offenders[resolver]}"
