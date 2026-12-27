"""No passkey through the box's own address when it sits behind a proxy (#2083).

The owner's decision of 5 October 2026: behind a proxy the passkey name stays empty and the app
takes it from the address a visit comes in on. A passkey added through the box's LAN address would
then belong to that address and not sign in through the proxy's domain, so the backend refuses the
start of a registration that did not come through the proxy, on a box whose `TRUSTED_PROXY_IPS`
names one outside it. Through the proxy, and on a box reached directly, it goes on as before.

Whether a visit came through the proxy is read off the hops `resolve_client_ip` walks: the peer,
then `X-Forwarded-For` from the right, while each is a trusted proxy. The bundled proxy appends the
hop it saw last; under uvicorn that hop is the peer itself.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import pyotp
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from httpx import ASGITransport, AsyncClient
from starlette.requests import Request

from app.api.deps import SECURE_SESSION_COOKIE_NAME, SESSION_COOKIE_NAME
from app.api.v1.endpoints import auth as auth_endpoints
from app.core.client_ip import bypassed
from app.core.config import get_settings
from app.main import app
from app.services.connection_status import proxies_outside_the_box, visit_bypasses_the_proxy
from tests.test_auth_flow import PASSWORD, _complete_setup

LAN_VISITOR = "203.0.113.9"
PROXY_ENTRY = "198.51.100.5"
BEHIND = f"127.0.0.1,::1,{PROXY_ENTRY}"
THROUGH_THE_PROXY = {"X-Forwarded-For": f"203.0.113.50, {PROXY_ENTRY}", "X-Forwarded-Host": "balance.example"}
ON_THE_LAN = {"X-Forwarded-For": LAN_VISITOR, "X-Forwarded-Host": "192.0.2.35:3000"}
REFUSAL = "Passkeys work through your own domain, not through this address."

#: (peer, X-Forwarded-For, TRUSTED_PROXY_IPS, past the proxy outside the box). The peer is the
#: bundled proxy on loopback, or, under uvicorn, which hands over the last hop the bundled proxy
#: saw, that hop itself. What a visitor writes into its own header stands left of that hop. A box
#: with no proxy outside it, or one named by no address, has no proxy to go past.
PAST_CASES = [
    ("127.0.0.1", f"203.0.113.50, {PROXY_ENTRY}", BEHIND, False),
    (PROXY_ENTRY, f"203.0.113.50, {PROXY_ENTRY}", BEHIND, False),
    (f"::ffff:{PROXY_ENTRY}", f"203.0.113.50, {PROXY_ENTRY}", BEHIND, False),
    ("127.0.0.1", "203.0.113.50, 198.51.100.77", "127.0.0.1,::1,198.51.100.0/24", False),
    ("127.0.0.1", LAN_VISITOR, BEHIND, True),
    (LAN_VISITOR, LAN_VISITOR, BEHIND, True),
    ("127.0.0.1", f"{PROXY_ENTRY}, {LAN_VISITOR}", BEHIND, True),
    (LAN_VISITOR, f"{PROXY_ENTRY}, {LAN_VISITOR}", BEHIND, True),
    ("127.0.0.1", "", BEHIND, True),
    ("127.0.0.1", "203.0.113.50, 127.0.0.1", BEHIND, True),
    (None, f"203.0.113.50, {PROXY_ENTRY}", BEHIND, True),
    ("127.0.0.1", LAN_VISITOR, "127.0.0.1,::1", False),
    (LAN_VISITOR, LAN_VISITOR, "127.0.0.1,::1,proxy.example", False),
]


@pytest.mark.parametrize(("peer", "chain", "trusted", "past"), PAST_CASES)
def test_a_visit_past_the_proxy_is_told_from_one_through_it(
    monkeypatch: pytest.MonkeyPatch, peer: str | None, chain: str, trusted: str, past: bool
) -> None:
    monkeypatch.setattr(get_settings(), "TRUSTED_PROXY_IPS", trusted)
    headers = [(b"x-forwarded-for", chain.encode())] if chain else []
    request = Request(
        {"type": "http", "method": "POST", "scheme": "http", "path": "/", "headers": headers,
         "client": (peer, 12345) if peer else None, "server": ("test", 80), "query_string": b""}
    )
    assert bypassed(request, proxies_outside_the_box(trusted)) is past
    assert visit_bypasses_the_proxy(request) is past


# ── the start of a registration, through the endpoint ──────────────────────────────────────────


@pytest.fixture
def begun(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The RP IDs registrations began with; nothing reaches the WebAuthn library."""
    seen: list[str] = []

    async def _begin_registration(db, *, user, rp_id: str, origin: str):
        seen.append(rp_id)
        return {"challenge_id": f"reg-{len(seen)}", "options": {"challenge": "abc"}}

    monkeypatch.setattr(auth_endpoints.webauthn_service, "begin_registration", _begin_registration)
    return seen


async def _signed_in(client: AsyncClient) -> tuple[str, str]:
    secret, _ = await _complete_setup(client)
    csrf = (await client.get("/api/v1/auth/me")).json()["csrf_token"]
    # The visits below come over https, where the cookie is the `__Host-` one (SEC-AUTH-3): the
    # jar holds it as a browser that signed in there would.
    client.cookies.set(SECURE_SESSION_COOKIE_NAME, client.cookies[SESSION_COOKIE_NAME])
    return secret, csrf


async def test_behind_a_proxy_a_registration_on_the_lan_address_is_refused(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch, begun: list[str]
) -> None:
    secret, csrf = await _signed_in(client)
    monkeypatch.setattr(get_settings(), "TRUSTED_PROXY_IPS", BEHIND)
    code = pyotp.TOTP(secret).at(time.time())
    step_up = {"current_password": PASSWORD, "totp_code": code}
    refused = await client.post(
        "/api/v1/auth/webauthn/register/options", headers={"X-CSRF-Token": csrf, **ON_THE_LAN}, json=step_up
    )
    assert refused.status_code == 403, refused.text
    assert refused.json()["detail"] == REFUSAL
    assert begun == []
    # Refused before the step-up: the code is not spent, and through the proxy it still works.
    through = await client.post(
        "/api/v1/auth/webauthn/register/options", headers={"X-CSRF-Token": csrf, **THROUGH_THE_PROXY}, json=step_up
    )
    assert through.status_code == 200, through.text
    assert begun == ["balance.example"]


async def test_behind_a_proxy_a_lan_visitor_as_uvicorn_hands_it_over_is_refused(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch, begun: list[str]
) -> None:
    """Under uvicorn the backend's peer is the hop the bundled proxy saw, here the LAN visitor, and
    a copy of the proxy's address in the visitor's own header does not open the door."""
    secret, csrf = await _signed_in(client)
    monkeypatch.setattr(get_settings(), "TRUSTED_PROXY_IPS", BEHIND)
    forged = {"X-Forwarded-For": f"{PROXY_ENTRY}, {LAN_VISITOR}", "X-Forwarded-Host": "balance.example"}
    async with AsyncClient(
        transport=ASGITransport(app=app, client=(LAN_VISITOR, 40000)), base_url="http://test", cookies=client.cookies
    ) as visitor:
        refused = await visitor.post(
            "/api/v1/auth/webauthn/register/options",
            headers={"X-CSRF-Token": csrf, **forged},
            json={"current_password": PASSWORD, "totp_code": pyotp.TOTP(secret).now()},
        )
    assert refused.status_code == 403, refused.text
    assert begun == []


async def test_reached_directly_a_registration_on_the_lan_address_goes_on(
    client: AsyncClient, begun: list[str]
) -> None:
    secret, csrf = await _signed_in(client)
    assert proxies_outside_the_box(get_settings().TRUSTED_PROXY_IPS) == []
    ok = await client.post(
        "/api/v1/auth/webauthn/register/options",
        headers={"X-CSRF-Token": csrf, **ON_THE_LAN},
        json={"current_password": PASSWORD, "totp_code": pyotp.TOTP(secret).now()},
    )
    assert ok.status_code == 200, ok.text
    assert begun == ["192.0.2.35"]


# ── a LAN visit on the passkey name itself: split-horizon DNS (#2166, item 9) ───────────────────

DOMAIN = "balance.example"
#: A LAN visitor that resolves the domain to the box: past the proxy by its hops, on the domain by
#: its name. The bundled proxy states the scheme it served, https over local TLS.
ON_THE_DOMAIN_FROM_THE_LAN = {
    "X-Forwarded-For": LAN_VISITOR, "X-Forwarded-Host": f"{DOMAIN}:3000", "X-Forwarded-Proto": "https"
}


def _visit(peer: str, chain: str, forwarded_host: str, origin: str = "") -> Request:
    headers = [
        (b"x-forwarded-for", chain.encode()),
        (b"x-forwarded-host", forwarded_host.encode()),
        (b"x-forwarded-proto", b"https"),
    ] + ([(b"origin", origin.encode())] if origin else [])
    return Request(
        {"type": "http", "method": "POST", "scheme": "http", "path": "/", "headers": headers,
         "client": (peer, 12345), "server": ("test", 80), "query_string": b""}
    )


def _passkey_settings(monkeypatch: pytest.MonkeyPatch, rp_id: str, origin: str = "") -> None:
    monkeypatch.setattr(get_settings(), "TRUSTED_PROXY_IPS", BEHIND)
    monkeypatch.setattr(get_settings(), "WEBAUTHN_RP_ID", rp_id)
    monkeypatch.setattr(get_settings(), "WEBAUTHN_ORIGIN", origin)


@pytest.mark.parametrize(
    ("rp_id", "forwarded_host", "past"),
    [
        (DOMAIN, f"{DOMAIN}:3000", False),
        (DOMAIN, DOMAIN.upper(), False),
        ("", f"{DOMAIN}:3000", True),
        (DOMAIN, "192.0.2.35:3000", True),
        (DOMAIN, "balance.local:3000", True),
    ],
)
def test_a_lan_visit_on_the_configured_passkey_name_is_not_past_the_proxy(
    monkeypatch: pytest.MonkeyPatch, rp_id: str, forwarded_host: str, past: bool
) -> None:
    """A passkey made on the configured name belongs to that name whatever hop the visit took. With
    no name configured the name must be on an operator's certificate (below); there is none here."""
    _passkey_settings(monkeypatch, rp_id)
    assert visit_bypasses_the_proxy(_visit("127.0.0.1", LAN_VISITOR, forwarded_host)) is past


async def test_a_lan_visit_on_the_configured_domain_may_add_a_passkey(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch, begun: list[str]
) -> None:
    """The issue's proof: a LAN peer on the domain itself, a proxy configured. No past-the-proxy
    notice, and the registration starts under the domain (it answered 403 before)."""
    secret, csrf = await _signed_in(client)
    _passkey_settings(monkeypatch, DOMAIN)
    connection = await client.get("/api/v1/system/connection", headers=ON_THE_DOMAIN_FROM_THE_LAN)
    assert connection.status_code == 200, connection.text
    assert connection.json()["passkey_notice"] is None
    ok = await client.post(
        "/api/v1/auth/webauthn/register/options",
        headers={"X-CSRF-Token": csrf, **ON_THE_DOMAIN_FROM_THE_LAN},
        json={"current_password": PASSWORD, "totp_code": pyotp.TOTP(secret).now()},
    )
    assert ok.status_code == 200, ok.text
    assert begun == [DOMAIN]


#: (WEBAUTHN_ORIGIN, the visit's forwarded host, the browser's Origin, past the proxy), the domain
#: configured as the passkey name. A configured origin is the one the verify holds the browser's to,
#: scheme, host and port, so a visit on another would start a registration its verify refuses. The
#: browser's own Origin, where it sends one, is the visit's.
ORIGIN_CASES = [
    ("", f"{DOMAIN}:3000", "", False),
    (f"https://{DOMAIN}:3000", f"{DOMAIN}:3000", "", False),
    (f"HTTPS://{DOMAIN.upper()}:3000/", f"{DOMAIN}:3000", "", False),
    (f"https://{DOMAIN}", f"{DOMAIN}:3000", "", True),
    (f"https://{DOMAIN}:443", f"{DOMAIN}:3000", "", True),
    (f"http://{DOMAIN}:3000", f"{DOMAIN}:3000", "", True),
    (f"https://app.{DOMAIN}:3000", f"{DOMAIN}:3000", "", True),
    (f"https://{DOMAIN}", f"{DOMAIN}:443", "", False),
    (f"https://{DOMAIN}", DOMAIN, "", False),
    (f"https://{DOMAIN}:3000", f"{DOMAIN}:3000", f"https://{DOMAIN}:4000", True),
    (f"https://{DOMAIN}", f"{DOMAIN}:3000", f"https://{DOMAIN}", False),
]


@pytest.mark.parametrize(("origin", "forwarded_host", "browser", "past"), ORIGIN_CASES)
def test_a_lan_visit_on_the_configured_name_must_be_on_the_configured_origin(
    monkeypatch: pytest.MonkeyPatch, origin: str, forwarded_host: str, browser: str, past: bool
) -> None:
    _passkey_settings(monkeypatch, DOMAIN, origin)
    assert visit_bypasses_the_proxy(_visit("127.0.0.1", LAN_VISITOR, forwarded_host, browser)) is past


@pytest.mark.parametrize(("origin", "allowed"), [(f"https://{DOMAIN}", False), (f"https://{DOMAIN}:3000", True)])
async def test_a_lan_visit_starts_no_registration_its_verify_would_refuse(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch, begun: list[str], origin: str, allowed: bool
) -> None:
    """With the proxy's origin configured, the verify would hold the browser's
    `https://balance.example:3000` to `https://balance.example` and refuse it after the step-up: the
    start refuses instead, and Settings says so. An origin with the LAN visit's port lets it on."""
    secret, csrf = await _signed_in(client)
    _passkey_settings(monkeypatch, DOMAIN, origin)
    headers = {**ON_THE_DOMAIN_FROM_THE_LAN, "Origin": f"https://{DOMAIN}:3000"}
    connection = await client.get("/api/v1/system/connection", headers=ON_THE_DOMAIN_FROM_THE_LAN)
    assert connection.json()["passkey_notice"] == (None if allowed else "past_the_proxy")
    answer = await client.post(
        "/api/v1/auth/webauthn/register/options",
        headers={"X-CSRF-Token": csrf, **headers},
        json={"current_password": PASSWORD, "totp_code": pyotp.TOTP(secret).now()},
    )
    assert answer.status_code == (200 if allowed else 403), answer.text
    assert begun == ([DOMAIN] if allowed else [])


# ── no name configured: the domain on the operator's own certificate (#2166, item 9) ────────────


def _certificate(
    subject: str,
    names: list[str],
    key: ec.EllipticCurvePrivateKey,
    issuer: x509.Certificate | None = None,
    issuer_key: ec.EllipticCurvePrivateKey | None = None,
) -> x509.Certificate:
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, subject)])
    builder = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(issuer.subject if issuer else name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(datetime(2026, 1, 1, tzinfo=UTC))
        .not_valid_after(datetime(2036, 1, 1, tzinfo=UTC))
        .add_extension(x509.BasicConstraints(ca=not names, path_length=None), critical=True)
    )
    if names:
        builder = builder.add_extension(
            x509.SubjectAlternativeName([x509.DNSName(n) for n in names]), critical=False
        )
    return builder.sign(issuer_key or key, hashes.SHA256())


@pytest.fixture(scope="module")
def pki(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """The box's own authority with its certificate beside it, as `local_tls.sh` lays them out (the
    certificate names the domain too, so the issuer and not the name decides); a copy of that
    certificate with no authority beside it; an operator's certificate for the domain from another
    authority, chain and all; and a path where nothing is."""
    root = tmp_path_factory.mktemp("pki")
    ca_key, other_key = ec.generate_private_key(ec.SECP256R1()), ec.generate_private_key(ec.SECP256R1())
    ca = _certificate("Balance local CA (home.local)", [], ca_key)
    own = _certificate("home.local", ["home.local", DOMAIN], ec.generate_private_key(ec.SECP256R1()), ca, ca_key)
    other = _certificate("Example Issuing CA", [], other_key)
    operator = _certificate(DOMAIN, [DOMAIN], ec.generate_private_key(ec.SECP256R1()), other, other_key)
    files = {
        "ca": (root / "tls" / "ca.crt", [ca]),
        "own": (root / "tls" / "server.crt", [own]),
        "own copy": (root / "elsewhere" / "server.crt", [own]),
        "operator": (root / "live" / "fullchain.pem", [operator, other]),
    }
    for path, chain in files.values():
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(b"".join(cert.public_bytes(serialization.Encoding.PEM) for cert in chain))
    return {**{key: path for key, (path, _) in files.items()}, "missing": root / "no-such.crt"}


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., None]:
    """Point `.env` at a file of this test's own and write its `TLS_CERT_FILE` and `TLS_CA_FILE`."""
    path = tmp_path / ".env"
    monkeypatch.setenv("BALANCE_ENV_FILE", str(path))

    def _write(cert: Path | None, ca: Path | None) -> None:
        lines = [f"TLS_CERT_FILE={cert}"] if cert else []
        path.write_text("".join(f"{line}\n" for line in lines + ([f"TLS_CA_FILE={ca}"] if ca else [])))

    _write(None, None)
    return _write


#: (TLS_CERT_FILE, TLS_CA_FILE, the visit's host, past the proxy), no passkey name configured. The
#: domain on a certificate this installation's own authority did not issue is the name the proxy
#: answers on. The box's own, issued by the authority `TLS_CA_FILE` names or by the `ca.crt` beside
#: it, names its `.local` name, which no proxy answers on (#2083). A named authority that cannot be
#: read could be the box's own; a certificate whose authority is nowhere is taken for the operator's.
CERTIFICATE_CASES = [
    ("operator", "ca", f"{DOMAIN}:3000", False),
    ("operator", None, f"{DOMAIN}:3000", False),
    ("operator", None, DOMAIN.upper(), False),
    ("operator", None, "balance.lan:3000", True),
    ("operator", "missing", f"{DOMAIN}:3000", True),
    ("own", "ca", "home.local:3000", True),
    ("own", None, "home.local:3000", True),
    ("own", None, f"{DOMAIN}:3000", True),
    ("own copy", "ca", f"{DOMAIN}:3000", True),
    ("own copy", None, f"{DOMAIN}:3000", False),
    ("missing", None, f"{DOMAIN}:3000", True),
    (None, None, f"{DOMAIN}:3000", True),
]


@pytest.mark.parametrize(("cert", "ca", "forwarded_host", "past"), CERTIFICATE_CASES)
def test_with_no_name_configured_the_domain_of_an_operators_certificate_is_the_proxys(
    monkeypatch: pytest.MonkeyPatch, env: Callable[..., None], pki: dict[str, Path],
    cert: str | None, ca: str | None, forwarded_host: str, past: bool,
) -> None:
    _passkey_settings(monkeypatch, "")
    env(pki[cert] if cert else None, pki[ca] if ca else None)
    assert visit_bypasses_the_proxy(_visit("127.0.0.1", LAN_VISITOR, forwarded_host)) is past


@pytest.mark.parametrize(("cert", "host", "allowed"), [("operator", DOMAIN, True), ("own", "home.local", False)])
async def test_with_no_name_configured_a_lan_visit_on_the_operators_domain_may_add_a_passkey(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch, begun: list[str], env: Callable[..., None],
    pki: dict[str, Path], cert: str, host: str, allowed: bool,
) -> None:
    """The issue's proof, with the name empty as behind a proxy it is by default: a LAN peer on the
    domain of the operator's certificate hears no notice, and the registration starts under that
    domain (403 before). On the box's own certificate's name both still refuse (#2083)."""
    secret, csrf = await _signed_in(client)
    _passkey_settings(monkeypatch, "")
    env(pki[cert], pki["ca"])
    headers = {**ON_THE_DOMAIN_FROM_THE_LAN, "X-Forwarded-Host": f"{host}:3000"}
    connection = await client.get("/api/v1/system/connection", headers=headers)
    assert connection.status_code == 200, connection.text
    assert connection.json()["passkey_notice"] == (None if allowed else "past_the_proxy")
    answer = await client.post(
        "/api/v1/auth/webauthn/register/options",
        headers={"X-CSRF-Token": csrf, **headers},
        json={"current_password": PASSWORD, "totp_code": pyotp.TOTP(secret).now()},
    )
    assert answer.status_code == (200 if allowed else 403), answer.text
    assert begun == ([DOMAIN] if allowed else [])
