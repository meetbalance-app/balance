"""The E2E and fuzz harnesses drop every line the app reads as TRUSTED_PROXY_IPS (#2241, item 2).

`scripts/e2e_local.sh` and `scripts/api_fuzz.sh` copy `backend/.env` for the stack they start and
leave TRUSTED_PROXY_IPS out, because the suite models every request as a LAN visitor. They filtered
`^TRUSTED_PROXY_IPS=` only, while the app reads the file with python-dotenv in any case: an
`export` line, a lower-case name or blanks around `=` stayed in the copy and set the trust list the
suite runs under. The block that writes the copy is cut out of each real script and run on a file
of its own; the copy is then read by the app's own settings. The frontend proxy, when it falls back
to the file, read only `^TRUSTED_PROXY_IPS=` and the first such line too: it now walks the list
in `fixtures/trusted_proxy_env_lines.json`, which the app's own reader answers here.
"""

from __future__ import annotations

import json
import logging
import re
import shutil
import subprocess
from io import StringIO
from pathlib import Path

import pytest
from dotenv import dotenv_values

from app.core.config import Settings, _LiteralDotEnvSettingsSource
from app.core.frontend_env import FRONTEND_ENV_KEYS, frontend_env_values, render_frontend_env
from app.core.frontend_env_copy import REFUSED_AS


@pytest.fixture(autouse=True)
def _no_frontend_key_in_the_process_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """The backend unit sets none of these; the conftest sets two, and the copy reads them first."""
    for key in (
        "API_TOKEN",
        "DEMO_INSTANCE",
        "EXPOSE_HOST",
        "TRUSTED_PROXY_IPS",
        "TLS_CERT_FILE",
        "TLS_KEY_FILE",
        "TLS_CA_FILE",
    ):
        monkeypatch.delenv(key, raising=False)


REPO = Path(__file__).resolve().parents[2]
SCRIPTS = ("e2e_local.sh", "api_fuzz.sh")
DEFAULT = Settings.model_fields["TRUSTED_PROXY_IPS"].default
ENV_LINES = json.loads(
    (Path(__file__).parent / "fixtures" / "trusted_proxy_env_lines.json").read_text(encoding="utf-8")
)["cases"]


@pytest.mark.parametrize("case", ENV_LINES, ids=[repr(c["text"]) for c in ENV_LINES])
def test_the_app_reads_each_text_as_the_shared_list_says(tmp_path: Path, case: dict) -> None:
    env = tmp_path / ".env"
    env.write_bytes(case["text"].encode("utf-8"))
    read = _LiteralDotEnvSettingsSource(Settings, env_file=env)._read_env_file(env)
    assert read.get("trusted_proxy_ips") == case["value"]


def _copy_block(script: str) -> str:
    text = (REPO / "scripts" / script).read_text(encoding="utf-8")
    match = re.search(r"^if \[\[ -f backend/\.env \]\]; then\n.*?^fi\n", text, re.S | re.M)
    assert match, f"scripts/{script} has no block that copies backend/.env"
    assert "BALANCE_ENV_FILE" in match.group(0)
    return match.group(0)


def _copy(tmp_path: Path, script: str, env_text: str) -> Path:
    (tmp_path / "backend").mkdir()
    (tmp_path / "backend" / ".env").write_text(env_text, encoding="utf-8")
    copy = tmp_path / "copy.env"
    done = subprocess.run(
        ["bash", "-c", "set -euo pipefail\n" + _copy_block(script)],
        cwd=tmp_path,
        env={"PATH": "/usr/bin:/bin", "BALANCE_ENV_FILE": str(copy)},
        capture_output=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    return copy


@pytest.mark.parametrize("script", SCRIPTS)
@pytest.mark.parametrize(
    "line",
    [
        "TRUSTED_PROXY_IPS=198.51.100.1",
        "export TRUSTED_PROXY_IPS=198.51.100.2",
        "trusted_proxy_ips=198.51.100.3",
        "TRUSTED_PROXY_IPS = 198.51.100.4",
        "  TRUSTED_PROXY_IPS=198.51.100.5",
        "'TRUSTED_PROXY_IPS'=198.51.100.6",
        "export\tTrusted_Proxy_Ips\t=\t198.51.100.7",
    ],
)
def test_the_copy_sets_no_trust_list_the_app_would_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, script: str, line: str
) -> None:
    monkeypatch.delenv("TRUSTED_PROXY_IPS", raising=False)
    original = tmp_path / "original.env"
    original.write_text(f"{line}\n", encoding="utf-8")
    assert Settings(_env_file=original).TRUSTED_PROXY_IPS != DEFAULT, "the app reads this line"

    copy = _copy(tmp_path, script, f"LANDING_PORT=3105\n{line}\nTRUSTED_PROXY_IPS_NOTE=kept\n")

    assert Settings(_env_file=copy).TRUSTED_PROXY_IPS == DEFAULT
    assert copy.read_text(encoding="utf-8") == "LANDING_PORT=3105\nTRUSTED_PROXY_IPS_NOTE=kept\n"


@pytest.mark.parametrize("script", SCRIPTS)
@pytest.mark.parametrize("case", ENV_LINES, ids=[repr(c["text"]) for c in ENV_LINES])
def test_no_text_of_the_shared_list_leaves_a_trust_list_in_the_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, script: str, case: dict
) -> None:
    """Each text of the shared list, a first line behind a UTF-8 BOM included (#2264, item 5)."""
    monkeypatch.delenv("TRUSTED_PROXY_IPS", raising=False)
    copy = _copy(tmp_path, script, case["text"])
    assert _LiteralDotEnvSettingsSource(Settings, env_file=copy)._read_env_file(copy).get("trusted_proxy_ips") is None
    assert Settings(_env_file=copy).TRUSTED_PROXY_IPS == DEFAULT


# ── The frontend's copy, backend/.env.frontend (#2260) ──────────────────────────────────────────
#
# The backend writes the allowlisted names into `.env.frontend`; the unit loads it with
# `EnvironmentFile=` and `proxy-headers.mjs` re-reads TRUSTED_PROXY_IPS from it per request. Each
# reader must get the value the app reads from `.env`. A trust list outside the bare form (a case
# marked `refused`) is written empty, with a warning that names the key and not the value; a key
# `.env` does not set has no line, except TRUSTED_PROXY_IPS, which carries the app's default.


def _spelled(text: str, key: str) -> str:
    """The fixture text with TRUSTED_PROXY_IPS renamed to `key`, each spelling's case kept."""

    def rename(match: re.Match[str]) -> str:
        name = match.group(0)
        return key if name.isupper() else key.lower() if name.islower() else key.title()

    return re.sub("trusted_proxy_ips", rename, text, flags=re.IGNORECASE)


def _app_read(path: Path) -> dict[str, str | None]:
    return dict(_LiteralDotEnvSettingsSource(Settings, env_file=path)._read_env_file(path))


def _systemd_read(text: str) -> dict[str, str]:
    """`EnvironmentFile=` as systemd's `parse_env_file` reads the two forms the copy writes.

    Bare: the text after `=` to the line's end. Double-quoted: a backslash before one of
    `"`, `\\`, `` ` `` and `$` stands for that character, any other backslash for itself.
    """
    read: dict[str, str] = {}
    for line in text.split("\n"):  # systemd ends a line at a newline only, never at U+2028
        if not line or line.startswith("#"):
            continue
        key, _, raw = line.partition("=")
        if raw.startswith('"'):
            assert raw.endswith('"') and len(raw) >= 2, line
            raw = re.sub(r'\\([\\"`$])', r"\1", raw[1:-1])
        read[key] = raw
    return read


@pytest.mark.parametrize("key", FRONTEND_ENV_KEYS)
@pytest.mark.parametrize("case", ENV_LINES, ids=[repr(c["text"]) for c in ENV_LINES])
def test_the_frontend_copy_carries_the_value_the_app_reads(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, case: dict, key: str
) -> None:
    env = tmp_path / ".env"
    env.write_bytes(_spelled(case["text"], key).encode("utf-8"))
    app = _app_read(env).get(key.lower())
    assert app == (case["value"] and _spelled(case["value"], key))

    with caplog.at_level(logging.WARNING, logger="app.core.frontend_env"):
        rendered = render_frontend_env(env.read_text(encoding="utf-8"))
    copy = tmp_path / ".env.frontend"
    copy.write_text(rendered, encoding="utf-8")

    trust = key == "TRUSTED_PROXY_IPS"
    refused = trust and app is not None and bool(case.get("refused"))
    expected = {key: "" if refused else DEFAULT if app is None else app} if trust or app is not None else {}
    if not trust:
        expected["TRUSTED_PROXY_IPS"] = DEFAULT
    assert frontend_env_values(env.read_text(encoding="utf-8")) == expected
    assert _systemd_read(rendered) == expected
    if trust:  # the proxy reads the trust line as python-dotenv does: only the bare form, both agree
        assert f"{key}={expected[key]}" in rendered.splitlines()
        assert _app_read(copy) == {key.lower(): expected[key]}
    warned = [r.getMessage() for r in caplog.records if r.name == "app.core.frontend_env"]
    if refused:
        assert len(warned) == 1 and key in warned[0] and app not in warned[0]
    else:
        assert warned == []


@pytest.mark.parametrize("key", ["EXPOSE_HOST", "TLS_CERT_FILE", "TLS_KEY_FILE", "TLS_CA_FILE", "API_TOKEN"])
@pytest.mark.parametrize("value", ["a\tb", "a\x7fb", "\ufeffa", "a\ufdd0", "a\U0001fffeb"])
def test_a_value_no_line_carries_is_refused_never_widened(
    caplog: pytest.LogCaptureFixture, key: str, value: str
) -> None:
    """A control character, a BOM or a noncharacter: a path or host the frontend cannot use, never a laxer one."""
    text = f'{key}="{value}"\n'.replace("\t", "\\t")
    with caplog.at_level(logging.WARNING, logger="app.core.frontend_env"):
        rendered = render_frontend_env(text)
    read = frontend_env_values(text)
    if key in REFUSED_AS:
        assert read[key] == REFUSED_AS[key] and f"{key}={REFUSED_AS[key]}" in rendered.splitlines()
    else:
        assert key not in read and key not in rendered
    assert read["TRUSTED_PROXY_IPS"] == DEFAULT
    warned = [r.getMessage() for r in caplog.records if r.name == "app.core.frontend_env"]
    assert len(warned) == 1 and key in warned[0] and value not in warned[0]


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("TLS_CERT_FILE='/etc/x$y'\n", "/etc/x$y"),
        ('TLS_CERT_FILE="/etc/a \\"b\\" c"\n', '/etc/a "b" c'),
        ("TLS_CERT_FILE='/etc/back\\slash`tick` '\n", "/etc/back\\slash`tick` "),
        ("TLS_CERT_FILE=/etc/x #note\n", "/etc/x"),
        ("TLS_CERT_FILE='/etc/x #hash'\n", "/etc/x #hash"),
        ("\ufeffTLS_CERT_FILE=/etc/after-a-bom\n", "/etc/after-a-bom"),
    ],
)
def test_a_quoted_line_gives_systemd_the_value_the_app_reads(tmp_path: Path, text: str, value: str | None) -> None:
    env = tmp_path / ".env"
    env.write_text(text, encoding="utf-8")
    assert _app_read(env).get("tls_cert_file") == value
    rendered = render_frontend_env(text)
    read = _systemd_read(rendered)
    assert read.get("TLS_CERT_FILE") == value
    assert frontend_env_values(text).get("TLS_CERT_FILE") == value


def test_the_proxy_reads_the_copy_as_the_app_reads_the_file(tmp_path: Path) -> None:
    """One node run reads every rendered copy through `trustedProxiesSource`, as `server.mjs` does."""
    node = shutil.which("node")
    assert node, "node runs the frontend proxy and its tests; it must be on PATH here too"
    paths = []
    for index, case in enumerate(ENV_LINES):
        copy = tmp_path / f"{index}.env.frontend"
        copy.write_text(render_frontend_env(case["text"]), encoding="utf-8")
        paths.append(str(copy))
    probe = (
        f"import {{ trustedProxiesSource }} from {json.dumps(str(REPO / 'frontend/lib/proxy-headers.mjs'))};\n"
        "const paths = JSON.parse(process.argv[1]);\n"
        "console.log(JSON.stringify(paths.map((envFile) =>"
        " trustedProxiesSource({ envFile, envValue: undefined }).current().raw)));\n"
    )
    done = subprocess.run(
        [node, "--input-type=module", "-e", probe, json.dumps(paths)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    read = json.loads(done.stdout)
    expected = [DEFAULT if case["value"] is None else "" if case.get("refused") else case["value"] for case in ENV_LINES]
    assert read == expected


@pytest.mark.parametrize("name", ["TRUSTED_PROXY_IPS", "trusted_proxy_ips", "Trusted_Proxy_Ips"])
@pytest.mark.parametrize(
    ("file_text", "process"),
    [
        ("TRUSTED_PROXY_IPS=198.51.100.7\n", "198.51.100.8"),  # an override beats the file
        ("", "198.51.100.9"),  # a value only the environment holds beats the default
        ("TRUSTED_PROXY_IPS=198.51.100.7\n", ""),  # an empty value counts, as it does for the app
    ],
)
def test_a_trust_list_the_process_environment_sets_gets_no_line_so_the_proxy_reads_its_own(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str, file_text: str, process: str
) -> None:
    """The backend reads the environment's list; a line would put the file's (or the default) in the proxy.

    A cloud tenant sets the list in the stack for both processes and refuses to start when the copy
    carries the key in any spelling, read by python-dotenv as its start script reads it.
    """
    env = tmp_path / ".env"
    env.write_text(file_text, encoding="utf-8")
    monkeypatch.setenv(name, process)
    app = Settings(_env_file=env).TRUSTED_PROXY_IPS
    assert app == process
    rendered = render_frontend_env(file_text)
    assert "TRUSTED_PROXY_IPS" not in frontend_env_values(file_text)
    assert "TRUSTED_PROXY_IPS" not in _systemd_read(rendered)
    assert not any(k.strip().lower() == "trusted_proxy_ips" for k in dotenv_values(stream=StringIO(rendered)))


def test_another_frontend_key_takes_the_environments_value_over_the_files(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Only the trust list is left to the proxy's environment; the rest carries the backend's value."""
    monkeypatch.setenv("expose_host", "192.0.2.20")
    text = "EXPOSE_HOST=192.0.2.10\nTRUSTED_PROXY_IPS=198.51.100.7\n"
    assert frontend_env_values(text) == {"EXPOSE_HOST": "192.0.2.20", "TRUSTED_PROXY_IPS": "198.51.100.7"}
    assert _systemd_read(render_frontend_env(text))["EXPOSE_HOST"] == "192.0.2.20"


def test_a_frontend_key_the_environment_does_not_set_still_comes_from_the_file(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TRUSTED_PROXY_IPS", "198.51.100.8")
    text = "EXPOSE_HOST=192.0.2.10\nTRUSTED_PROXY_IPS=198.51.100.7\n"
    assert frontend_env_values(text) == {"EXPOSE_HOST": "192.0.2.10"}
