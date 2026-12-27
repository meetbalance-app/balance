#!/usr/bin/env python3
"""Scan tracked files for secret-like patterns and risky logging statements.

The scan is intentionally conservative and focuses on high-signal patterns:
- private key material
- well-known token formats
- direct logging calls that mention sensitive fields
- non-placeholder secret env assignments in tracked config samples
"""

from __future__ import annotations

import ast
import hashlib
import re
import subprocess
import sys
import warnings
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class PatternCheck:
    rule_id: str
    description: str
    pattern: re.Pattern[str]


HIGH_SIGNAL_PATTERNS: tuple[PatternCheck, ...] = (
    PatternCheck(
        rule_id="private_key_block",
        description="Private key PEM block",
        pattern=re.compile(r"-----BEGIN (?:[A-Z ]+)?PRIVATE KEY-----"),
    ),
    PatternCheck(
        rule_id="github_token",
        description="GitHub token format",
        pattern=re.compile(r"\b(?:ghp|gho|ghu|ghs)_[A-Za-z0-9]{30,}\b"),
    ),
    PatternCheck(
        rule_id="github_pat",
        description="GitHub fine-grained PAT format",
        pattern=re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    ),
    PatternCheck(
        rule_id="openai_key",
        description="OpenAI key format",
        pattern=re.compile(r"\bsk-[A-Za-z0-9]{20,}\b"),
    ),
    # The newer shapes (#1734): the rule above needs twenty letters and digits straight after
    # `sk-`, so a key with a scope word and a dash after the prefix never matched it. The body's
    # length identifies a key, so prose naming the prefix, and the six-character test fixture, stay
    # clean.
    PatternCheck(
        rule_id="anthropic_key",
        description="Anthropic key format",
        pattern=re.compile(r"\bsk-ant-(?:api|admin|sid)\d{2}-[A-Za-z0-9_-]{80,}"),
    ),
    PatternCheck(
        rule_id="openai_scoped_key",
        description="OpenAI project, service-account or admin key format",
        pattern=re.compile(r"\bsk-(?:proj|svcacct|admin)-[A-Za-z0-9_-]{40,}"),
    ),
    PatternCheck(
        rule_id="aws_access_key",
        description="AWS access key format",
        pattern=re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    ),
    PatternCheck(
        rule_id="slack_token",
        description="Slack token format",
        pattern=re.compile(r"\bxox(?:a|b|p|r|s)-[A-Za-z0-9-]{20,}\b"),
    ),
)

LOGGER_LEVELS = ("debug", "info", "warning", "warn", "error", "exception", "critical", "log")
LOGGER_SENSITIVE_WORDS = (
    r"(?:token|secret|password|authorization|api[_-]?key|cookie|csrf|bearer|totp|recovery|private[_-]?key|fernet)"
)
LOGGER_SENSITIVE_WORD = re.compile(LOGGER_SENSITIVE_WORDS, re.IGNORECASE)
LOGGER_SENSITIVE_PATTERN = re.compile(
    rf"logger\.(?:{'|'.join(LOGGER_LEVELS)})\([^\n]*{LOGGER_SENSITIVE_WORDS}",
    re.IGNORECASE,
)

# The prefix before the keyword is optional (#1617). It used to need one character, so
# `SECRET_KEY`, the one secret every install holds, never matched at all.
ENV_SECRET_ASSIGNMENT = re.compile(
    r"^(?P<name>(?:[A-Z][A-Z0-9_]*)?(?:SECRET|TOKEN|PASSWORD|API_KEY|PRIVATE_KEY)[A-Z0-9_]*)=(?P<value>.*)$"
)

BINARY_SUFFIXES = {
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".ico",
    ".pdf",
    ".woff",
    ".woff2",
    ".ttf",
    ".otf",
    ".zip",
    ".gz",
    ".db",
    ".sqlite",
    ".svg",
}

# No empty string in here (#1617): `"" in value` holds for every value, so every secret read as a
# placeholder and the `secret_assignment` rule could not fire. `$(` is a value computed when the
# line runs (`SECRET_KEY=$(openssl rand -hex 32)` in a workflow), not one written into the file.
PLACEHOLDER_MARKERS = (
    "<",
    "${",
    "$(",
    "changeme",
    "change-me",
    "change_this",
    "placeholder",
    "example",
    "dummy",
    "sample",
    "replace",
    "todo",
    "your_",
    "test",
    "ci-",
    "localhost",
)


@dataclass(frozen=True)
class Finding:
    path: Path
    line_no: int
    rule_id: str
    description: str
    line: str


def _is_allowlisted(path: Path, rule_id: str, line: str) -> bool:
    path_str = path.as_posix()

    # Test fixtures may contain synthetic PEM snippets to verify validation paths.
    if rule_id == "private_key_block" and ("/tests/" in f"/{path_str}" or path.name.startswith("test_")):
        return True

    # THE ONE SCRIPT WHOSE JOB IS TO HOLD EVERY SECRET SHAPE. `check_secret_shapes.sh` stages a
    # throwaway value of each shape this project handles and asserts that gitleaks reports it, so
    # it necessarily contains a PEM header — the same reason the fixture exemption above exists,
    # one directory over. Named exactly rather than by a pattern: `scripts/*` must keep being
    # scanned. Its PEM carries no key material at all; the body is generated at run time and the
    # line here is a `printf` template.
    return rule_id == "private_key_block" and path_str == "scripts/check_secret_shapes.sh"


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _tracked_files(root: Path) -> list[Path]:
    proc = subprocess.run(
        ["git", "ls-files", "-z"],
        cwd=root,
        capture_output=True,
        check=True,
    )
    raw_items = [item for item in proc.stdout.split(b"\x00") if item]
    return [root / item.decode("utf-8") for item in raw_items]


def _is_probably_binary(path: Path) -> bool:
    if path.suffix.lower() in BINARY_SUFFIXES:
        return True
    try:
        chunk = path.read_bytes()[:4096]
    except OSError:
        return True
    return b"\x00" in chunk


def _looks_like_placeholder(value: str) -> bool:
    normalized = value.strip().strip('"').strip("'")
    lowered = normalized.lower()
    if lowered in {"", "none", "null"}:
        return True
    return any(marker in lowered for marker in PLACEHOLDER_MARKERS)


def _scan_line(path: Path, line_no: int, line: str) -> list[Finding]:
    findings: list[Finding] = []

    for check in HIGH_SIGNAL_PATTERNS:
        if check.pattern.search(line):
            if _is_allowlisted(path, check.rule_id, line):
                continue
            findings.append(
                Finding(
                    path=path,
                    line_no=line_no,
                    rule_id=check.rule_id,
                    description=check.description,
                    line=line.strip(),
                )
            )

    if LOGGER_SENSITIVE_PATTERN.search(line):
        findings.append(
            Finding(
                path=path,
                line_no=line_no,
                rule_id="risky_logger_call",
                description="Logging call references sensitive field",
                line=line.strip(),
            )
        )

    # Config samples only (#1617). In Python `NAME=value` is a keyword argument, such as
    # `Settings(SECRET_KEY=...)` in a test, and gitleaks reads Python source by entropy and value.
    assignment = ENV_SECRET_ASSIGNMENT.match(line.strip()) if path.suffix != ".py" else None
    if assignment:
        name = assignment.group("name")
        value = assignment.group("value")
        if not name.endswith(("_PATH", "_FILE")) and value and not _looks_like_placeholder(value):
            findings.append(
                Finding(
                    path=path,
                    line_no=line_no,
                    rule_id="secret_assignment",
                    description="Non-placeholder secret-like assignment in tracked file",
                    line=line.strip(),
                )
            )

    return findings


def _is_logger_receiver(node: ast.expr) -> bool:
    """`logger`, `self.logger`, `audit_logger`, `LOGGER`, `logging`, `logging.getLogger(...)`.

    The line rule matches any name that ends in `logger` before the level, so this does too; the
    `logging` module and a `getLogger(...)` result are the same kind of call written another way.
    """
    if isinstance(node, ast.Call):
        func = node.func
        name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
        return name == "getLogger"
    if isinstance(node, ast.Name):
        name = node.id
    elif isinstance(node, ast.Attribute):
        name = node.attr
    else:
        return False
    return name.lower().endswith("logger") or name == "logging"


def _scan_logger_calls(path: Path, source: str) -> list[Finding]:
    """Every logging call in a Python file, read whole (#2626).

    The line rule reads only the line a call opens on, so a message on the line after the opening
    parenthesis was never checked. Here every argument of the call is
    read, whatever line it sits on: its source text, so a string, an f-string's expressions, a
    variable's name and a keyword's name all count, as they do on one line. Comments between the
    arguments are not an argument and are not read. A file that does not parse keeps the line rule
    alone and says so on stderr. Covered: `.debug/.info/.warning/.warn/.error/.exception/.critical/.log`
    on a name ending in `logger`, `logging` or a `getLogger(...)` result; a logger under any other
    name is not read.
    """
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tree = ast.parse(source)
    except (SyntaxError, ValueError) as exc:
        print(
            f"[secret-scan] {path}: not parsed ({type(exc).__name__}), logging calls read line by line only",
            file=sys.stderr,
        )
        return []

    findings: list[Finding] = []
    for node in ast.walk(tree):
        if not (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in LOGGER_LEVELS
            and _is_logger_receiver(node.func.value)
        ):
            continue
        parts = [ast.get_source_segment(source, arg) or ast.unparse(arg) for arg in node.args]
        for keyword in node.keywords:
            value = ast.get_source_segment(source, keyword.value) or ast.unparse(keyword.value)
            parts.append(f"{keyword.arg or '**'}={value}")
        if not any(LOGGER_SENSITIVE_WORD.search(part) for part in parts):
            continue
        call = ast.get_source_segment(source, node) or ast.unparse(node)
        findings.append(
            Finding(
                path=path,
                line_no=node.lineno,
                rule_id="risky_logger_call",
                description="Logging call references sensitive field",
                line=" ".join(call.split())[:200],
            )
        )
    return findings


# The whole-call rule proves itself as the assignment rule does (#2626): each case is a call the
# line rule alone would miss or one it must keep passing, and the word is spelled into it here.
LOGGER_SELF_TEST_CASES: tuple[tuple[str, str, bool], ...] = (
    (
        "a sensitive field on a continuation line",
        'logger.warning(\n    "the %s setting is unset",\n    "SMTP_PASS' + 'WORD",\n)\n',
        True,
    ),
    (
        "an f-string argument on a continuation line",
        'self.logger.error(\n    f"refresh failed for {user_tok' + 'en}"\n)\n',
        True,
    ),
    (
        "a harmless multi-line message",
        'logging.info(\n    "backup %s written in %.1f s",\n    name,\n    elapsed,\n)\n',
        False,
    ),
)


def _logger_self_test() -> list[str]:
    """The names of the whole-call cases the `risky_logger_call` rule gets wrong; empty when right."""
    sample = Path("backend/app/services/sample.py")
    return [
        name
        for name, source, expected in LOGGER_SELF_TEST_CASES
        if bool(_scan_logger_calls(sample, source)) is not expected
    ]


def _self_test() -> list[str]:
    """The names whose 64-hex value the `secret_assignment` rule misses; empty when it can fire.

    The rule could not fire, and nothing said so: a dead rule and a clean tree print the same line
    (#1617). So the scan proves the rule before it reads the tree. The value is built here, in the
    shape `openssl rand -hex 32` gives, so no secret-shaped literal sits in this file.
    """
    value = hashlib.sha256(b"scan_secret_patterns self-test").hexdigest()
    sample = Path("backend/.env.example")
    return [
        name
        for name in ("SECRET_KEY", "API_TOKEN")
        if not any(
            finding.rule_id == "secret_assignment"
            for finding in _scan_line(sample, 1, f"{name}={value}")
        )
    ]


def run_scan(root: Path) -> list[Finding]:
    findings: list[Finding] = []

    for path in _tracked_files(root):
        if _is_probably_binary(path):
            continue

        try:
            content = path.read_text(encoding="utf-8-sig")
        except UnicodeDecodeError:
            continue

        relative = path.relative_to(root)
        file_findings: list[Finding] = []
        for idx, line in enumerate(content.splitlines(), start=1):
            file_findings.extend(_scan_line(relative, idx, line))

        if path.suffix == ".py":
            # A call the line rule already reported on its first line is not reported twice.
            reported = {f.line_no for f in file_findings if f.rule_id == "risky_logger_call"}
            file_findings.extend(
                finding
                for finding in _scan_logger_calls(relative, content)
                if finding.line_no not in reported
            )

        findings.extend(file_findings)

    return findings


def main() -> int:
    root = _repo_root()

    missed = _self_test()
    if missed:
        print(
            f"[secret-scan] self-test failed: the secret_assignment rule does not report a 64-hex "
            f"{' or '.join(missed)} — a clean scan would prove nothing (#1617)",
            file=sys.stderr,
        )
        return 2

    wrong = _logger_self_test()
    if wrong:
        print(
            f"[secret-scan] self-test failed: the risky_logger_call rule gets {'; '.join(wrong)} "
            f"wrong — a multi-line logging call would pass unread (#2626)",
            file=sys.stderr,
        )
        return 2

    try:
        findings = run_scan(root)
    except subprocess.CalledProcessError as exc:
        print("[secret-scan] failed to enumerate tracked files", file=sys.stderr)
        print(exc.stderr.decode("utf-8", errors="ignore"), file=sys.stderr)
        return 2

    if not findings:
        print("[secret-scan] no findings")
        return 0

    print(f"[secret-scan] found {len(findings)} potential issue(s):")
    for finding in findings:
        print(
            f"  - {finding.path}:{finding.line_no} "
            f"[{finding.rule_id}] {finding.description} :: {finding.line}"
        )

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
