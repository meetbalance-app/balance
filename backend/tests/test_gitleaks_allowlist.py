"""gitleaks exempts the test fixtures by VALUE, never the test directory (#1617).

`backend/tests/.*` sat in the path allowlist of `.gitleaks.toml`, against that file's own rule
(prefer value regexes over path allowlists), so a real PEM or API key pasted into a test passed the
commit hook, the preflight and CI's full-history scan alike. The fixtures are listed by value now.
These tests keep a path entry from coming back and keep a value entry from swallowing a real key;
`scripts/check_secret_shapes.sh` measures the same with gitleaks itself, and the last test keeps
that script in the one CI job that has a gitleaks to measure with.
"""

from __future__ import annotations

import hashlib
import random
import re
import string
import tomllib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIG = REPO_ROOT / ".gitleaks.toml"
CI = REPO_ROOT / ".github" / "workflows" / "ci.yml"


def _allowlist() -> dict[str, list[str]]:
    allowlist: dict[str, list[str]] = tomllib.loads(CONFIG.read_text(encoding="utf-8"))["allowlist"]
    return allowlist


def _pem_line(edge: str) -> str:
    # Assembled, so this file holds no PEM header for the scanners to report.
    return f"-----{edge} PRIVATE KEY-----"


def _real_looking() -> list[str]:
    # From a fixed seed, like check_secret_shapes.sh: the same values every run, none in the file.
    rng = random.Random("test_gitleaks_allowlist")
    b64 = "".join(rng.choice(string.ascii_letters + string.digits + "+/") for _ in range(200))
    body = "".join(rng.choice(string.ascii_letters + string.digits + "-_") for _ in range(95))
    return [
        hashlib.sha256(b"a SECRET_KEY").hexdigest(),  # `openssl rand -hex 32`
        hashlib.sha256(b"an older key").hexdigest()[:48],
        "sk-ant-api03-" + body,
        f"{_pem_line('BEGIN')}\n{b64}\n{_pem_line('END')}",
        # A real key pasted as adjacent string literals, the way the PEM fixture is written.
        f'{_pem_line("BEGIN")}\\n"\n    "{b64}\\n"\n    "{_pem_line("END")}',
    ]


def test_no_path_entry_covers_the_test_tree() -> None:
    probe = "backend/tests/test_settings.py"
    assert [pattern for pattern in _allowlist()["paths"] if re.search(pattern, probe)] == []


def test_no_value_entry_swallows_a_real_key() -> None:
    swallowed = [
        pattern
        for pattern in _allowlist()["regexes"]
        for value in _real_looking()
        if re.search(pattern, value)
    ]
    assert swallowed == []


def test_the_shape_check_runs_in_the_job_that_installs_gitleaks() -> None:
    # Without the binary the script measures nothing. It printed SKIP and exited 0 — a green step in
    # a job that installs none, which is where it sat until #1617 — and since #1592 it exits 66,
    # red there. Either way it belongs in the job that has a gitleaks to measure with.
    ci = CI.read_text(encoding="utf-8")
    jobs = re.finditer(r"^  ([\w-]+):[ \t]*\n(.*?)(?=^  [\w-]+:[ \t]*$|\Z)", ci, flags=re.M | re.S)
    running = [job for job in jobs if "scripts/check_secret_shapes.sh" in job.group(2)]
    assert running, "no ci.yml job runs scripts/check_secret_shapes.sh"
    for job in running:
        assert re.search(r"releases/download/v[\d.]+/gitleaks_", job.group(2)), job.group(1)
