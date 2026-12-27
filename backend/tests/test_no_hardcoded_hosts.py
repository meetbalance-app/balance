"""`scripts/check_no_hardcoded_hosts.py` knows the private ranges past RFC 1918, and reads every text
file (#1995).

Its address rule stopped at RFC 1918, so a Tailscale node (100.64.0.0/10), a link-local address,
an IPv6 unique-local address and a tailnet's MagicDNS name passed; the history sweep imports the
same pattern. It also skipped an SVG, any file named like itself and a file that is not UTF-8.
Every address here is assembled from parts: this file is scanned by the same checker.
"""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]


def _load():
    path = REPO_ROOT / "scripts" / "check_no_hardcoded_hosts.py"
    spec = importlib.util.spec_from_file_location("check_no_hardcoded_hosts", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


GATE = _load()


def _dot(*parts: int) -> str:
    return ".".join(str(p) for p in parts)


@pytest.mark.parametrize(
    "address",
    [
        _dot(100, 101, 102, 103),  # a Tailscale node, shared address space
        _dot(100, 64, 0, 9),
        _dot(100, 127, 255, 1),
        _dot(169, 254, 1, 1),  # IPv4 link-local
        "fd12" + ":3456:789a::1",  # IPv6 unique-local
        "http://[" + "fd00" + "::5]:8000",
        "fe80" + "::1c2:3",  # IPv6 link-local
        "box." + "tailnet-abc" + ".ts.net",  # a MagicDNS name
        _dot(192, 168, 1, 20),  # RFC 1918, as before
    ],
)
def test_a_private_address_outside_rfc1918_is_red(address: str) -> None:
    assert [f.rule_id for f in GATE._scan_line("docs/x.md", 1, f"reach it at {address}")] == ["private_ip"]


@pytest.mark.parametrize(
    "text",
    [
        _dot(100, 63, 1, 1),  # under shared address space
        _dot(100, 128, 0, 1),  # over it
        _dot(192, 0, 2, 10),  # RFC 5737, the documentation range
        "case $addr in fe" + "80:*) ;;",  # a prefix in a pattern, no address
        "<machine>.<tailnet>" + ".ts.net",  # the placeholder the docs write
        _dot(169, 254, 169, 254),  # every cloud's metadata address
        "fe" + "80::/10",  # the range itself
    ],
)
def test_a_documentation_or_well_known_address_stays_green(text: str) -> None:
    assert GATE._scan_line("docs/x.md", 1, f"see {text}") == []


def _planted_repo(tmp_path: Path, files: dict[str, bytes]) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    env = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null"}
    subprocess.run(["git", "init", "--quiet", str(repo)], check=True, capture_output=True, env=env)
    for name, data in files.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_bytes(data)
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True, capture_output=True, env=env)
    return repo


BOX = _dot(192, 168, 1, 20)


@pytest.mark.parametrize(
    ("name", "data"),
    [
        ("docs/diagram.svg", f"<svg><text>{BOX}</text></svg>\n".encode()),
        ("tools/check_no_hardcoded_hosts.py", f"HOST = '{BOX}'\n".encode()),
        ("backend/tests/fixtures/latin1.csv", f"Café;{BOX}\n".encode("latin-1")),
    ],
)
def test_an_svg_a_namesake_and_a_latin1_file_are_read(tmp_path: Path, name: str, data: bytes) -> None:
    repo = _planted_repo(tmp_path, {name: data})
    assert [(f.path, f.rule_id) for f in GATE.run_scan(repo)] == [(name, "private_ip")]


def test_the_checker_itself_is_still_skipped(tmp_path: Path) -> None:
    repo = _planted_repo(tmp_path, {GATE.SELF_PATH: f"HOST = '{BOX}'\n".encode()})
    assert GATE.run_scan(repo) == []


def test_every_well_known_address_is_one_the_rule_matches() -> None:
    """An entry the pattern would never match is a reason kept for nothing."""
    for address, why in GATE.WELL_KNOWN_ADDRESSES.items():
        assert why.strip()
        assert GATE.PRIVATE_IP_RE.fullmatch(address), address
