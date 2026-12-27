"""The installer's HTTPS step (#1764), run from install.sh itself.

What a fresh install ends with — a local CA, a certificate for the box's name, HTTPS answering on
the LAN port — is asserted on a real install in `.github/workflows/install-test.yml`. These hold
the pieces that decide it: which name the certificate carries (a name, never an address, because a
browser refuses an address as a passkey's relying party), where the step sits (after the frontend's
user exists, before the services restart), and that an operator who turned local TLS off stays off.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
INSTALL_SH = REPO_ROOT / "install.sh"


def _function(name: str) -> str:
    lines = INSTALL_SH.read_text(encoding="utf-8").splitlines()
    start = lines.index(f"{name}() {{")
    end = next(i for i in range(start + 1, len(lines)) if lines[i] == "}")
    return "\n".join(lines[start : end + 1]) + "\n"


def _tls_name(host: str, *, tls_name: str | None = None, hostname: str = "home") -> str:
    env = {k: v for k, v in os.environ.items() if k != "BALANCE_TLS_NAME"}
    if tls_name is not None:
        env["BALANCE_TLS_NAME"] = tls_name
    script = f'hostname() {{ echo "{hostname}"; }}\n' + _function("tls_name_for") + f'tls_name_for "{host}"\n'
    return subprocess.run(["bash", "-c", script], env=env, capture_output=True, text=True, check=True).stdout.strip()


def test_an_address_is_never_the_certificates_name() -> None:
    assert _tls_name("192.0.2.35") == "home.local"
    assert _tls_name("2001:db8::35") == "home.local"


def test_a_name_the_dashboard_is_announced_on_is_kept() -> None:
    assert _tls_name("ci.local") == "ci.local"
    assert _tls_name("balance.lan") == "balance.lan"


def test_the_operator_names_it_when_they_want_to() -> None:
    assert _tls_name("192.0.2.35", tls_name="balance.thuis.example") == "balance.thuis.example"


def test_a_host_called_localhost_gets_a_name_a_device_can_use() -> None:
    assert _tls_name("192.0.2.35", hostname="localhost") == "balance.local"


def _index(text: str, needle: str) -> int:
    assert needle in text, needle
    return text.index(needle)


def test_the_step_runs_after_the_frontends_user_exists_and_before_the_restart() -> None:
    text = INSTALL_SH.read_text(encoding="utf-8")
    hardening = _index(text, 'bash "$ROOT_DIR/scripts/migrate_to_hardened_service.sh"')
    ensure = _index(text, '"$TLS_TOOL" ensure')
    restart = _index(text, "systemctl restart balance.service balance-frontend.service")
    assert hardening < ensure < restart


def test_the_root_run_tool_is_a_root_owned_copy() -> None:
    text = INSTALL_SH.read_text(encoding="utf-8")
    assert 'install -m 0755 -o root -g root "$FROM_TREE/scripts/local_tls.sh" "$TLS_TOOL"' in text
    assert 'TLS_TOOL="/usr/local/sbin/balance-local-tls"' in text
    assert "--key-group balance-frontend" in text


def test_the_settings_are_written_only_where_missing_so_off_stays_off() -> None:
    text = INSTALL_SH.read_text(encoding="utf-8")
    assert "elif env_set_empty TLS_CERT_FILE; then" in text
    for key in ("TLS_CERT_FILE", "TLS_KEY_FILE", "TLS_CA_FILE"):
        assert f'env_after_hardening if-missing "$BACKEND_DIR/.env" "{key}"' in text
        assert f'env_after_hardening set "$BACKEND_DIR/.env" "{key}"' not in text
        assert f'set_or_append_env "$BACKEND_DIR/.env" "{key}"' not in text
    # The one overwrite of these lines empties all three together, and writes nothing else (the demo
    # server, 30 September 2026: a certificate line off and its key still on stops the frontend).
    off = text[_index(text, "local_tls_off() {") : _index(text, "local_tls_off() {") + 200]
    assert "for key in TLS_CERT_FILE TLS_KEY_FILE TLS_CA_FILE; do" in off
    assert 'env_after_hardening set "$BACKEND_DIR/.env" "$key" ""' in off
    assert text.count('env_after_hardening set "$BACKEND_DIR/.env" "$key"') == 1


def test_the_renewal_timer_is_installed() -> None:
    text = INSTALL_SH.read_text(encoding="utf-8")
    assert "systemctl enable --now balance-tls-renew.timer" in text
    # From root's copy taken before the hardening step hands the tree over (#2190).
    assert '"$FROM_TREE/deploy/systemd/balance-tls-renew.service"' in text


def test_passkeys_are_bound_to_the_name_on_the_certificate() -> None:
    """A device on the LAN enrols its passkey for the certificate's name (#1764).

    The backend is told the visitor's address by the server in front of it, and then does not take
    the forwarded host from a visitor off the box: without a stated relying party it derived the
    loopback address, which a browser refuses (measured through the local proof, a visitor at a LAN
    address, 29 September 2026). The installer states it where missing while there are no passkeys
    yet — and anew only when the operator asks for a new authority, which is a new name. When it
    may, run against a proxy and existing passkeys, is `test_install_proxy_and_passkeys.py` (#1814).
    """
    text = INSTALL_SH.read_text(encoding="utf-8")
    tls_on = text[_index(text, 'TLS_NAME="$(tls_name_for "$FRONTEND_HOST")"') : _index(text, "${SUDO} systemctl enable --now balance-tls-renew.timer")]
    # The name the certificate carries, read back after the tool ran, not the one asked for.
    read_back = _index(tls_on, """TLS_NAME="$(sed -n '/^DNS:/{s///p;q}' "$TLS_DIR/names")\"""")
    assert _index(tls_on, '"$TLS_TOOL" ensure') < read_back
    new_ca = re.search(
        r'if \[\[ -n "\$\{BALANCE_TLS_NEW_CA:-\}" \]\]; then\s+'
        r'env_after_hardening set "\$BACKEND_DIR/\.env" "WEBAUTHN_RP_ID" "\$TLS_NAME"',
        tls_on,
    )
    no_passkeys = re.search(
        r'elif \[\[ "\$TLS_PASSKEYS" == 0 \]\]; then\s+'
        r'env_after_hardening if-missing "\$BACKEND_DIR/\.env" "WEBAUTHN_RP_ID" "\$TLS_NAME"',
        tls_on,
    )
    assert new_ca and no_passkeys, "the relying party is not stated for the certificate's name"
    assert read_back < new_ca.start() < no_passkeys.start()
    assert tls_on.count('"WEBAUTHN_RP_ID"') == 2, "the relying party is written somewhere else as well"


def test_after_the_hardening_step_env_is_reached_through_sudo() -> None:
    """The hardening step leaves backend/.env to the service user (0600); the installer is run by a
    sudo-capable user as well as by root (install.md), so every read and write of it after that
    step goes through `${SUDO}` — a plain one fails there and stops the install half-way."""
    text = INSTALL_SH.read_text(encoding="utf-8")
    after = text[_index(text, 'bash "$ROOT_DIR/scripts/migrate_to_hardened_service.sh"') :]
    for line in after.splitlines():
        if '"$BACKEND_DIR/.env"' in line and not line.lstrip().startswith("#"):
            assert "env_after_hardening " in line or "${SUDO} grep" in line, line


def _env_after_hardening(env: Path, *args: str) -> None:
    script = "SUDO=''\n" + _function("env_write") + _function("env_after_hardening") + "env_after_hardening " + " ".join(
        f"'{a}'" for a in (args[0], str(env), *args[1:])
    )
    subprocess.run(["bash", "-euc", script], check=True, capture_output=True, text=True)


def test_the_post_hardening_writer_keeps_the_file_and_an_operators_value(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text("SECRET_KEY=x\nWEBAUTHN_RP_ID=proxy.example\n", encoding="utf-8")
    env.chmod(0o600)
    inode = env.stat().st_ino
    _env_after_hardening(env, "if-missing", "TLS_CERT_FILE", "/etc/balance/tls/server.crt")
    _env_after_hardening(env, "if-missing", "WEBAUTHN_RP_ID", "home.local")
    text = env.read_text(encoding="utf-8")
    assert "TLS_CERT_FILE=/etc/balance/tls/server.crt\n" in text
    assert "WEBAUTHN_RP_ID=proxy.example\n" in text and "home.local" not in text
    assert env.stat().st_ino == inode, "an append replaced the file"
    _env_after_hardening(env, "set", "WEBAUTHN_RP_ID", "home.local")
    text = env.read_text(encoding="utf-8")
    assert text.count("WEBAUTHN_RP_ID=") == 1 and "WEBAUTHN_RP_ID=home.local\n" in text
    assert env.stat().st_mode & 0o777 == 0o600


def test_an_empty_line_from_the_example_is_filled(tmp_path: Path) -> None:
    # A fresh install copies .env.example, which lists WEBAUTHN_RP_ID with no value: the line is there
    # and says nothing. "Where missing" has to include that line, or passkeys stay bound to no name —
    # the fresh-install job found it (#1764).
    env = tmp_path / ".env"
    env.write_text("SECRET_KEY=x\nWEBAUTHN_RP_ID=\n", encoding="utf-8")
    env.chmod(0o600)
    _env_after_hardening(env, "if-missing", "WEBAUTHN_RP_ID", "home.local")
    text = env.read_text(encoding="utf-8")
    assert text.count("WEBAUTHN_RP_ID=") == 1 and "WEBAUTHN_RP_ID=home.local\n" in text
    assert env.stat().st_mode & 0o777 == 0o600


def test_the_installer_installs_the_one_tool_the_step_runs() -> None:
    """`scripts/local_tls.sh` needs openssl; the installer names it rather than relying on another
    package to bring it along."""
    text = INSTALL_SH.read_text(encoding="utf-8")
    packages = text[_index(text, 'log_step "Install OS packages"') : _index(text, 'log_step "Check required tooling"')]
    assert re.search(r"\sopenssl\s", packages), packages


def test_the_tool_the_frontend_unit_runs_first_is_installed() -> None:
    """balance-frontend.service frees the demo's port with fuser before it starts. A box without
    psmisc logged a failed start step every time (harmless, the step is optional, but it reads as a
    fault); the installer's packages carry it (the demo server, 30 September 2026)."""
    unit = (REPO_ROOT / "frontend" / "balance-frontend.service").read_text(encoding="utf-8")
    assert "/usr/bin/fuser" in unit
    text = INSTALL_SH.read_text(encoding="utf-8")
    packages = text[_index(text, 'log_step "Install OS packages"') : _index(text, 'log_step "Check required tooling"')]
    assert re.search(r"\bpsmisc\b", packages), packages


def _tls_name_beside(names: str | None, host: str, tmp: Path) -> str:
    """`tls_name_for` on a box whose authority recorded `names` (None: no authority yet)."""
    if names is not None:
        (tmp / "names").write_text(names, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k != "BALANCE_TLS_NAME"}
    script = (
        f'TLS_DIR="{tmp}"\nhostname() {{ echo "home"; }}\n' + _function("tls_name_for") + f'tls_name_for "{host}"\n'
    )
    return subprocess.run(["bash", "-c", script], env=env, capture_output=True, text=True, check=True).stdout.strip()


def test_a_single_label_host_is_not_a_new_authoritys_name(tmp_path: Path) -> None:
    """A new authority takes names of two labels or more (#1998): a box announced as `home` gets
    `home.local` instead of an install that stops at the authority."""
    assert _tls_name_beside(None, "box", tmp_path) == "home.local"


def test_a_single_label_host_an_authority_recorded_is_kept(tmp_path: Path) -> None:
    """An authority made before #1998 for `box` keeps its name: an update asks for that one."""
    assert _tls_name_beside("DNS:box\nIP:192.0.2.35\n", "box", tmp_path) == "box"
    assert _tls_name_beside("DNS:other.lan\n", "box", tmp_path) == "home.local"
