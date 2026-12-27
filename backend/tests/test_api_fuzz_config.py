"""The API fuzz configuration names real operations and allows no more than it says (#1752).

`scripts/api_fuzz.sh` runs Schemathesis over every operation with the configuration in
`backend/tests/api_fuzz/`: the operations left out, the 502/503 an operation may answer because it
needs a service outside the box, and the failures known today. Each of those is a hole in the gate,
so each is held here: it names an operation the API has (a renamed route would leave the hole
pointing at nothing and the new name unguarded), it says why, and an allowance is one status, never
a 500 and never the check switched off. The last test holds the harness's other input, the export
lines it evaluates from `scripts/e2e_local.sh`, to what it relies on them for.
"""

from __future__ import annotations

import json
import re
import subprocess
import tomllib
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
FUZZ_DIR = REPO / "backend" / "tests" / "api_fuzz"
CONFIG = FUZZ_DIR / "schemathesis.toml"
BASELINE = FUZZ_DIR / "baseline.json"
SNAPSHOT = REPO / "backend" / "openapi.snapshot.json"
BASELINE_STATUSES = {"2xx", "3xx", "4xx"}


def _operations_in_spec() -> set[str]:
    paths = json.loads(SNAPSHOT.read_text(encoding="utf-8"))["paths"]
    return {
        f"{method.upper()} {path}"
        for path, item in paths.items()
        for method in item
        if method in {"get", "post", "put", "patch", "delete"}
    }


def _configured() -> list[dict]:
    return tomllib.loads(CONFIG.read_text(encoding="utf-8"))["operations"]


def test_every_configured_operation_is_one_the_api_has() -> None:
    spec = _operations_in_spec()
    names = [entry["include-name"] for entry in _configured()]
    assert names, "the configuration names no operation"
    assert sorted(set(names) - spec) == []
    assert len(names) == len(set(names)), "an operation is configured twice"


def test_an_allowance_is_one_bad_gateway_or_unavailable_status_and_nothing_else() -> None:
    allowed = [entry for entry in _configured() if "checks" in entry]
    assert allowed, "no operation has an allowance: the outside-service routes would be red"
    for entry in allowed:
        assert set(entry) == {"include-name", "checks"}, entry
        statuses = entry["checks"]["not_a_server_error"]["expected-statuses"]
        extra = set(statuses) - BASELINE_STATUSES
        assert set(statuses) >= BASELINE_STATUSES, entry["include-name"]
        assert len(extra) == 1 and extra <= {"502", "503"}, (entry["include-name"], statuses)


def test_what_is_left_out_is_left_out_by_name_only() -> None:
    config = tomllib.loads(CONFIG.read_text(encoding="utf-8"))
    assert "checks" not in config, "a check changed for every operation is a check ignored wholesale"
    for entry in _configured():
        if "enabled" in entry:
            assert entry == {"include-name": entry["include-name"], "enabled": False}, entry


def test_every_configured_operation_says_why() -> None:
    lines = CONFIG.read_text(encoding="utf-8").splitlines()
    headers = [i for i, line in enumerate(lines) if line.strip() == "[[operations]]"]
    assert len(headers) == len(_configured())
    for i in headers:
        assert lines[i - 1].startswith("# "), f"no reason above line {i + 1}: {lines[i + 1]}"


def test_every_known_failure_says_why_and_names_an_operation_the_api_has() -> None:
    baseline = json.loads(BASELINE.read_text(encoding="utf-8"))
    assert baseline["format_version"] == 1
    spec = _operations_in_spec()
    for entry in baseline["entries"]:
        assert entry["operation"] in spec, entry["operation"]
        assert len(entry.get("reason", "").split()) >= 8, f"no reason given for {entry['operation']}"


@pytest.mark.parametrize("name", ["DATABASE_URL", "BALANCE_DATA_DIR", "BALANCE_ENV_FILE"])
def test_the_e2e_export_lines_put_the_backend_in_the_harness_temp_tree(
    tmp_path: Path, name: str
) -> None:
    """The harness evaluates every `export` line of e2e_local.sh with its own E2E_TMP and FE_PORT.
    A line that stops evaluating on its own, or a value that leaves the temp tree, reaches the
    fuzzer's backend unseen."""
    script = (
        'E2E_TMP="$1"; FE_PORT=4242\n'
        "eval \"$(grep -E '^export [A-Z][A-Z0-9_]*=' scripts/e2e_local.sh)\"\n"
        'printf "%s\\n" "${!2}" "$REPORT_PDF_RENDER_URL" "$PUSH_NOTIFICATIONS_ENABLED"\n'
    )
    out = subprocess.run(
        ["bash", "-c", script, "bash", str(tmp_path), name],
        cwd=REPO, capture_output=True, text=True, check=True,
    ).stdout.splitlines()
    value, render_url, push = out
    assert str(tmp_path) in value, value
    assert render_url == "http://127.0.0.1:4242/render/report-pdf"
    assert push == "false"


# ── #1995: what the run leaves out is fuzzed last, each in a session of its own ─────────────────
HARNESS = REPO / "scripts" / "api_fuzz.sh"


def _left_out_reader() -> str:
    """The harness's own program that lists the left-out operations and writes their config."""
    text = HARNESS.read_text(encoding="utf-8")
    start = text.index('mapfile -t LEFT_OUT < <(python3 - "$CONFIG" "$LEFT_OUT_CONFIG" <<\'PY\'\n')
    body = text[start:].split("\n", 1)[1]
    return body[: body.index("\nPY\n")]


def test_every_left_out_operation_is_fuzzed_last_with_the_system_ones_at_the_end(tmp_path: Path) -> None:
    """The eight left out end the run's session or replace the database, and were fuzzed by nothing:
    PUT /system/config, the .env writer, among them."""
    written = tmp_path / "left-out.toml"
    out = subprocess.run(
        ["python3", "-", str(CONFIG), str(written)], input=_left_out_reader(),
        capture_output=True, text=True, check=True,
    ).stdout.splitlines()
    left_out = [entry["include-name"] for entry in _configured() if entry.get("enabled") is False]

    assert sorted(out) == sorted(left_out) and "PUT /api/v1/system/config" in out
    system = [i for i, name in enumerate(out) if "/api/v1/system/" in name]
    assert system == list(range(len(out) - len(system), len(out))), out
    kept = tomllib.loads(written.read_text(encoding="utf-8"))["operations"]
    assert not [entry for entry in kept if "enabled" in entry]
    assert len(kept) == len(_configured()) - len(left_out)


def test_the_last_pass_logs_in_afresh_for_each_operation_and_names_it() -> None:
    text = HARNESS.read_text(encoding="utf-8")
    loop = text[text.index('for op in "${LEFT_OUT[@]}"; do') : text.index("bash scripts/e2e_host_shim.sh check")]
    assert '"/auth/login/totp"' in loop and "recovery_code" in loop
    assert '--include-name "$op"' in loop and "--checks not_a_server_error" in loop


# ── #2111: the waitlist's two public routes answer 404 unless LANDING_PAGE is on ────────────────
ZAP = REPO / ".github" / "workflows" / "zap-baseline.yml"


def test_the_fuzzed_backend_serves_the_waitlist_and_starts_no_landing() -> None:
    """POST /signups and GET /unsubscribe, the two public routes that had 500s, are fuzzed only with
    the landing on; its static server is kept off by a build path that does not exist, since it
    would take port 3100, which a running instance's landing may hold."""
    text = HARNESS.read_text(encoding="utf-8")
    assert re.search(r'^export LANDING_PAGE="true"$', text, re.M)
    assert re.search(r'^export LANDING_DIST_PATH="\$E2E_TMP/[^"]+"$', text, re.M)


def test_the_zap_backend_serves_the_waitlist_and_starts_no_landing() -> None:
    text = ZAP.read_text(encoding="utf-8")
    env_file = text[text.index("cat > .env <<EOF\n") : text.index("\n          EOF\n")]
    assert re.search(r"^\s+LANDING_PAGE=true$", env_file, re.M)
    assert re.search(r"^\s+LANDING_DIST_PATH=\$\(pwd\)/data/\S+$", env_file, re.M)
