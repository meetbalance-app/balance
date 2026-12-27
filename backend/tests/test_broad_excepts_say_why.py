"""A handler that catches everything says why, or logs what it caught (#1209).

An AST sweep over `app/` on 16 September 2026 found 109 handlers that catch `Exception`,
`BaseException` or everything and do not re-raise. Most were fine: 73 log the failure, 19 carry a
`noqa` with the reason they are deliberate. Four did neither — and a reader cannot judge those
in five seconds, which is how a fallback meaning "everything is configured" survived a release
(#1206). The four were given a sentence each; this test keeps the count at zero, so a fifth is
noticed while it is being written rather than a year later.

The rule is the cheapest one that makes the reader's job possible: a broad handler that does not
re-raise must EITHER log inside its body OR carry a comment on the `except` line itself. The
comment on the line is the form the tree already uses (`# noqa: BLE001 — <reason>`); a comment
three lines down inside the body does not count, because that is where a reason goes stale
without anyone noticing it belongs to the `except`.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

APP_DIR = Path(__file__).resolve().parents[1] / "app"

_BROAD_NAMES = {"Exception", "BaseException"}
_LOG_MARKERS = ("logger.", "logging.", "log.", "_logger.", "LOGGER.")


def _is_broad(handler: ast.ExceptHandler) -> bool:
    t = handler.type
    if t is None:
        return True
    if isinstance(t, ast.Name):
        return t.id in _BROAD_NAMES
    if isinstance(t, ast.Attribute):
        return t.attr in _BROAD_NAMES
    if isinstance(t, ast.Tuple):
        return any(isinstance(e, ast.Name) and e.id in _BROAD_NAMES for e in t.elts)
    return False


def _reraises(handler: ast.ExceptHandler) -> bool:
    return any(isinstance(node, ast.Raise) for node in ast.walk(handler))


def _says_why(except_line: str) -> bool:
    """A comment that says something after its codes (#1371).

    Any `#` used to count, so a bare `# noqa: BLE001` passed as a reason — seven silent handlers
    carried nothing else. The codes are stripped; what is left must be words.
    """
    if "#" not in except_line:
        return False
    comment = except_line.split("#", 1)[1]
    comment = re.sub(r"\bnoqa\b(:\s*[A-Z]+[0-9]+(\s*,\s*[A-Z]+[0-9]+)*)?", "", comment)
    return len(re.findall(r"[A-Za-z]{2,}", comment)) >= 2


def _silent_broad_handlers(path: Path, root: Path) -> list[str]:
    source = path.read_text(encoding="utf-8")
    lines = source.splitlines()
    tree = ast.parse(source, filename=str(path))
    offenders: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.ExceptHandler) or not _is_broad(node) or _reraises(node):
            continue
        except_line = lines[node.lineno - 1]
        if _says_why(except_line):
            continue  # says why, on the line where the reason belongs
        body = "\n".join(lines[node.lineno - 1 : (node.end_lineno or node.lineno)])
        if any(marker in body for marker in _LOG_MARKERS):
            continue  # logs what it caught
        offenders.append(f"{path.relative_to(root)}:{node.lineno}")
    return offenders


def test_every_broad_except_logs_or_says_why() -> None:
    offenders: list[str] = []
    for path in sorted(APP_DIR.rglob("*.py")):
        offenders.extend(_silent_broad_handlers(path, APP_DIR.parent))
    assert not offenders, (
        "Broad `except` handlers that neither log nor carry a reason on the except line "
        "(`# noqa: BLE001 — why this is deliberate`):\n  " + "\n  ".join(offenders)
    )


def test_the_sweep_can_fail(tmp_path: Path) -> None:
    """The detector must see a silent handler, or a green run here proves nothing."""
    sample = tmp_path / "sample.py"
    sample.write_text(
        "def f():\n"
        "    try:\n"
        "        return 1\n"
        "    except Exception:\n"
        "        return None\n"
        "\n"
        "def g():\n"
        "    try:\n"
        "        return 1\n"
        "    except Exception:  # noqa: BLE001 — deliberate, for the test\n"
        "        return None\n"
        "\n"
        "def h():\n"
        "    try:\n"
        "        return 1\n"
        "    except Exception as exc:\n"
        "        logger.warning('x %s', exc)\n"
        "        return None\n"
        "\n"
        "def k():\n"
        "    try:\n"
        "        return 1\n"
        "    except Exception:\n"
        "        raise\n",
        encoding="utf-8",
    )
    assert _silent_broad_handlers(sample, tmp_path) == ["sample.py:4"]


def test_a_bare_noqa_is_not_a_reason() -> None:
    """#1371: the codes alone say nothing; words after them do."""
    assert not _says_why("    except Exception:  # noqa: BLE001")
    assert not _says_why("    except Exception:  # noqa: BLE001, S110")
    assert _says_why("    except Exception:  # noqa: BLE001 — the page shows the error as its answer")
