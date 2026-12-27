"""How this box is reached, read back from what the installer wrote (#1814).

The installer decides three things from two facts on the box and writes them into `backend/.env`:
whether visitors come through a proxy (an address outside the box in `TRUSTED_PROXY_IPS`), who
does HTTPS (`TLS_CERT_FILE` set, or empty/absent), and whether the passkey name is set
(`WEBAUTHN_RP_ID`, left empty on a box that already has passkeys, because the name a passkey was
registered under is stored nowhere). Settings -> System shows those choices; the pieces it needs
that are not a settings field are here. Nothing here writes.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from starlette.requests import Request

from app.core.client_ip import bypassed, forwarded_headers_trusted
from app.core.config import env_file_path, get_settings
from app.core.frontend_env import frontend_env_values

#: The `TRUSTED_PROXY_IPS` entries that are this box itself. Anything else, and every entry that
#: starts with `127.`, is decided by `proxies_outside_the_box`.
_LOOPBACK_ENTRIES = frozenset({"::1", "::1/128", "localhost"})


def proxies_outside_the_box(value: str) -> list[str]:
    """The entries of a `TRUSTED_PROXY_IPS` value that are not loopback, in order.

    Loopback is an entry equal to `::1`, `::1/128` or `localhost`, or one that starts with `127.`;
    spaces around an entry and empty entries do not count. The installer's bash function follows
    this rule too (`PROXY_CASES` is run against both), so the two cannot disagree about a proxy.
    """
    entries = (part.strip() for part in value.split(","))
    return [e for e in entries if e and e not in _LOOPBACK_ENTRIES and not e.startswith("127.")]


def visit_bypasses_the_proxy(request: Request) -> bool:
    """Behind a proxy, a visit not through it (#2083) nor on the name and origin it gives (#2166)."""
    settings = get_settings()
    if not bypassed(request, proxies_outside_the_box(settings.TRUSTED_PROXY_IPS)):
        return False
    configured, origin = settings.WEBAUTHN_RP_ID.strip().lower(), settings.WEBAUTHN_ORIGIN.strip()
    if origin and _origin(_visit_origin(request)) != _origin(origin):
        return True  # the verify holds the browser to the configured origin, its port included
    name = visit_name(request)
    return not (name_fits(name, configured, origin) if configured else _on_an_operators_certificate(name))


def _on_an_operators_certificate(name: str) -> bool:
    """`name` is on the certificate `TLS_CERT_FILE` names, one the box's own authority did not issue
    (`TLS_CA_FILE`, or the `ca.crt` `local_tls.sh` keeps beside it), as that names its `.local` name."""
    cert_file = tls_cert_file()
    if not (name and cert_file and name in (n.lower() for n in read_certificate(cert_file).names)):
        return False
    try:
        cert = x509.load_pem_x509_certificate(Path(cert_file).read_bytes())
    except (OSError, ValueError):
        return False
    named = tls_cert_file(line="TLS_CA_FILE")
    for ca_file in filter(None, (named, str(Path(cert_file).with_name("ca.crt")))):
        try:
            authority = x509.load_pem_x509_certificate(Path(ca_file).read_bytes())
        except (OSError, ValueError):
            if ca_file == named:
                return False  # unread, it could be the box's own
            continue
        try:
            cert.verify_directly_issued_by(authority)
        except (ValueError, TypeError, InvalidSignature):
            continue
        return False
    return True


def _visit_origin(request: Request) -> str:
    if seen := request.headers.get("origin", "").strip():
        return seen
    proto, host = request.url.scheme, ""
    if forwarded_headers_trusted(request):  # as `auth._request_origin` reads it with none configured
        proto = request.headers.get("x-forwarded-proto", proto).split(",", 1)[0].strip() or proto
        host = request.headers.get("x-forwarded-host", "").split(",", 1)[0].strip()
    return f"{proto}://{host or request.headers.get('host', '') or request.url.netloc}"


def _origin(value: str) -> tuple[str, str, int | None]:
    seen = urlsplit(value.strip().lower())
    try:
        port = seen.port
    except ValueError:
        return ("", "", None)
    return (seen.scheme, seen.hostname or "", port or {"http": 80, "https": 443}.get(seen.scheme))


def tls_cert_file(env_file: Path | None = None, line: str = "TLS_CERT_FILE") -> str:
    """`TLS_CERT_FILE` (or another `line`) as `.env` has it, read the way the frontend's copy is
    made. Empty when the line is empty or absent, or when there is no `.env` to read.

    Not a settings field: only the frontend serves TLS. The value is already decoded as the
    frontend reads it from its copy, quotes included, so it is only trimmed, as the frontend trims it.
    """
    try:
        text = (env_file or env_file_path()).read_text(encoding="utf-8")
    except OSError:
        return ""
    return frontend_env_values(text).get(line, "").strip()


@dataclass(frozen=True)
class CertificateFacts:
    """What the dashboard's certificate says, or `readable=False` when it could not be read."""

    readable: bool
    names: list[str] = field(default_factory=list)
    expires_on: date | None = None


def read_certificate(path: str) -> CertificateFacts:
    """The DNS names on a PEM certificate and the day it expires (UTC). A file that is missing,
    unreadable or not a certificate is reported as unreadable, never raised."""
    try:
        cert = x509.load_pem_x509_certificate(Path(path).read_bytes())
    except (OSError, ValueError):
        return CertificateFacts(readable=False)
    try:
        san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        names = [str(name) for name in san.get_values_for_type(x509.DNSName)]
    except x509.ExtensionNotFound:
        names = []
    return CertificateFacts(readable=True, names=names, expires_on=cert.not_valid_after_utc.date())


def visit_name(request: Request) -> str:
    """The host this visit came in on, as a passkey would be bound to it with no name configured.

    `auth._request_rp_id` past its configured-name shortcut, as the screen needs it beside the name:
    the forwarded host from a trusted proxy, else the Host header, without its port (the two are held
    equal in `test_system_connection.py`). Empty when there is no host."""
    forwarded_host = ""
    if forwarded_headers_trusted(request):
        forwarded_host = request.headers.get("x-forwarded-host", "").split(",", 1)[0].strip()
    host = (forwarded_host or request.headers.get("host", "") or request.url.netloc).strip()
    if not host:
        return request.url.hostname or ""
    if host.startswith("[") and "]" in host:
        name = host[1 : host.index("]")]
    else:
        name = host.rsplit(":", 1)[0] if ":" in host else host
    return (urlsplit(f"https://{name}").hostname or name).strip()


def name_fits(host: str, rp_id: str, origin: str = "") -> bool:
    """Whether a passkey under `rp_id` signs in on `host`: `origin`'s host, else the name (#2020)."""
    host, rp_id = host.strip().lower(), rp_id.strip().lower()
    expected = (urlsplit(origin.strip()).hostname or "") if origin.strip() else rp_id
    return host == expected and (host == rp_id or host.endswith("." + rp_id))
