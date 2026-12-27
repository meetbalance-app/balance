"""The installation's own certificate authority and the dashboard's certificate (#1764).

`scripts/local_tls.sh` is what `install.sh` runs (as root, from a root-owned copy) to make the
local CA and the dashboard's certificate, and what the renewal timer runs. These tests run the real
script in a temporary directory and read what it wrote with `cryptography` and `openssl verify`:

- a CA whose NameConstraints permit only the box's names and addresses, so a device that trusts it
  trusts nothing else it could sign; its key readable by its owner only;
- a server certificate for the box's name, valid at most 397 days, its key readable by the
  frontend's group;
- a second run changes nothing, a renewal replaces the certificate and never the CA.
"""

from __future__ import annotations

import datetime as dt
import os
import re
import shutil
import socket
import ssl
import stat
import subprocess
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.x509.oid import ExtendedKeyUsageOID

REPO_ROOT = Path(__file__).resolve().parents[2]
TOOL = REPO_ROOT / "scripts" / "local_tls.sh"

pytestmark = pytest.mark.skipif(shutil.which("openssl") is None, reason="openssl is not installed")


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["bash", str(TOOL), *args], capture_output=True, text=True, check=False)


def _cert(path: Path) -> x509.Certificate:
    return x509.load_pem_x509_certificate(path.read_bytes())


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


@pytest.fixture
def made(tmp_path: Path) -> Path:
    tls = tmp_path / "tls"
    proc = _run(
        "ensure", "--dir", str(tls), "--name", "balance-box.local", "--ip", "192.0.2.10", "--ip", "2001:db8::10"
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    return tls


def test_the_ca_is_limited_to_the_boxs_names(made: Path) -> None:
    ca = _cert(made / "ca.crt")
    constraints = ca.extensions.get_extension_for_class(x509.NameConstraints)
    assert constraints.critical
    permitted = constraints.value.permitted_subtrees or []
    assert x509.DNSName("balance-box.local") in permitted
    assert any(isinstance(n, x509.IPAddress) and str(n.value) == "192.0.2.10/32" for n in permitted)
    assert any(isinstance(n, x509.IPAddress) and str(n.value) == "2001:db8::10/128" for n in permitted)
    assert all(isinstance(n, x509.DNSName | x509.IPAddress) for n in permitted)
    basic = ca.extensions.get_extension_for_class(x509.BasicConstraints).value
    assert basic.ca and basic.path_length == 0
    assert ca.not_valid_after_utc - ca.not_valid_before_utc >= dt.timedelta(days=3650)


def test_the_server_certificate_names_the_box_and_lives_at_most_397_days(made: Path) -> None:
    leaf = _cert(made / "server.crt")
    san = leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert san.get_values_for_type(x509.DNSName) == ["balance-box.local"]
    assert [str(ip) for ip in san.get_values_for_type(x509.IPAddress)] == ["192.0.2.10", "2001:db8::10"]
    assert leaf.not_valid_after_utc - leaf.not_valid_before_utc <= dt.timedelta(days=397)
    eku = leaf.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
    assert ExtendedKeyUsageOID.SERVER_AUTH in eku
    assert not leaf.extensions.get_extension_for_class(x509.BasicConstraints).value.ca
    verify = subprocess.run(
        ["openssl", "verify", "-CAfile", str(made / "ca.crt"), str(made / "server.crt")],
        capture_output=True, text=True, check=False,
    )
    assert verify.returncode == 0, verify.stdout + verify.stderr


def test_the_ca_cannot_vouch_for_another_name(made: Path, tmp_path: Path) -> None:
    """A certificate the CA key signs for a name outside its constraints does not verify."""
    other = tmp_path / "other"
    other.mkdir()
    key, csr, crt, ext = (other / n for n in ("k.pem", "r.csr", "c.pem", "ext.cnf"))
    ext.write_text("subjectAltName=DNS:bank.example\nextendedKeyUsage=serverAuth\n")
    subprocess.run(["openssl", "ecparam", "-name", "prime256v1", "-genkey", "-noout", "-out", str(key)], check=True)
    subprocess.run(["openssl", "req", "-new", "-key", str(key), "-subj", "/CN=bank.example", "-out", str(csr)], check=True)
    subprocess.run(
        ["openssl", "x509", "-req", "-in", str(csr), "-CA", str(made / "ca.crt"), "-CAkey", str(made / "ca.key"),
         "-set_serial", "7", "-days", "30", "-extfile", str(ext), "-out", str(crt)],
        check=True, capture_output=True,
    )
    verify = subprocess.run(
        ["openssl", "verify", "-CAfile", str(made / "ca.crt"), str(crt)], capture_output=True, text=True, check=False
    )
    assert verify.returncode != 0
    assert "subtree" in (verify.stdout + verify.stderr).lower()


def test_the_keys_are_private(made: Path) -> None:
    assert _mode(made / "ca.key") == 0o600
    assert _mode(made / "server.key") == 0o640
    assert _mode(made / "ca.crt") == 0o644
    assert _mode(made / "server.crt") == 0o644


def test_a_second_run_changes_nothing(made: Path) -> None:
    before = {name: (made / name).read_bytes() for name in ("ca.key", "ca.crt", "server.key", "server.crt")}
    proc = _run(
        "ensure", "--dir", str(made), "--name", "balance-box.local", "--ip", "192.0.2.10", "--ip", "2001:db8::10"
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert {name: (made / name).read_bytes() for name in before} == before


def test_a_renewal_replaces_the_certificate_and_keeps_the_ca(made: Path) -> None:
    ca_before = (made / "ca.crt").read_bytes()
    leaf_before = _cert(made / "server.crt")
    fresh = _run("renew", "--dir", str(made))
    assert fresh.returncode == 0 and "still valid" in fresh.stdout, fresh.stdout + fresh.stderr
    assert _cert(made / "server.crt").serial_number == leaf_before.serial_number
    # A certificate that expires inside the window is replaced.
    due = _run("renew", "--dir", str(made), "--within", "400")
    assert due.returncode == 0 and "renewed" in due.stdout, due.stdout + due.stderr
    assert (made / "ca.crt").read_bytes() == ca_before
    leaf_after = _cert(made / "server.crt")
    assert leaf_after.serial_number != leaf_before.serial_number
    assert leaf_after.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(
        x509.DNSName
    ) == ["balance-box.local"]
    assert _mode(made / "server.key") == 0o640


def test_a_name_outside_the_ca_is_not_put_on_the_certificate(made: Path) -> None:
    proc = _run("ensure", "--dir", str(made), "--name", "elsewhere.local")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "not covered" in proc.stdout + proc.stderr
    san = _cert(made / "server.crt").extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert "elsewhere.local" not in san.get_values_for_type(x509.DNSName)


def test_a_new_ca_is_made_only_when_asked(made: Path) -> None:
    ca_before = (made / "ca.crt").read_bytes()
    proc = _run("ensure", "--dir", str(made), "--name", "elsewhere.local", "--new-ca")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert (made / "ca.crt").read_bytes() != ca_before
    san = _cert(made / "server.crt").extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert san.get_values_for_type(x509.DNSName) == ["elsewhere.local"]


def test_an_address_is_not_a_name(tmp_path: Path) -> None:
    proc = _run("ensure", "--dir", str(tmp_path / "tls"), "--name", "192.0.2.10")
    assert proc.returncode != 0
    assert not (tmp_path / "tls" / "ca.key").exists()


def test_with_no_address_the_ca_vouches_for_none(tmp_path: Path) -> None:
    tls = tmp_path / "tls"
    proc = _run("ensure", "--dir", str(tls), "--name", "balance-box.local")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    excluded = _cert(tls / "ca.crt").extensions.get_extension_for_class(x509.NameConstraints).value.excluded_subtrees
    assert excluded and {str(n.value) for n in excluded if isinstance(n, x509.IPAddress)} == {"0.0.0.0/0", "::/0"}


def test_the_fingerprint_is_the_cas(made: Path) -> None:
    proc = _run("fingerprint", "--dir", str(made))
    assert proc.returncode == 0
    ca = _cert(made / "ca.crt")
    from cryptography.hazmat.primitives import hashes

    expected = ca.fingerprint(hashes.SHA256()).hex().upper()
    assert expected in proc.stdout.replace(":", "")


def test_the_ca_key_is_never_written_where_the_frontend_reads(made: Path) -> None:
    assert os.stat(made).st_mode & 0o777 == 0o755
    assert not any(p.name.endswith(".srl") for p in made.iterdir()), "a serial file beside the keys"


# ── The certificate the dashboard SERVES (#1997) ─────────────────────────────────────────────────
# The renewal restarted the frontend once, right after it replaced the certificate. A restart that
# failed was never tried again: the file was current, so every later run said "still valid" while
# Node, which reads the certificate at its start, served the old one until it ran out. Each run now
# reads the certificate on the dashboard's port and restarts the frontend while that is one of this
# authority's certificates other than the file. A listener here stands in for Node: it serves
# whatever `served/` holds, and the stub `systemctl` copies the file there on a restart that works.


class _Dashboard:
    """A TLS listener on a free loopback port serving `folder/cert.pem` as it is at each handshake."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.sock = socket.create_server(("127.0.0.1", 0))
        self.sock.settimeout(0.2)
        self.port = self.sock.getsockname()[1]
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def _serve(self) -> None:
        while not self.stop.is_set():
            try:
                conn, _ = self.sock.accept()
            except TimeoutError:
                continue
            except OSError:
                return
            conn.settimeout(5)
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.minimum_version = ssl.TLSVersion.TLSv1_2
            context.load_cert_chain(self.folder / "cert.pem", self.folder / "key.pem")
            try:
                with context.wrap_socket(conn, server_side=True) as tls:
                    tls.recv(1)
            except (OSError, ssl.SSLError):
                conn.close()

    def close(self) -> None:
        self.stop.set()
        self.thread.join(timeout=5)
        self.sock.close()


_SYSTEMCTL = """#!/usr/bin/env bash
echo "systemctl $*" >> "$CALLS_LOG"
if [ "$1" = try-restart ] && [ "$RESTART_TAKES" = 1 ]; then
  cp "$TLS_DIR/server.crt" "$SERVED_DIR/cert.pem"
  cp "$TLS_DIR/server.key" "$SERVED_DIR/key.pem"
fi
"""


def _serve(served: Path, source: Path) -> None:
    served.mkdir(exist_ok=True)
    shutil.copy(source / "server.crt", served / "cert.pem")
    shutil.copy(source / "server.key", served / "key.pem")


@pytest.fixture
def dashboard(made: Path, tmp_path: Path) -> Iterator[_Dashboard]:
    """The dashboard serving the certificate `ensure` made, and a renewal whose restart failed: the
    file is now a newer certificate than the one served."""
    _serve(tmp_path / "served", made)
    due = _run("renew", "--dir", str(made), "--within", "400")
    assert due.returncode == 0 and "renewed" in due.stdout, due.stdout + due.stderr
    listener = _Dashboard(tmp_path / "served")
    yield listener
    listener.close()


def _renew_served(made: Path, tmp_path: Path, port: int, *, takes: bool) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    (bin_dir / "systemctl").write_text(_SYSTEMCTL, encoding="utf-8")
    (bin_dir / "systemctl").chmod(0o755)
    calls = tmp_path / "calls.log"
    calls.write_text("", encoding="utf-8")
    env = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "CALLS_LOG": str(calls),
        "RESTART_TAKES": "1" if takes else "0",
        "TLS_DIR": str(made),
        "SERVED_DIR": str(tmp_path / "served"),
        "BALANCE_TLS_SERVED_WAIT": "2",
    }
    proc = subprocess.run(
        ["bash", str(TOOL), "renew", "--dir", str(made), "--restart", "balance-frontend.service",
         "--served", f"127.0.0.1:{port}"],
        capture_output=True, text=True, check=False, env=env, timeout=120,
    )
    return proc, calls.read_text(encoding="utf-8").splitlines()


def _served_serial(tmp_path: Path) -> int:
    return _cert(tmp_path / "served" / "cert.pem").serial_number


def test_a_frontend_still_serving_the_replaced_certificate_is_restarted_by_the_next_run(
    made: Path, tmp_path: Path, dashboard: _Dashboard
) -> None:
    assert _served_serial(tmp_path) != _cert(made / "server.crt").serial_number, "the stale state to start from"
    proc, calls = _renew_served(made, tmp_path, dashboard.port, takes=True)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "still valid" in proc.stdout, "the file itself is current: nothing is issued"
    assert calls == ["systemctl try-restart balance-frontend.service"], calls
    assert _served_serial(tmp_path) == _cert(made / "server.crt").serial_number


def test_a_restart_that_does_not_take_fails_the_run_so_the_operator_hears_of_it(
    made: Path, tmp_path: Path, dashboard: _Dashboard
) -> None:
    proc, calls = _renew_served(made, tmp_path, dashboard.port, takes=False)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert calls == ["systemctl try-restart balance-frontend.service"], calls
    assert "still serves" in proc.stderr, proc.stderr


def test_a_frontend_serving_the_current_certificate_is_left_alone(made: Path, tmp_path: Path) -> None:
    _serve(tmp_path / "served", made)
    listener = _Dashboard(tmp_path / "served")
    try:
        proc, calls = _renew_served(made, tmp_path, listener.port, takes=True)
    finally:
        listener.close()
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert calls == [], calls


def test_a_certificate_of_another_authority_is_the_operators_and_left_alone(made: Path, tmp_path: Path) -> None:
    other = tmp_path / "other"
    assert _run("ensure", "--dir", str(other), "--name", "balance-box.local").returncode == 0
    _serve(tmp_path / "served", other)
    listener = _Dashboard(tmp_path / "served")
    try:
        proc, calls = _renew_served(made, tmp_path, listener.port, takes=True)
    finally:
        listener.close()
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert calls == [], calls


def test_nothing_answering_on_the_port_is_said_and_restarts_nothing(made: Path, tmp_path: Path) -> None:
    with socket.create_server(("127.0.0.1", 0)) as probe:
        port = probe.getsockname()[1]
    proc, calls = _renew_served(made, tmp_path, port, takes=True)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert calls == [], calls
    assert "could not read" in proc.stdout, proc.stdout


def test_the_renewal_unit_reads_the_port_the_dashboard_serves_on() -> None:
    unit = (REPO_ROOT / "deploy" / "systemd" / "balance-tls-renew.service").read_text(encoding="utf-8")
    frontend = (REPO_ROOT / "frontend" / "balance-frontend.service").read_text(encoding="utf-8")
    port = re.search(r"^Environment=DASHBOARD_PORT=(\d+)$", frontend, re.MULTILINE)
    assert port, "the frontend unit names its port"
    assert f"--restart balance-frontend.service --served 127.0.0.1:{port.group(1)}" in unit
    assert "PrivateNetwork=yes" not in unit, "a private network's loopback has no dashboard on it"
    assert "IPAddressDeny=any" in unit and "IPAddressAllow=localhost" in unit


# ── A NEW authority: for servers only, and never for a single label (#1998) ─────────────────────
# An authority with no extended key usage may sign for any purpose, and NameConstraints of one
# label (`DNS:box`) permit that label and every name below it: `--name com` made an authority a
# device would trust for every site under `.com`. A NEW authority carries `serverAuth` and takes
# names of two labels or more. An authority made before keeps what it has: making it again means
# every device must trust it again, so its recorded single-label name goes on working.


def _old_authority(tls: Path, name: str) -> None:
    """An authority as one was made before #1998: a single-label name recorded, no key usage."""
    tls.mkdir()
    (tls / "names").write_text(f"DNS:{name}\n")
    subprocess.run(
        ["openssl", "ecparam", "-name", "prime256v1", "-genkey", "-noout", "-out", str(tls / "ca.key")], check=True
    )
    subprocess.run(
        ["openssl", "req", "-x509", "-new", "-key", str(tls / "ca.key"), "-sha256", "-days", "3650",
         "-subj", f"/O=Balance/CN=Balance local CA ({name})",
         "-addext", "basicConstraints=critical,CA:TRUE,pathlen:0",
         "-addext", "keyUsage=critical,keyCertSign,cRLSign",
         "-addext", f"nameConstraints=critical,permitted;DNS:{name},excluded;IP:0.0.0.0/0.0.0.0,excluded;IP:::/::",
         "-out", str(tls / "ca.crt")],
        check=True, capture_output=True,
    )


def test_a_new_ca_vouches_for_servers_only(made: Path) -> None:
    eku = _cert(made / "ca.crt").extensions.get_extension_for_class(x509.ExtendedKeyUsage)
    assert list(eku.value) == [ExtendedKeyUsageOID.SERVER_AUTH]
    verify = subprocess.run(
        ["openssl", "verify", "-purpose", "sslserver", "-CAfile", str(made / "ca.crt"), str(made / "server.crt")],
        capture_output=True, text=True, check=False,
    )
    assert verify.returncode == 0, verify.stdout + verify.stderr


@pytest.mark.parametrize("name", ["com", "home"])
def test_a_new_ca_refuses_a_single_label(tmp_path: Path, name: str) -> None:
    proc = _run("ensure", "--dir", str(tmp_path / "tls"), "--name", name)
    assert proc.returncode != 0
    assert "label" in proc.stderr
    assert not (tmp_path / "tls" / "ca.key").exists()


def test_a_new_ca_asked_for_a_single_label_keeps_the_one_there(made: Path) -> None:
    before = {name: (made / name).read_bytes() for name in ("ca.key", "ca.crt", "names")}
    proc = _run("ensure", "--dir", str(made), "--name", "home", "--new-ca")
    assert proc.returncode != 0
    assert {name: (made / name).read_bytes() for name in before} == before


def test_an_authority_made_before_keeps_its_single_label_name(tmp_path: Path) -> None:
    tls = tmp_path / "tls"
    _old_authority(tls, "home")
    ca_before = (tls / "ca.crt").read_bytes()
    proc = _run("ensure", "--dir", str(tls), "--name", "home")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert (tls / "ca.crt").read_bytes() == ca_before
    san = _cert(tls / "server.crt").extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert san.get_values_for_type(x509.DNSName) == ["home"]
    renewed = _run("renew", "--dir", str(tls), "--within", "400")
    assert renewed.returncode == 0 and "renewed" in renewed.stdout, renewed.stdout + renewed.stderr
    assert (tls / "ca.crt").read_bytes() == ca_before
