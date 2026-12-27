"""The secret-pattern scan's `secret_assignment` rule can fire (#1617).

It could not. `""` sat in PLACEHOLDER_MARKERS and the empty string is in every string, so every
value read as a placeholder; and the name pattern needed a character before the keyword, so
`SECRET_KEY`, the one secret every install holds, never matched at all. A dead rule and a clean
tree print the same line, so nothing showed it. These tests hold both directions: a real-looking
value in a config sample is reported, and placeholders, computed values and Python keyword
arguments are not. The scan itself now proves the rule before it reads the tree.
"""

from __future__ import annotations

import base64
import hashlib
import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "scan_secret_patterns.py"
# 64 hex characters, the shape `openssl rand -hex 32` gives. Built here, so no key-shaped literal
# sits in the tree for the scanners to report.
HEX64 = hashlib.sha256(b"test_scan_secret_patterns").hexdigest()
SAMPLE = Path("backend/.env.example")


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("scan_secret_patterns", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["scan_secret_patterns"] = module
    spec.loader.exec_module(module)
    return module


def _rules(path: Path, line: str) -> list[str]:
    return [finding.rule_id for finding in _load()._scan_line(path, 1, line)]


@pytest.mark.parametrize(
    "line", [f"SECRET_KEY={HEX64}", f'SECRET_KEY="{HEX64}"', f"API_TOKEN={HEX64}"]
)
def test_a_real_looking_secret_in_a_config_sample_is_reported(line: str) -> None:
    assert "secret_assignment" in _rules(SAMPLE, line)


@pytest.mark.parametrize(
    "line",
    [
        "SECRET_KEY=",
        "SECRET_KEY=changeme",
        "SECRET_KEY=<run openssl rand -hex 32>",
        "SECRET_KEY=${SECRET_KEY}",
        "SECRET_KEY=$(openssl rand -hex 32)",
        'GH_TOKEN="${1:-}"',
        f"SECRET_KEY_FILE=/etc/balance/{HEX64}",
    ],
)
def test_placeholders_and_computed_values_are_left_alone(line: str) -> None:
    assert "secret_assignment" not in _rules(SAMPLE, line)


def test_a_python_keyword_argument_is_not_a_config_sample() -> None:
    # `Settings(SECRET_KEY=...)` in a test: gitleaks reads Python source, by entropy and by value.
    line = f'SECRET_KEY="{HEX64}",'
    assert "secret_assignment" not in _rules(Path("backend/tests/test_settings.py"), line)


def test_the_rule_proves_itself_before_the_scan() -> None:
    assert _load()._self_test() == []


def test_a_dead_rule_stops_the_scan(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    module = _load()
    # The defect itself: an empty marker makes every value a placeholder.
    monkeypatch.setattr(module, "PLACEHOLDER_MARKERS", ("", *module.PLACEHOLDER_MARKERS))

    def scan(root: Path) -> list[object]:
        raise AssertionError("the tree was scanned with a rule that cannot fire")

    monkeypatch.setattr(module, "run_scan", scan)
    assert module.main() == 2
    assert "self-test failed" in capsys.readouterr().err


# #1734: the newer key shapes of two LLM providers. The legacy `sk-` rule needs twenty letters and
# digits straight after the prefix, so `sk-ant-…`, `sk-proj-…` and `sk-svcacct-…` passed. The probe
# values are assembled here from a hash, never written out whole.
def _urlsafe(n: int, seed: str) -> str:
    out = ""
    while len(out) < n:
        out += base64.urlsafe_b64encode(hashlib.sha512((seed + str(len(out))).encode()).digest()).decode()
    return out.rstrip("=")[:n]


_SK = "sk" + "-"
NEWER_SHAPES = [
    pytest.param(_SK + "ant-api03-" + _urlsafe(95, "anthropic"), id="sk-ant-api03"),
    pytest.param(_SK + "ant-admin01-" + _urlsafe(95, "anthropic-admin"), id="sk-ant-admin01"),
    pytest.param(_SK + "proj-" + _urlsafe(74, "p1") + "T3Blbk" + "FJ" + _urlsafe(74, "p2"), id="sk-proj"),
    pytest.param(_SK + "svcacct-" + _urlsafe(74, "s1") + "T3Blbk" + "FJ" + _urlsafe(74, "s2"), id="sk-svcacct"),
    pytest.param(_SK + "proj-" + _urlsafe(120, "p3"), id="sk-proj without the marker"),
]


@pytest.mark.parametrize("value", NEWER_SHAPES)
@pytest.mark.parametrize(
    ("path", "template"),
    [
        (Path("frontend/src/lib/client.ts"), 'const key = "{}";'),
        (Path("backend/app/services/llm.py"), 'API_KEY = "{}"'),
        (Path("docs/notes.md"), "the key was {} until it was rotated"),
    ],
)
def test_a_newer_provider_key_shape_is_reported(value: str, path: Path, template: str) -> None:
    assert _rules(path, template.format(value)), "not reported"


@pytest.mark.parametrize(
    "line",
    [
        'monkeypatch.setenv("ASSISTANT_API_KEY_ANTHROPIC", "sk-ant")',
        "// An Anthropic key starts with sk-ant-api03- and is 108 characters long.",
        "OpenAI project keys start with sk-proj- and service accounts with sk-svcacct-.",
        f"{_SK}proj-short-value",
    ],
)
def test_the_prefixes_in_prose_and_short_fixtures_are_left_alone(line: str) -> None:
    assert _rules(Path("docs/rules/copilot.md"), line) == []


# #2626: the `risky_logger_call` rule read only the line a logging call opens on, so a message on
# the next line was never checked. In Python the whole call is read now. The sources below keep
# the word off the line that opens the call, so the line rule over this file stays quiet.
def _logger_rules(source: str) -> list[str]:
    path = Path("backend/app/services/sample.py")
    return [finding.rule_id for finding in _load()._scan_logger_calls(path, source)]


MULTI_LINE_SENSITIVE = [
    pytest.param(
        """logger.warning(
    "SMTP_PASSWORD is unset; mail stays off."
)
""",
        id="a sensitive field on the next line",
    ),
    pytest.param(
        """self.logger.error(
    f"refresh failed for {user_token}",
)
""",
        id="an f-string argument on a continuation line",
    ),
    pytest.param(
        """audit_logger.info(
    "rotated %s",
    name,
    extra={"api_key_id": key_id},
)
""",
        id="a keyword argument",
    ),
    pytest.param(
        """logging.exception(
    "decrypt failed: %s",
    fernet_error,
)
""",
        id="the logging module",
    ),
    pytest.param(
        """logging.getLogger(__name__).debug(
    "cookie %s set",
    name,
)
""",
        id="a getLogger result",
    ),
]


@pytest.mark.parametrize("source", MULTI_LINE_SENSITIVE)
def test_a_multi_line_logging_call_naming_a_sensitive_field_is_reported(source: str) -> None:
    assert _logger_rules(source) == ["risky_logger_call"]


@pytest.mark.parametrize(
    "source",
    [
        pytest.param(
            """logger.info(
    "backup %s written in %.1f s",
    name,
    elapsed,
)
""",
            id="a harmless message",
        ),
        pytest.param(
            """logger.info(
    # a comment between the arguments is no argument: secret
    "backup %s written",
    name,
)
""",
            id="a comment inside the call",
        ),
        pytest.param(
            """report.info(
    "token %s",
    name,
)
""",
            id="not a logger",
        ),
        pytest.param(
            """def broken(:
    logger.info(
        "token"
    )
""",
            id="a file that does not parse",
        ),
    ],
)
def test_a_harmless_multi_line_call_passes(source: str) -> None:
    assert _logger_rules(source) == []


def test_the_whole_call_rule_proves_itself_before_the_scan() -> None:
    assert _load()._logger_self_test() == []


def test_a_whole_call_rule_that_cannot_fire_stops_the_scan(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    module = _load()
    monkeypatch.setattr(module, "_scan_logger_calls", lambda path, source: [])

    def scan(root: Path) -> list[object]:
        raise AssertionError("the tree was scanned with a rule that cannot fire")

    monkeypatch.setattr(module, "run_scan", scan)
    assert module.main() == 2
    assert "risky_logger_call" in capsys.readouterr().err


def test_a_call_is_reported_once_whichever_rule_sees_it(tmp_path: Path) -> None:
    import subprocess

    # The word is joined on here, so the line rule over this file does not see it.
    word = "tok" + "en"
    one_line = f'logger.info("{word} %s", name)\n'
    multi_line = f'logger.info(\n    "{word} %s",\n    name,\n)\n'
    (tmp_path / "one.py").write_text(one_line, encoding="utf-8")
    (tmp_path / "multi.py").write_text(multi_line, encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "add", "one.py", "multi.py"], cwd=tmp_path, check=True)

    findings = _load().run_scan(tmp_path)
    assert sorted((f.path.as_posix(), f.line_no, f.rule_id) for f in findings) == [
        ("multi.py", 1, "risky_logger_call"),
        ("one.py", 1, "risky_logger_call"),
    ]


@pytest.mark.parametrize("level", ["critical", "warn", "log"])
def test_the_wider_logging_levels_are_read_whole(level: str) -> None:
    word = "tok" + "en"
    call = f'logger.{level}(\n    "{word} %s",\n    name,\n)\n'
    assert _logger_rules(call) == ["risky_logger_call"]


def test_a_file_the_whole_call_rule_cannot_parse_says_so(capsys: pytest.CaptureFixture[str]) -> None:
    assert _logger_rules("logger.info(\n") == []
    assert "not parsed" in capsys.readouterr().err


def test_a_file_that_starts_with_a_byte_order_mark_is_read_whole(tmp_path: Path) -> None:
    import subprocess

    word = "tok" + "en"
    source = f'logger.info(\n    "{word} %s",\n    name,\n)\n'
    (tmp_path / "bom.py").write_bytes(b"\xef\xbb\xbf" + source.encode("utf-8"))
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "add", "bom.py"], cwd=tmp_path, check=True)

    assert [(f.path.as_posix(), f.rule_id) for f in _load().run_scan(tmp_path)] == [("bom.py", "risky_logger_call")]
