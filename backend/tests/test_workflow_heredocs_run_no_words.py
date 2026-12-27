"""A workflow's unquoted heredoc writes its comments as text, and runs no backticked word (#2157, item 5).

The E2E job wrote its `.env` through `cat > .env <<EOF`, unquoted so that `$(openssl rand -hex 32)`
and `$(pwd)` expand. Its comment lines held "`echo=`" and "`localhost`" in backticks, and the shell
ran both as commands: two "command not found" lines in the log, and the two words gone from the
written file. In an unquoted heredoc a backtick is a command substitution and is never meant, and a
comment line is text for the file it writes, so it holds no `$` either. A heredoc that needs no
expansion at all is quoted (`<<'EOF'`), and these rules leave it alone. Read as text: the backend
carries no YAML package of its own.
"""
from __future__ import annotations

import re
from pathlib import Path

WORKFLOWS = Path(__file__).resolve().parents[2] / ".github" / "workflows"

# `<<EOF`, `<<-EOF`, `<< 'EOF'`; not a here-string (`<<<`), and not `name<<EOF` inside a string
# (the multi-line form of `$GITHUB_OUTPUT`).
_OPENER = re.compile(r"""(?<![\w<])<<(?!<)-?\s*(["']?)([A-Za-z_]\w*)\1""")


def unquoted_heredocs(text: str) -> list[tuple[int, list[tuple[int, str]]]]:
    """(line of the opener, [(line, text), ...] of its body) for every unquoted heredoc in a text."""
    lines = text.splitlines()
    found: list[tuple[int, list[tuple[int, str]]]] = []
    i = 0
    while i < len(lines):
        opener = _OPENER.search(lines[i]) if not lines[i].lstrip().startswith("#") else None
        i += 1
        if not opener:
            continue
        quote, name = opener.groups()
        body: list[tuple[int, str]] = []
        while i < len(lines) and lines[i].strip() != name:
            body.append((i + 1, lines[i]))
            i += 1
        i += 1
        if not quote:
            found.append((i - len(body) - 1, body))
    return found


def findings(text: str) -> list[str]:
    out: list[str] = []
    for _, body in unquoted_heredocs(text):
        for number, line in body:
            if "`" in line:
                out.append(f"{number}: a backtick runs a command: {line.strip()}")
            elif line.lstrip().startswith("#") and "$" in line:
                out.append(f"{number}: a comment expands: {line.strip()}")
    return out


def test_the_reading_tells_a_quoted_heredoc_from_an_unquoted_one() -> None:
    text = (
        "run: |\n  cat > .env <<EOF\n  # puts `echo=` on\n  KEY=$(pwd)\n  EOF\n"
        "  cat > b <<'EOF'\n  # `quoted` is text\n  EOF\n"
        "  echo \"notes<<EOF\" >> \"$GITHUB_OUTPUT\"\n  cat <<-X\n  # costs $HOME\n  X\n"
    )
    assert findings(text) == ["3: a backtick runs a command: # puts `echo=` on", "11: a comment expands: # costs $HOME"]


def test_the_reading_finds_the_env_files_ci_writes() -> None:
    ci = (WORKFLOWS / "ci.yml").read_text(encoding="utf-8")
    bodies = [" ".join(line for _, line in body) for _, body in unquoted_heredocs(ci)]
    assert sum("SECRET_KEY=$(openssl rand -hex 32)" in body for body in bodies) >= 3, len(bodies)


def test_no_unquoted_heredoc_in_a_workflow_runs_a_word() -> None:
    found = [
        f"{path.name}:{finding}"
        for path in sorted(WORKFLOWS.glob("*.y*ml"))
        for finding in findings(path.read_text(encoding="utf-8"))
    ]
    assert found == [], "\n".join(found)
