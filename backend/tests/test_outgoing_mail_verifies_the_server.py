"""Outgoing mail verifies the mail server's certificate before it logs in (#1761).

Both mailers — the alert mail and the report mail — upgrade the connection with STARTTLS and then
send the SMTP password. The upgrade uses `ssl.create_default_context()`: the server must present a
certificate that chains to a trusted authority AND names the host the settings point at. A server
that does neither is refused during the handshake, before the login, so the password is never sent.

The server here is a small threaded STARTTLS server on loopback with a certificate made in the
test. Three certificates: self-signed (no trusted issuer), issued by a trusted test authority for
another name (no match), and issued by that authority for 127.0.0.1 — the control, which proves the
server accepts a mail when the certificate is right, so the two refusals are the client's doing.
"""

from __future__ import annotations

import base64
import logging
import secrets
import socketserver
import ssl
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from ipaddress import IPv4Address
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from app.core.config import get_settings
from app.schemas.dashboard import Alert
from app.services import email_alerts, report_mailer

# Fixed dates, not the clock: OpenSSL checks the certificate against the machine's real time.
_NOT_BEFORE = datetime(2000, 1, 1, tzinfo=UTC)
_NOT_AFTER = datetime(2100, 1, 1, tzinfo=UTC)


def _name(cn: str) -> x509.Name:
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])


def _write_key(path: Path, key: ec.EllipticCurvePrivateKey) -> None:
    path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )


def _issue(
    *,
    subject_cn: str,
    san: list[x509.GeneralName],
    key: ec.EllipticCurvePrivateKey,
    issuer: x509.Certificate | None,
    issuer_key: ec.EllipticCurvePrivateKey,
    is_ca: bool = False,
) -> x509.Certificate:
    builder = (
        x509.CertificateBuilder()
        .subject_name(_name(subject_cn))
        .issuer_name(issuer.subject if issuer is not None else _name(subject_cn))
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(_NOT_BEFORE)
        .not_valid_after(_NOT_AFTER)
        .add_extension(x509.BasicConstraints(ca=is_ca, path_length=None), critical=True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(issuer_key.public_key()),
            critical=False,
        )
    )
    if is_ca:
        builder = builder.add_extension(
            x509.KeyUsage(
                digital_signature=True, content_commitment=False, key_encipherment=False,
                data_encipherment=False, key_agreement=False, key_cert_sign=True, crl_sign=True,
                encipher_only=False, decipher_only=False,
            ),
            critical=True,
        )
    if san:
        builder = builder.add_extension(x509.SubjectAlternativeName(san), critical=False)
    return builder.sign(issuer_key, hashes.SHA256())


@dataclass
class _Certs:
    ca_file: Path
    self_signed: tuple[Path, Path]
    wrong_name: tuple[Path, Path]
    right_name: tuple[Path, Path]


@pytest.fixture(scope="module")
def certs(tmp_path_factory: pytest.TempPathFactory) -> _Certs:
    root = tmp_path_factory.mktemp("smtp-certs")
    loopback = [x509.IPAddress(IPv4Address("127.0.0.1"))]

    ca_key = ec.generate_private_key(ec.SECP256R1())
    ca = _issue(subject_cn="Test mail authority", san=[], key=ca_key, issuer=None, issuer_key=ca_key, is_ca=True)
    (root / "ca.pem").write_bytes(ca.public_bytes(serialization.Encoding.PEM))

    def leaf(stem: str, cn: str, san: list[x509.GeneralName], *, signed_by_ca: bool) -> tuple[Path, Path]:
        key = ec.generate_private_key(ec.SECP256R1())
        cert = _issue(
            subject_cn=cn,
            san=san,
            key=key,
            issuer=ca if signed_by_ca else None,
            issuer_key=ca_key if signed_by_ca else key,
        )
        cert_path, key_path = root / f"{stem}.pem", root / f"{stem}.key"
        cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        _write_key(key_path, key)
        return cert_path, key_path

    return _Certs(
        ca_file=root / "ca.pem",
        self_signed=leaf("self-signed", "127.0.0.1", loopback, signed_by_ca=False),
        wrong_name=leaf("wrong-name", "mail.other.test", [x509.DNSName("mail.other.test")], signed_by_ca=True),
        right_name=leaf("right-name", "127.0.0.1", loopback, signed_by_ca=True),
    )


@dataclass
class _Seen:
    lines: list[bytes] = field(default_factory=list)
    handshake_refused: bool = False
    delivered: bool = False
    done: threading.Event = field(default_factory=threading.Event)


class _StartTlsHandler(socketserver.BaseRequestHandler):
    """Just enough ESMTP: EHLO, STARTTLS, AUTH, MAIL, RCPT, DATA, QUIT. Records every line."""

    server: _StartTlsServer

    def handle(self) -> None:
        seen = self.server.seen
        sock = self.request
        stream = sock.makefile("rwb")

        def reply(text: str) -> None:
            stream.write(text.encode() + b"\r\n")
            stream.flush()

        try:
            reply("220 test ESMTP")
            secured = False
            while True:
                line = stream.readline()
                if not line:
                    return
                seen.lines.append(line)
                command = line.strip().upper()
                if command.startswith((b"EHLO", b"HELO")):
                    reply("250-test")
                    reply("250 AUTH PLAIN LOGIN" if secured else "250 STARTTLS")
                elif command == b"STARTTLS":
                    reply("220 ready")
                    try:
                        sock = self.server.tls.wrap_socket(sock, server_side=True)
                    except (ssl.SSLError, OSError):
                        seen.handshake_refused = True
                        return
                    stream = sock.makefile("rwb")
                    secured = True
                elif command.startswith(b"AUTH"):
                    reply("235 accepted")
                elif command == b"DATA":
                    reply("354 go ahead")
                    while stream.readline() not in (b".\r\n", b""):
                        pass
                    seen.delivered = True
                    reply("250 queued")
                elif command == b"QUIT":
                    reply("221 bye")
                    return
                else:
                    reply("250 ok")
        finally:
            seen.done.set()


class _StartTlsServer(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, cert: tuple[Path, Path]) -> None:
        super().__init__(("127.0.0.1", 0), _StartTlsHandler)
        self.seen = _Seen()
        self.tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.tls.load_cert_chain(certfile=str(cert[0]), keyfile=str(cert[1]))


@contextmanager
def _serve(cert: tuple[Path, Path]) -> Iterator[_StartTlsServer]:
    server = _StartTlsServer(cert)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture
def mail_settings(monkeypatch: pytest.MonkeyPatch) -> str:
    """Point the mail settings at loopback; return the password the server must never see."""
    password = f"pw-{secrets.token_hex(8)}"
    settings = get_settings()
    for attr, value in {
        "SMTP_HOST": "127.0.0.1",
        "SMTP_USER": "mailer@example.test",
        "SMTP_PASS": password,
        "SMTP_FROM": "mailer@example.test",
        "ALERT_EMAIL_TO": "owner@example.test",
        "ALERT_EMAIL_ENABLED": True,
    }.items():
        monkeypatch.setattr(settings, attr, value, raising=False)
    return password


def _point_at(server: _StartTlsServer, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "SMTP_PORT", server.server_address[1], raising=False)


def _password_reached(seen: _Seen, password: str) -> bool:
    for line in seen.lines:
        if password.encode() in line:
            return True
        for token in line.split():
            try:
                if password.encode() in base64.b64decode(token, validate=True):
                    return True
            except ValueError:
                continue
    return False


def _send_report() -> None:
    report_mailer._send_via_smtp(
        recipient_email="reader@example.test",
        subject="Report",
        html_body="<p>Report</p>",
        text_body="Report",
        attachment_name="report.pdf",
        pdf_bytes=b"%PDF-1.4 test",
    )


async def _send_alert() -> None:
    alert = Alert(id="low:1", kind="low_balance", severity="critical", label="Checking")
    await email_alerts.send_alert_email(None, alerts=[alert])  # type: ignore[arg-type]  # no DB read when alerts are given


REFUSED = ["self_signed", "wrong_name"]


@pytest.mark.parametrize("which", REFUSED)
def test_the_report_mail_refuses_a_server_it_cannot_verify(
    which: str, certs: _Certs, mail_settings: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SSL_CERT_FILE", str(certs.ca_file))
    with _serve(getattr(certs, which)) as server:
        _point_at(server, monkeypatch)
        with pytest.raises(ssl.SSLCertVerificationError):
            _send_report()
        assert server.seen.done.wait(5)
        assert server.seen.handshake_refused
        assert not any(line.upper().startswith(b"AUTH") for line in server.seen.lines)
        assert not _password_reached(server.seen, mail_settings)
        assert not server.seen.delivered


@pytest.mark.parametrize("which", REFUSED)
async def test_the_alert_mail_refuses_a_server_it_cannot_verify(
    which: str,
    certs: _Certs,
    mail_settings: str,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setenv("SSL_CERT_FILE", str(certs.ca_file))
    with _serve(getattr(certs, which)) as server:
        _point_at(server, monkeypatch)
        with caplog.at_level(logging.WARNING, logger=email_alerts.__name__), pytest.raises(
            ssl.SSLCertVerificationError
        ):
            await _send_alert()
        assert server.seen.done.wait(5)
        assert server.seen.handshake_refused
        assert not any(line.upper().startswith(b"AUTH") for line in server.seen.lines)
        assert not _password_reached(server.seen, mail_settings)
        assert not server.seen.delivered
        assert any(
            "Failed to send alert email" in r.getMessage() and "CERTIFICATE_VERIFY_FAILED" in r.getMessage()
            for r in caplog.records
        )


def test_the_report_mail_goes_through_a_server_it_can_verify(
    certs: _Certs, mail_settings: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The control: a certificate from a trusted authority for the configured host is accepted."""
    monkeypatch.setenv("SSL_CERT_FILE", str(certs.ca_file))
    with _serve(certs.right_name) as server:
        _point_at(server, monkeypatch)
        _send_report()
        assert server.seen.done.wait(5)
        assert not server.seen.handshake_refused
        assert server.seen.delivered
        # The detector the refusals rely on sees the password when it IS sent.
        assert _password_reached(server.seen, mail_settings)


async def test_the_alert_mail_goes_through_a_server_it_can_verify(
    certs: _Certs, mail_settings: str, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("SSL_CERT_FILE", str(certs.ca_file))
    with _serve(certs.right_name) as server:
        _point_at(server, monkeypatch)
        with caplog.at_level(logging.INFO, logger=email_alerts.__name__):
            await _send_alert()
        assert server.seen.done.wait(5)
        assert server.seen.delivered
        assert any("Alert email sent" in r.getMessage() for r in caplog.records)
