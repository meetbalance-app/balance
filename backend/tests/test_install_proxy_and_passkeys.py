"""The installer's HTTPS step never renames existing passkeys, and knows a proxy (#1814).

Production, measured on 30 September 2026: a reverse proxy in front does TLS, one passkey is
registered, `WEBAUTHN_RP_ID` and `WEBAUTHN_ORIGIN` are empty and `TLS_CERT_FILE` is absent. The app
takes the passkey name from the address the visitor comes in on, and that works. The installer of
#1764 would have made a local authority for `<hostname>.local` on that box and filled the empty
`WEBAUTHN_RP_ID` with that name, and the passkey would not have worked again.

These run the step itself, cut out of install.sh between two lines that stand in every version of
it, with the functions install.sh defines and stubs for what reaches outside a temp dir (the TLS
tool, systemctl, cp, install, hostname, the passkey count). They assert on the resulting `.env`,
on whether the TLS tool was asked for an authority, and on what the step says. The same tests run
against another copy of the installer when `INSTALL_SH_UNDER_TEST` names one: against the
installer on main before #1814, the production case fails.

What a real install does with a proxy and a passkey is asserted in a container by
`.github/workflows/install-test.yml` (the proxy-and-passkey job).
"""

from __future__ import annotations

import os
import re
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
INSTALL_SH = Path(os.environ.get("INSTALL_SH_UNDER_TEST") or REPO_ROOT / "install.sh")

STEP_START = 'log_step "HTTPS for the dashboard'
STEP_END = "systemctl enable balance.service balance-frontend.service"

# THE ONE TABLE OF WHAT COUNTS AS A PROXY OUTSIDE THE BOX: a value of TRUSTED_PROXY_IPS as the app
# sees it, and the entries that are not the box itself, in order. Loopback is `::1`, `::1/128`,
# `localhost` or an entry starting with `127.`; spaces around an entry and empty entries do not
# count. Any other reader of the same question is held to this same table.
PROXY_CASES: list[tuple[str, list[str]]] = [
    ("", []),
    ("127.0.0.1,::1", []),
    ("127.0.0.1,::1,192.0.2.10", ["192.0.2.10"]),
    ("192.0.2.10", ["192.0.2.10"]),
    (" 127.0.0.1 , ::1 ,  192.0.2.10 ", ["192.0.2.10"]),
    ("127.0.0.1,,::1,", []),
    (",,", []),
    ("   ", []),
    ("::1/128,localhost,127.0.0.53", []),
    ("127.0.0.0/8", []),
    ("127.0.0.1,::1,192.168.10.0/24", ["192.168.10.0/24"]),  # balance:allow-host — a synthetic LAN range
    ("127.0.0.1,::1,2001:db8::10", ["2001:db8::10"]),
    ("::1, fd00::/64 ,10.0.0.2", ["fd00::/64", "10.0.0.2"]),  # balance:allow-host — a synthetic address
    ("127.0.0.1,::1,192.0.2.10,198.51.100.7", ["192.0.2.10", "198.51.100.7"]),
]


#: Where install.sh's helpers end and its steps begin (#1894). The steps and the screen below them
#: are functions too since the whole installer runs from `main`; they stop and restart services,
#: which nothing in this harness may define, let alone run.
STEPS_MARKER = "# ── The six steps"


def _functions(text: str) -> str:
    """Every function install.sh defines over more than one line at the top level, as written,
    above its steps (the helpers a step calls)."""
    lines = text.splitlines()
    if any(line.startswith(STEPS_MARKER) for line in lines):
        lines = lines[: next(i for i, line in enumerate(lines) if line.startswith(STEPS_MARKER))]
    out: list[str] = []
    i = 0
    while i < len(lines):
        if re.fullmatch(r"[a-z_]+\(\) \{", lines[i]):
            end = lines.index("}", i + 1)
            out.extend(lines[i : end + 1])
            i = end + 1
        else:
            i += 1
    return "\n".join(out) + "\n"


def _step(text: str) -> str:
    lines = text.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith(STEP_START))
    end = next(i for i in range(start, len(lines)) if STEP_END in lines[i])
    return "\n".join(lines[start:end]) + "\n"


_TLS_TOOL = """#!/usr/bin/env bash
set -euo pipefail
echo "$*" >> {log}
cmd="$1"; shift
dir=""; name=""; new_ca=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --dir) dir="$2"; shift 2 ;;
    --name) name="${{name:-$2}}"; shift 2 ;;
    --new-ca) new_ca=1; shift ;;
    *) shift ;;
  esac
done
if [[ "$cmd" == ensure ]]; then
  mkdir -p "$dir"
  if [[ -n "$new_ca" || ! -f "$dir/names" ]]; then printf 'DNS:%s\\n' "$name" > "$dir/names"; fi
fi
"""


class Run:
    def __init__(self, env: str, tool: list[str], calls: list[str], out: str) -> None:
        self.env = env
        self.tool = tool
        self.calls = calls
        self.out = out

    @property
    def ca_requested(self) -> bool:
        return any(line.startswith("ensure") for line in self.tool)

    def value(self, key: str) -> str | None:
        found = [line.split("=", 1)[1] for line in self.env.splitlines() if line.startswith(f"{key}=")]
        assert len(found) <= 1, f"{key} is written {len(found)} times"
        return found[0] if found else None


def _run_step(
    tmp_path: Path,
    env: str,
    *,
    passkeys: int | None,
    new_ca: bool = False,
    existing_names: str | None = None,
) -> Run:
    """The step, against `env` as backend/.env; `passkeys` None is a count that cannot be read."""
    backend = tmp_path / "backend"
    backend.mkdir()
    (backend / ".env").write_text(env, encoding="utf-8")
    tls_dir = tmp_path / "tls"
    if existing_names is not None:
        tls_dir.mkdir()
        (tls_dir / "names").write_text(existing_names, encoding="utf-8")
    tool_log = tmp_path / "tool.log"
    calls_log = tmp_path / "calls.log"
    tool_log.touch()
    calls_log.touch()
    tool = tmp_path / "balance-local-tls"
    tool.write_text(_TLS_TOOL.format(log=tool_log), encoding="utf-8")
    tool.chmod(0o755)
    count = f"echo {passkeys}" if passkeys is not None else "return 1"
    text = INSTALL_SH.read_text(encoding="utf-8")
    script = (
        "set -euo pipefail\n"
        f"SUDO=''\nROOT_DIR='{tmp_path}/root'\nFROM_TREE='{tmp_path}/from-tree'\nBACKEND_DIR='{backend}'\n"
        "FRONTEND_HOST='192.0.2.35'\nFRONTEND_PORT='3000'\n"
        f"TLS_DIR='{tls_dir}'\nTLS_TOOL='{tool}'\nTLS_NAME=''\n"
        + _functions(text)
        + f"CALLS='{calls_log}'\n"
        + 'hostname() { case "${1:-}" in -I) echo "192.0.2.35 fe80::1" ;; *) echo home ;; esac; }\n'
        + 'install() { echo "install $*" >> "$CALLS"; }\n'
        + 'cp() { echo "cp $*" >> "$CALLS"; }\n'
        + 'systemctl() { echo "systemctl $*" >> "$CALLS"; [[ "${1:-}" != is-active ]]; }\n'
        + 'runuser() { echo "runuser $*" >> "$CALLS"; return 1; }\n'
        + f"passkeys_on_record() {{ {count}; }}\n"
        + _step(text)
    )
    environ = {k: v for k, v in os.environ.items() if not k.startswith("BALANCE_TLS_")}
    if new_ca:
        environ["BALANCE_TLS_NEW_CA"] = "1"
    done = subprocess.run(["bash", "-c", script], env=environ, cwd=tmp_path, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return Run(
        (backend / ".env").read_text(encoding="utf-8"),
        tool_log.read_text(encoding="utf-8").splitlines(),
        calls_log.read_text(encoding="utf-8").splitlines(),
        done.stdout,
    )


PRODUCTION = "SECRET_KEY=x\nWEBAUTHN_RP_ID=\nWEBAUTHN_ORIGIN=\nTRUSTED_PROXY_IPS=127.0.0.1,::1,192.0.2.10\n"
DIRECT = "SECRET_KEY=x\nWEBAUTHN_RP_ID=\nWEBAUTHN_ORIGIN=\nTRUSTED_PROXY_IPS=127.0.0.1,::1\n"


def test_production_behind_a_proxy_with_a_passkey_keeps_its_name_and_no_local_tls(tmp_path: Path) -> None:
    """The acceptance case of #1814: red on the installer of #1764, which made an authority for
    `home.local` here and wrote that name over the empty passkey name."""
    run = _run_step(tmp_path, PRODUCTION, passkeys=1)
    assert run.value("WEBAUTHN_RP_ID") == "" and run.value("WEBAUTHN_ORIGIN") == "", run.env
    assert run.value("TLS_CERT_FILE") == "", run.env
    assert run.value("TLS_KEY_FILE") == "" and run.value("TLS_CA_FILE") == "", run.env
    assert not run.ca_requested, run.tool
    # Everything else in the file is as it was: the three certificate lines more, and nothing changed.
    tls_lines = ("TLS_CERT_FILE=", "TLS_KEY_FILE=", "TLS_CA_FILE=")
    assert [line for line in run.env.splitlines() if line and not line.startswith(tls_lines)] == [
        line for line in PRODUCTION.splitlines() if line
    ]
    assert not any("balance-tls-renew" in call for call in run.calls), run.calls
    assert "through a proxy, 192.0.2.10" in run.out, run.out
    assert "HTTPS: the proxy" in run.out, run.out


def test_a_later_run_behind_the_proxy_does_the_same(tmp_path: Path) -> None:
    (tmp_path / "first").mkdir()
    (tmp_path / "again").mkdir()
    first = _run_step(tmp_path / "first", PRODUCTION, passkeys=1)
    again = _run_step(tmp_path / "again", first.env, passkeys=1)
    assert again.env == first.env and not again.ca_requested


@pytest.mark.parametrize("passkeys", [0, 1])
def test_behind_a_proxy_the_passkey_name_stays_empty(tmp_path: Path, passkeys: int) -> None:
    """With zero passkeys too: the installer of 2d3626eb4 filled the empty name with `home.local`
    here, and a second run must not do it either."""
    (tmp_path / "first").mkdir()
    (tmp_path / "again").mkdir()
    first = _run_step(tmp_path / "first", PRODUCTION, passkeys=passkeys)
    again = _run_step(tmp_path / "again", first.env, passkeys=passkeys)
    for run in (first, again):
        assert run.value("WEBAUTHN_RP_ID") == "" and run.value("WEBAUTHN_ORIGIN") == "", run.env
        assert not run.ca_requested, run.tool


def test_directly_with_a_passkey_https_comes_on_and_the_name_stays_empty(tmp_path: Path) -> None:
    run = _run_step(tmp_path, DIRECT, passkeys=1)
    assert run.ca_requested, run.tool
    assert run.value("TLS_CERT_FILE") == f"{tmp_path}/tls/server.crt"
    assert run.value("TLS_KEY_FILE") == f"{tmp_path}/tls/server.key"
    assert run.value("TLS_CA_FILE") == f"{tmp_path}/tls/ca.crt"
    assert run.value("WEBAUTHN_RP_ID") == "" and run.value("WEBAUTHN_ORIGIN") == "", run.env
    assert "systemctl enable --now balance-tls-renew.timer" in run.calls
    assert "Reached: directly" in run.out, run.out
    assert "HTTPS: this box, with its own certificate for home.local" in run.out, run.out
    assert "Passkey name: left empty, because 1 passkey exists" in run.out, run.out


def test_directly_with_passkeys_the_summary_counts_them(tmp_path: Path) -> None:
    run = _run_step(tmp_path, DIRECT, passkeys=3)
    assert run.value("WEBAUTHN_RP_ID") == ""
    assert "left empty, because 3 passkeys exist" in run.out, run.out


def test_directly_with_no_passkeys_the_name_is_the_certificates(tmp_path: Path) -> None:
    run = _run_step(tmp_path, DIRECT, passkeys=0)
    assert run.ca_requested
    assert run.value("WEBAUTHN_RP_ID") == "home.local", run.env
    assert run.value("WEBAUTHN_ORIGIN") == ""
    assert "Passkey name: set to home.local" in run.out, run.out


def test_the_name_is_the_one_the_authority_carries(tmp_path: Path) -> None:
    # An authority made earlier for another name keeps that name; the passkey name follows it.
    run = _run_step(tmp_path, DIRECT, passkeys=0, existing_names="DNS:older.local\nIP:192.0.2.35\n")
    assert run.value("WEBAUTHN_RP_ID") == "older.local", run.env


def test_a_fresh_env_with_no_proxy_line_is_reached_directly(tmp_path: Path) -> None:
    run = _run_step(tmp_path, "SECRET_KEY=x\nWEBAUTHN_RP_ID=\n", passkeys=0)
    assert run.ca_requested and run.value("WEBAUTHN_RP_ID") == "home.local"


def test_a_count_that_cannot_be_read_fills_nothing(tmp_path: Path) -> None:
    run = _run_step(tmp_path, DIRECT, passkeys=None)
    assert run.ca_requested
    assert run.value("WEBAUTHN_RP_ID") == "", run.env
    assert "left empty, because the number of passkeys could not be read" in run.out, run.out


@pytest.mark.parametrize(
    ("proxy", "passkeys"),
    [("127.0.0.1,::1,192.0.2.10", 1), ("127.0.0.1,::1,192.0.2.10", 0), ("127.0.0.1,::1", 1), ("127.0.0.1,::1", 0), ("127.0.0.1,::1", None)],
)
def test_an_operators_passkey_name_stays_in_every_case(tmp_path: Path, proxy: str, passkeys: int | None) -> None:
    env = f"SECRET_KEY=x\nWEBAUTHN_RP_ID=balance.example.org\nWEBAUTHN_ORIGIN=https://balance.example.org\nTRUSTED_PROXY_IPS={proxy}\n"
    run = _run_step(tmp_path, env, passkeys=passkeys)
    assert run.value("WEBAUTHN_RP_ID") == "balance.example.org", run.env
    assert run.value("WEBAUTHN_ORIGIN") == "https://balance.example.org", run.env
    assert "Passkey name: kept: balance.example.org" in run.out, run.out


@pytest.mark.parametrize("passkeys", [0, 1])
@pytest.mark.parametrize("empty", ["", '""', "''"])  # quoted is empty too, as systemd reads it (#1997)
def test_an_explicit_empty_tls_cert_file_keeps_local_tls_off(tmp_path: Path, passkeys: int, empty: str) -> None:
    env = DIRECT + f"TLS_CERT_FILE={empty}\n"
    run = _run_step(tmp_path, env, passkeys=passkeys)
    assert not run.ca_requested, run.tool
    assert run.value("TLS_CERT_FILE") == "" and run.value("WEBAUTHN_RP_ID") == "", run.env
    assert not any("balance-tls-renew" in call for call in run.calls), run.calls


def test_an_operators_own_certificate_stays_behind_a_proxy(tmp_path: Path) -> None:
    env = PRODUCTION + "TLS_CERT_FILE=/etc/ssl/balance/own.crt\n"
    run = _run_step(tmp_path, env, passkeys=1)
    assert run.value("TLS_CERT_FILE") == "/etc/ssl/balance/own.crt", run.env
    assert not run.ca_requested
    assert run.value("WEBAUTHN_RP_ID") == ""


def test_a_new_authority_is_a_new_name_and_says_what_it_costs(tmp_path: Path) -> None:
    run = _run_step(tmp_path, DIRECT, passkeys=2, new_ca=True, existing_names="DNS:older.local\n")
    assert any(line.startswith("ensure") and "--new-ca" in line for line in run.tool), run.tool
    assert run.value("WEBAUTHN_RP_ID") == "home.local", run.env
    assert "WARNING: passkeys now work under home.local only" in run.out, run.out
    assert "(2 here) stop working" in run.out, run.out


def test_a_new_authority_with_no_passkeys_warns_about_nothing(tmp_path: Path) -> None:
    run = _run_step(tmp_path, DIRECT, passkeys=0, new_ca=True)
    assert run.value("WEBAUTHN_RP_ID") == "home.local"
    assert "WARNING" not in run.out, run.out


def test_a_new_authority_is_not_made_behind_a_proxy(tmp_path: Path) -> None:
    run = _run_step(tmp_path, PRODUCTION, passkeys=1, new_ca=True)
    assert not run.ca_requested and run.value("WEBAUTHN_RP_ID") == ""
    assert "no authority is made" in run.out, run.out


# ── a name the installer wrote, behind a proxy listed later (#2083) ─────────────────────────────
#
# A first install is reached directly: the proxy's address goes into TRUSTED_PROXY_IPS only after
# it, as the closing box says, so that run writes the certificate's name. Behind the proxy the
# name stays empty (the owner's decision of 5 October 2026), so a later run empties the name it
# wrote itself while there are no passkeys. Its own name is the one its authority carries.

PROXY_LATER = "TRUSTED_PROXY_IPS=127.0.0.1,::1,192.0.2.10"


def _first_install_then_the_proxy(tmp_path: Path) -> tuple[str, str]:
    """The `.env` and the authority's names after a first install reached directly, with the
    proxy's address added to TRUSTED_PROXY_IPS afterwards."""
    (tmp_path / "first").mkdir()
    first = _run_step(tmp_path / "first", DIRECT, passkeys=0)
    assert first.value("WEBAUTHN_RP_ID") == "home.local", first.env
    names = (tmp_path / "first" / "tls" / "names").read_text(encoding="utf-8")
    return first.env.replace("TRUSTED_PROXY_IPS=127.0.0.1,::1", PROXY_LATER), names


def test_the_installers_own_name_is_emptied_once_a_proxy_is_listed(tmp_path: Path) -> None:
    env, names = _first_install_then_the_proxy(tmp_path)
    (tmp_path / "again").mkdir()
    run = _run_step(tmp_path / "again", env, passkeys=0, existing_names=names)
    assert run.value("WEBAUTHN_RP_ID") == "" and run.value("WEBAUTHN_ORIGIN") == "", run.env
    assert not run.ca_requested, run.tool
    assert "Passkey name: emptied: home.local was this installer's own" in run.out, run.out
    # A run after it finds an empty name and leaves it so.
    (tmp_path / "third").mkdir()
    third = _run_step(tmp_path / "third", run.env, passkeys=0, existing_names=names)
    assert third.env == run.env, third.env


@pytest.mark.parametrize("passkeys", [1, None])
def test_the_installers_own_name_stays_once_a_passkey_may_use_it(tmp_path: Path, passkeys: int | None) -> None:
    """Rule 1 of #1814 goes first: a passkey, or a count that cannot be read, keeps every name."""
    env, names = _first_install_then_the_proxy(tmp_path)
    (tmp_path / "again").mkdir()
    run = _run_step(tmp_path / "again", env, passkeys=passkeys, existing_names=names)
    assert run.value("WEBAUTHN_RP_ID") == "home.local", run.env
    assert "Passkey name: kept: home.local" in run.out, run.out


@pytest.mark.parametrize("name", ["balance.example.org", "home.lan", "home.local.example"])
def test_an_operators_name_stays_behind_the_proxy_with_no_passkeys(tmp_path: Path, name: str) -> None:
    env, names = _first_install_then_the_proxy(tmp_path)
    env = env.replace("WEBAUTHN_RP_ID=home.local", f"WEBAUTHN_RP_ID={name}")
    (tmp_path / "again").mkdir()
    run = _run_step(tmp_path / "again", env, passkeys=0, existing_names=names)
    assert run.value("WEBAUTHN_RP_ID") == name, run.env
    assert f"Passkey name: kept: {name}" in run.out, run.out


def test_a_name_with_no_authority_to_compare_it_with_stays(tmp_path: Path) -> None:
    """Without the authority's names the installer cannot tell its own name from an operator's."""
    env = PRODUCTION.replace("WEBAUTHN_RP_ID=", "WEBAUTHN_RP_ID=home.local")
    run = _run_step(tmp_path, env, passkeys=0)
    assert run.value("WEBAUTHN_RP_ID") == "home.local", run.env


# An origin on the installer's own name goes with it (#2166, item 11): `_request_origin` answers a
# set WEBAUTHN_ORIGIN before anything else, so with the name emptied and the origin left on
# https://home.local:3000 a registration through the domain failed at its verify.


@pytest.mark.parametrize(
    "origin", ["https://home.local:3000", "https://home.local", "HTTPS://Home.Local:3000/"]
)
def test_an_origin_on_the_installers_own_name_is_emptied_with_it(tmp_path: Path, origin: str) -> None:
    """The issue's proof: the name and the origin on the installer's own name, a proxy listed, no
    passkeys: both lines empty afterwards."""
    env, names = _first_install_then_the_proxy(tmp_path)
    env = env.replace("WEBAUTHN_ORIGIN=", f"WEBAUTHN_ORIGIN={origin}")
    (tmp_path / "again").mkdir()
    run = _run_step(tmp_path / "again", env, passkeys=0, existing_names=names)
    assert run.value("WEBAUTHN_RP_ID") == "" and run.value("WEBAUTHN_ORIGIN") == "", run.env


def test_an_origin_an_earlier_run_left_on_the_own_name_goes_too(tmp_path: Path) -> None:
    """A run before this one emptied the name and left the origin: the next run empties it."""
    env, names = _first_install_then_the_proxy(tmp_path)
    env = env.replace("WEBAUTHN_RP_ID=home.local", "WEBAUTHN_RP_ID=").replace(
        "WEBAUTHN_ORIGIN=", "WEBAUTHN_ORIGIN=https://home.local:3000"
    )
    (tmp_path / "again").mkdir()
    run = _run_step(tmp_path / "again", env, passkeys=0, existing_names=names)
    assert run.value("WEBAUTHN_RP_ID") == "" and run.value("WEBAUTHN_ORIGIN") == "", run.env


@pytest.mark.parametrize("passkeys", [1, None])
def test_an_origin_on_the_own_name_stays_once_a_passkey_may_use_it(
    tmp_path: Path, passkeys: int | None
) -> None:
    env, names = _first_install_then_the_proxy(tmp_path)
    env = env.replace("WEBAUTHN_ORIGIN=", "WEBAUTHN_ORIGIN=https://home.local:3000")
    (tmp_path / "again").mkdir()
    run = _run_step(tmp_path / "again", env, passkeys=passkeys, existing_names=names)
    assert run.value("WEBAUTHN_RP_ID") == "home.local", run.env
    assert run.value("WEBAUTHN_ORIGIN") == "https://home.local:3000", run.env


@pytest.mark.parametrize(
    ("name", "origin"),
    [
        ("home.local", "https://balance.example.org"),
        ("balance.example.org", "https://home.local:3000"),
        ("home.local", "https://home.local.example"),
    ],
)
def test_an_operators_origin_or_name_keeps_the_origin(tmp_path: Path, name: str, origin: str) -> None:
    """An origin on another host is an operator's; so is one beside an operator's name."""
    env, names = _first_install_then_the_proxy(tmp_path)
    env = env.replace("WEBAUTHN_RP_ID=home.local", f"WEBAUTHN_RP_ID={name}").replace(
        "WEBAUTHN_ORIGIN=", f"WEBAUTHN_ORIGIN={origin}"
    )
    (tmp_path / "again").mkdir()
    run = _run_step(tmp_path / "again", env, passkeys=0, existing_names=names)
    assert run.value("WEBAUTHN_ORIGIN") == origin, run.env


def test_the_installers_own_name_directly_reached_stays(tmp_path: Path) -> None:
    """Without a proxy outside the box the name is what passkeys need there (rule 3)."""
    env, names = _first_install_then_the_proxy(tmp_path)
    env = env.replace(PROXY_LATER, "TRUSTED_PROXY_IPS=127.0.0.1,::1")
    (tmp_path / "again").mkdir()
    run = _run_step(tmp_path / "again", env, passkeys=0, existing_names=names)
    assert run.value("WEBAUTHN_RP_ID") == "home.local", run.env


def _proxies(tmp_path: Path, env: str | None) -> list[str]:
    backend = tmp_path / "backend"
    backend.mkdir(exist_ok=True)
    if env is not None:
        (backend / ".env").write_text(env, encoding="utf-8")
    script = f"set -euo pipefail\nSUDO=''\nBACKEND_DIR='{backend}'\n" + _functions(
        INSTALL_SH.read_text(encoding="utf-8")
    ) + "proxies_outside_the_box\n"
    done = subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=True)
    return done.stdout.splitlines()


@pytest.mark.parametrize(("value", "expected"), PROXY_CASES)
def test_proxies_outside_the_box(tmp_path: Path, value: str, expected: list[str]) -> None:
    assert _proxies(tmp_path, f"SECRET_KEY=x\nTRUSTED_PROXY_IPS={value}\nEXPOSE_HOST=0.0.0.0\n") == expected


@pytest.mark.parametrize(
    ("env", "expected"),
    [
        (None, []),
        ("SECRET_KEY=x\n", []),
        ('TRUSTED_PROXY_IPS="127.0.0.1,::1,192.0.2.10"\n', ["192.0.2.10"]),
        ("TRUSTED_PROXY_IPS='192.0.2.10'\n", ["192.0.2.10"]),
        ("TRUSTED_PROXY_IPS=127.0.0.1,::1 # the box only\n", []),
        ("TRUSTED_PROXY_IPS=192.0.2.10\nTRUSTED_PROXY_IPS=127.0.0.1,::1\n", []),
        ("TRUSTED_PROXY_IPS=127.0.0.1,::1,192.0.2.10\r\n", ["192.0.2.10"]),
        ("# TRUSTED_PROXY_IPS=192.0.2.10\n", []),
    ],
)
def test_the_line_is_read_as_the_backend_reads_it(tmp_path: Path, env: str | None, expected: list[str]) -> None:
    assert _proxies(tmp_path, env) == expected


# ── The passkey count, against real SQLite files ──────────────────────────────────────────────


def _database(path: Path, rows: int, *, table: bool = True) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as db:
        if table:
            db.execute("CREATE TABLE auth_webauthn_credentials (id INTEGER PRIMARY KEY, credential_id TEXT)")
            db.executemany("INSERT INTO auth_webauthn_credentials (credential_id) VALUES (?)", [(f"c{i}",) for i in range(rows)])
        else:
            db.execute("CREATE TABLE something_else (id INTEGER PRIMARY KEY)")
    db.close()


def _count(tmp_path: Path, env: str | None) -> tuple[int, str, str]:
    """passkeys_on_record from install.sh, with runuser stubbed to run the command it is given."""
    backend = tmp_path / "backend"
    (backend / ".venv" / "bin").mkdir(parents=True, exist_ok=True)
    python = backend / ".venv" / "bin" / "python"
    if not python.exists():
        python.symlink_to(sys.executable)
    if env is not None:
        (backend / ".env").write_text(env, encoding="utf-8")
    calls = tmp_path / "calls.log"
    script = (
        f"set -euo pipefail\nSUDO=''\nBACKEND_DIR='{backend}'\n"
        + _functions(INSTALL_SH.read_text(encoding="utf-8"))
        # setsid starts a program, not the function below (that it detaches is #2733's test).
        + 'setsid() { [ "$1" = -w ] || return 2; shift; "$@"; }\n'
        + f'runuser() {{ echo "runuser $*" >> \'{calls}\'; while [[ "$1" != -- ]]; do shift; done; shift; "$@"; }}\n'
        + "passkeys_on_record\n"
    )
    done = subprocess.run(["bash", "-c", script], capture_output=True, text=True, cwd=tmp_path)
    return done.returncode, done.stdout.strip(), calls.read_text(encoding="utf-8") if calls.exists() else ""


def test_no_database_yet_is_zero_passkeys(tmp_path: Path) -> None:
    code, out, calls = _count(tmp_path, "SECRET_KEY=x\n")
    assert (code, out) == (0, "0")
    assert "runuser -u balance -- " in calls, calls


def test_the_default_database_is_counted_read_only(tmp_path: Path) -> None:
    db = tmp_path / "backend" / "data" / "balance.db"
    _database(db, 1)
    before = (db.read_bytes(), db.stat().st_mtime_ns)
    code, out, _ = _count(tmp_path, None)
    assert (code, out) == (0, "1")
    assert (db.read_bytes(), db.stat().st_mtime_ns) == before
    assert sorted(p.name for p in db.parent.iterdir()) == ["balance.db"]


def test_the_database_database_url_names_is_counted(tmp_path: Path) -> None:
    elsewhere = tmp_path / "elsewhere" / "ledger.db"
    _database(elsewhere, 2)
    _database(tmp_path / "backend" / "data" / "balance.db", 5)
    code, out, _ = _count(tmp_path, f"DATABASE_URL=sqlite+aiosqlite:///{elsewhere}\n")
    assert (code, out) == (0, "2")


def test_a_relative_database_url_is_the_services_from_backend(tmp_path: Path) -> None:
    _database(tmp_path / "backend" / "data" / "other.db", 3)
    code, out, _ = _count(tmp_path, 'DATABASE_URL="sqlite+aiosqlite:///./data/other.db"\n')
    assert (code, out) == (0, "3")


@pytest.mark.parametrize(
    "env",
    [
        "DATABASE_URL=postgresql+asyncpg://balance@db/balance\n",
        None,  # a database without the table
    ],
)
def test_a_count_that_cannot_be_read_prints_nothing_and_fails(tmp_path: Path, env: str | None) -> None:
    if env is None:
        _database(tmp_path / "backend" / "data" / "balance.db", 0, table=False)
    code, out, _ = _count(tmp_path, env)
    assert code != 0 and out == ""


# ── the certificate lines go together (the demo server, 30 September 2026) ─────────────────────
#
# A box that had local TLS and sits behind a proxy ended with TLS_CERT_FILE empty and TLS_KEY_FILE
# and TLS_CA_FILE still naming the old files; the frontend refuses that pair ("set together, or both
# left empty") and restarts forever. When local TLS goes off, all three go off together; the last
# line of a name is the one the app reads, so a duplicate is judged by its last line.


def _lines(env: str, key: str) -> list[str]:
    return [line.split("=", 1)[1] for line in env.splitlines() if line.startswith(f"{key}=")]


def _installer_trio(tls: Path) -> str:
    return f"TLS_CERT_FILE={tls}/server.crt\nTLS_KEY_FILE={tls}/server.key\nTLS_CA_FILE={tls}/ca.crt\n"


def _all_off(env: str) -> bool:
    return all(_lines(env, key) and set(_lines(env, key)) == {""} for key in ("TLS_CERT_FILE", "TLS_KEY_FILE", "TLS_CA_FILE"))


def test_the_demo_server_behind_a_proxy_empties_all_three(tmp_path: Path) -> None:
    """The shape measured on the demo server: the installer's own three lines from an earlier run,
    and an empty TLS_CERT_FILE after them."""
    env = PRODUCTION + _installer_trio(tmp_path / "tls") + "TLS_CERT_FILE=\n"
    run = _run_step(tmp_path, env, passkeys=1)
    assert _all_off(run.env), run.env
    assert not run.ca_requested
    assert "HTTPS: the proxy" in run.out, run.out


def test_behind_a_proxy_a_key_and_authority_without_a_certificate_go_too(tmp_path: Path) -> None:
    tls = tmp_path / "tls"
    env = PRODUCTION + f"TLS_KEY_FILE={tls}/server.key\nTLS_CA_FILE={tls}/ca.crt\n"
    run = _run_step(tmp_path, env, passkeys=0)
    assert _all_off(run.env), run.env


def test_behind_a_proxy_local_tls_an_earlier_run_set_up_stays_whole(tmp_path: Path) -> None:
    """A proxy may forward to the box's own HTTPS (docs/self-hosting/expose.md): the three lines an
    earlier run wrote stay together, and nothing is made anew."""
    tls = tmp_path / "tls"
    run = _run_step(tmp_path, PRODUCTION + _installer_trio(tls), passkeys=1)
    assert _lines(run.env, "TLS_CERT_FILE") == [f"{tls}/server.crt"], run.env
    assert _lines(run.env, "TLS_KEY_FILE") == [f"{tls}/server.key"], run.env
    assert _lines(run.env, "TLS_CA_FILE") == [f"{tls}/ca.crt"], run.env
    assert not run.ca_requested
    assert "WARNING" not in run.out, run.out


def test_an_explicit_empty_certificate_takes_the_key_and_authority_with_it(tmp_path: Path) -> None:
    tls = tmp_path / "tls"
    env = DIRECT + f"TLS_KEY_FILE={tls}/server.key\nTLS_CA_FILE={tls}/ca.crt\nTLS_CERT_FILE=\n"
    run = _run_step(tmp_path, env, passkeys=0)
    assert _all_off(run.env), run.env
    assert not run.ca_requested


def test_an_operators_own_pair_behind_a_proxy_stays_whole(tmp_path: Path) -> None:
    own = "TLS_CERT_FILE=/etc/ssl/balance/own.crt\nTLS_KEY_FILE=/etc/ssl/balance/own.key\nTLS_CA_FILE=\n"
    run = _run_step(tmp_path, PRODUCTION + own, passkeys=1)
    assert _lines(run.env, "TLS_CERT_FILE") == ["/etc/ssl/balance/own.crt"], run.env
    assert _lines(run.env, "TLS_KEY_FILE") == ["/etc/ssl/balance/own.key"], run.env
    assert "WARNING" not in run.out, run.out


def test_a_half_pair_the_installer_does_not_own_is_named(tmp_path: Path) -> None:
    """An operator's certificate with no key: left as the operator wrote it, and said out loud,
    because the frontend will not start on it."""
    run = _run_step(tmp_path, PRODUCTION + "TLS_CERT_FILE=/etc/ssl/balance/own.crt\n", passkeys=1)
    assert _lines(run.env, "TLS_CERT_FILE") == ["/etc/ssl/balance/own.crt"], run.env
    assert "WARNING: TLS_CERT_FILE and TLS_KEY_FILE" in run.out, run.out
