"""Settings → System says what the installer chose: proxy or direct, who does HTTPS, the passkey name (#1814).

The installer reads two facts off the box and writes its choice into `backend/.env`: a proxy
outside the box in `TRUSTED_PROXY_IPS`, and `TLS_CERT_FILE` set, empty or absent. It leaves
`WEBAUTHN_RP_ID` empty on a box that already has passkeys. `GET /system/connection` reads the same
facts back, so the operator sees them without opening `.env`, and it says when the passkeys cannot
sign in from the address of this visit: a name is configured and this visit's host is not the one a
ceremony accepts, the host of `WEBAUTHN_ORIGIN` when that is set and else the name itself (a name
below it is refused since #2020). Without a configured name the registration name is not stored
anywhere, so nothing is claimed about it.

`PROXY_CASES` is the one table for "outside the box": the installer's bash function follows the same
rule, and the table is run against both.

What the screen says about passkeys on this visit is the table of #2083 (`passkey_notice`, one
test per row below): behind a proxy, a visit that did not come through it hears that passkeys work
through your own domain, before anything else; a configured name that does not fit this visit is a
warning, worded by whether passkeys exist.
"""

from __future__ import annotations

import ipaddress
import itertools
from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path
from typing import cast

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request

from app.api.v1.endpoints import auth as auth_endpoints
from app.core.config import get_settings
from app.main import app
from app.models.auth import AuthUser, AuthWebAuthnCredential
from app.services.connection_status import proxies_outside_the_box, visit_name
from tests.test_auth_flow import _complete_setup

URL = "/api/v1/system/connection"
LAN_VISITOR = "203.0.113.9"
PROXY_ENTRY = "198.51.100.5"
#: The `X-Forwarded-For` the backend gets from the bundled proxy: the hop that proxy saw, last.
THROUGH_THE_PROXY = {"X-Forwarded-For": f"203.0.113.50, {PROXY_ENTRY}"}
ON_THE_LAN = {"X-Forwarded-For": LAN_VISITOR}
RP_ID = "balance.example"
CERT_NAMES = ["balance.local", "balance"]
CERT_EXPIRES = date(2027, 11, 2)

#: `TRUSTED_PROXY_IPS` as written → the entries outside the box, in order. Loopback is an entry equal
#: to `::1`, `::1/128` or `localhost`, or one that starts with `127.`; spaces around an entry and
#: empty entries do not count.
PROXY_CASES: list[tuple[str, list[str]]] = [
    ("", []),
    (",,,", []),
    ("127.0.0.1,::1", []),
    ("  127.0.0.1 ,  ::1  ", []),
    ("::1/128", []),
    ("localhost", []),
    ("127.0.0.0/8", []),
    ("127.1.2.3", []),
    ("::1,::1/128,localhost,127.0.0.1", []),
    ("127.0.0.1,::1,198.51.100.5", ["198.51.100.5"]),
    ("198.51.100.0/24", ["198.51.100.0/24"]),
    ("127.0.0.1,::1, 198.51.100.0/24 ", ["198.51.100.0/24"]),
    (" 203.0.113.2 , 127.0.0.1,,  ,fd00::1 ", ["203.0.113.2", "fd00::1"]),
    ("2001:db8::7,::1", ["2001:db8::7"]),
    ("fd00::/64,203.0.113.0/24", ["fd00::/64", "203.0.113.0/24"]),
    ("1127.0.0.1", ["1127.0.0.1"]),
    ("::ffff:127.0.0.1", ["::ffff:127.0.0.1"]),
    ("::1/64", ["::1/64"]),
]


@pytest.mark.parametrize(("value", "expected"), PROXY_CASES)
def test_proxies_outside_the_box(value: str, expected: list[str]) -> None:
    assert proxies_outside_the_box(value) == expected


# ── the fixtures: a `.env` of the test's own, a certificate, the passkey rows ──────────────────


@pytest.fixture(scope="module")
def certificate(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A throwaway self-signed certificate for `CERT_NAMES`, valid until `CERT_EXPIRES`."""
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, CERT_NAMES[0])])
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(datetime(2026, 1, 1, tzinfo=UTC))
        .not_valid_after(datetime(2027, 11, 2, 12, 0, tzinfo=UTC))
        .add_extension(
            x509.SubjectAlternativeName(
                [x509.DNSName(name) for name in CERT_NAMES]
                + [x509.IPAddress(ipaddress.ip_address("192.0.2.35"))]
            ),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )
    path = tmp_path_factory.mktemp("tls") / "server.crt"
    path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    return path


@pytest.fixture
def write_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., None]:
    """Point `.env` at a file of this test's own and write its lines."""
    env = tmp_path / ".env"
    monkeypatch.setenv("BALANCE_ENV_FILE", str(env))

    def _write(*lines: str) -> None:
        env.write_text("".join(f"{line}\n" for line in lines), encoding="utf-8")

    _write()
    return _write


async def _passkeys(db: AsyncSession, count: int) -> None:
    """A user whose setup is not finished (so the suite's routes stay open) with `count` passkeys."""
    user = AuthUser(username="beheerder", password_hash="unused", totp_enabled=False)
    db.add(user)
    await db.flush()
    for n in range(count):
        db.add(AuthWebAuthnCredential(user_id=user.id, credential_id=f"cred_{n}", credential_public_key=b"\x01"))
    await db.commit()


def _settings(monkeypatch: pytest.MonkeyPatch, *, proxies: str, rp_id: str, origin: str = "") -> None:
    monkeypatch.setattr(get_settings(), "TRUSTED_PROXY_IPS", proxies)
    monkeypatch.setattr(get_settings(), "WEBAUTHN_RP_ID", rp_id)
    monkeypatch.setattr(get_settings(), "WEBAUTHN_ORIGIN", origin)


# ── the combinations through the API ─────────────────────────────────────────────────────────

REACH = ("direct", "proxy")
TLS = ("set", "empty", "absent", "unreadable")
RP = ("set", "empty")
PASSKEYS = (0, 1)
#: Only the name itself fits: since #2020 a ceremony on a name below it is refused without an origin.
VISIT = {"the name": RP_ID, "below it": "app.balance.example", "another name": "balance.lan"}


#: How this visit reached the bundled proxy: through the proxy outside the box, or from the LAN.
VIA = {"the proxy": THROUGH_THE_PROXY, "the LAN": ON_THE_LAN}


FACTORS: tuple[tuple[object, ...], ...] = (REACH, TLS, RP, PASSKEYS, tuple(VISIT), tuple(VIA))
Case = tuple[str, str, str, int, str, str]

# The cross product is 192 cases; most of them only repeat what others already show. The set run
# below is every pair of factor values, plus every case that is not a repeat, all asserted present
# (`test_the_covering_set_keeps_every_pair_and_every_case_that_is_no_repeat`):
#
# - every (reach, rp, passkeys, visit, via): all 48 inputs of the passkey verdict, so every warning
#   and refusal (`past_the_proxy`, `mismatch`, `cannot_add`: 22 of them) and every quiet case at
#   their edge (the #2166 visit on the name itself from the LAN, a name below it since #2020, no
#   passkey against one) is run. TLS reaches that verdict only through the certificate check below.
# - every TLS line against every visit, behind a proxy, from the LAN, with no name configured: the
#   one place the verdict reads the certificate (`_on_an_operators_certificate`), so a certificate
#   that is set, empty, absent or unreadable is each run against each visit's name.
# - every (reach, TLS): what `https` and `certificate` say, the unreadable file among them.
# - every whole answer the 192 give: each distinct (https, certificate, notice, mismatch), 18 of
#   them (`_outcome`, which each case run also holds its own answer to), so an unreadable
#   certificate beside a mismatch and the proxy's HTTPS beside each warning are run as one answer.
# - the production box of 30 September (`test_production_as_measured_on_30_september`).
#
# The row tests below keep their own cases; none of theirs is a point of this grid.
PRODUCTION: Case = ("proxy", "absent", "empty", 1, "the name", "the proxy")


def _required_inputs() -> list[tuple[object, ...]]:
    return list(itertools.product(REACH, RP, PASSKEYS, VISIT, VIA))


def _certificate_reads() -> list[tuple[str, str]]:
    return list(itertools.product(TLS, VISIT))


def _outcome(case: Case) -> tuple[str, str | None, str | None, bool]:
    """What the answer to `case` says, as the case test reads it: https, the certificate (none,
    readable or unreadable), the passkey notice and the mismatch flag."""
    reach, tls, rp, passkeys, visit, via = case
    https = "local" if tls in ("set", "unreadable") else ("proxy" if reach == "proxy" else "none")
    misfit = rp == "set" and visit != "the name"
    if reach == "proxy" and via == "the LAN" and not (rp == "set" and visit == "the name"):
        notice: str | None = "past_the_proxy"
    elif misfit:
        notice = "mismatch" if passkeys else "cannot_add"
    else:
        notice = None
    certificate = {"set": "readable", "unreadable": "unreadable"}.get(tls)
    return https, certificate, notice, passkeys > 0 and misfit


def _pairs(case: tuple[object, ...]) -> set[tuple[int, object, int, object]]:
    return {(i, case[i], j, case[j]) for i, j in itertools.combinations(range(len(case)), 2)}


def _covering_set() -> list[Case]:
    """The cases run, built the same way every time: the required ones first, each passkey input
    given the TLS line that covers most pairs still missing, then each whole answer not yet given
    by the case that covers most pairs still missing, then the greedy all-pairs fill."""
    every = cast(list[Case], list(itertools.product(*FACTORS)))
    rows: list[Case] = [PRODUCTION]
    rows += [("proxy", tls, "empty", TLS.index(tls) % 2, visit, "the LAN") for tls, visit in _certificate_reads()]
    missing = set().union(*(_pairs(case) for case in every)) - set().union(*(_pairs(row) for row in rows))
    for reach, rp, passkeys, visit, via in _required_inputs():
        if any(row[:1] + row[2:] == (reach, rp, passkeys, visit, via) for row in rows):
            continue
        options = [cast(Case, (reach, tls, rp, passkeys, visit, via)) for tls in TLS]
        row = max(options, key=lambda case: len(_pairs(case) & missing))
        rows.append(row)
        missing -= _pairs(row)
    for outcome in sorted({_outcome(case) for case in every}, key=repr):
        if any(_outcome(row) == outcome for row in rows):
            continue
        row = max((case for case in every if _outcome(case) == outcome), key=lambda case: len(_pairs(case) & missing))
        rows.append(row)
        missing -= _pairs(row)
    while missing:
        row = max(every, key=lambda case: len(_pairs(case) & missing))
        rows.append(row)
        missing -= _pairs(row)
    assert len(rows) == len(set(rows))
    return rows


COVERING_SET = _covering_set()


def test_the_covering_set_keeps_every_pair_and_every_case_that_is_no_repeat() -> None:
    every = cast(list[Case], list(itertools.product(*FACTORS)))
    assert len(every) == 192
    run = set(COVERING_SET)
    assert run <= set(every)
    assert set().union(*(_pairs(case) for case in every)) <= set().union(*(_pairs(case) for case in run))
    inputs = {case[:1] + case[2:] for case in run}
    assert set(_required_inputs()) <= inputs
    reads = {(tls, visit) for reach, tls, rp, _, visit, via in run if (reach, rp, via) == ("proxy", "empty", "the LAN")}
    assert set(_certificate_reads()) <= reads
    assert set(itertools.product(REACH, TLS)) <= {case[:2] for case in run}
    assert PRODUCTION in run
    # The warnings and refusals by name, as the grid's own oracle reads them: 22 inputs, all run.
    warned = [
        case
        for case in _required_inputs()
        if (case[0] == "proxy" and case[4] == "the LAN" and not (case[1] == "set" and case[3] == "the name"))
        or (case[1] == "set" and case[3] != "the name")
    ]
    assert len(warned) == 22 and set(warned) <= inputs
    answers = {_outcome(case) for case in every}
    assert len(answers) == 18 and answers == {_outcome(case) for case in run}
    assert len(run) < len(every)


@pytest.mark.parametrize(("reach", "tls", "rp", "passkeys", "visit", "via"), COVERING_SET)
async def test_each_case_of_the_covering_set(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    write_env: Callable[..., None],
    certificate: Path,
    tmp_path: Path,
    reach: str,
    tls: str,
    rp: str,
    passkeys: int,
    visit: str,
    via: str,
) -> None:
    _settings(
        monkeypatch,
        proxies="127.0.0.1,::1" + (f",{PROXY_ENTRY}" if reach == "proxy" else ""),
        rp_id=RP_ID if rp == "set" else "",
    )
    missing = tmp_path / "no-such.crt"
    tls_line = {
        "set": f"TLS_CERT_FILE={certificate}",
        "empty": "TLS_CERT_FILE=",
        "absent": None,
        "unreadable": f"TLS_CERT_FILE={missing}",
    }[tls]
    write_env(*([tls_line] if tls_line else []))
    await _passkeys(db_session, passkeys)

    # From the default peer, 127.0.0.1: the bundled frontend proxy, trusted, so its
    # X-Forwarded-Host is the host this visit came in on.
    response = await client.get(URL, headers={"X-Forwarded-Host": VISIT[visit], **VIA[via]})
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["reach"] == reach
    assert body["proxies"] == ([PROXY_ENTRY] if reach == "proxy" else [])
    if tls in ("set", "unreadable"):
        assert body["https"] == "local"
    else:
        assert body["https"] == ("proxy" if reach == "proxy" else "none")
    if tls == "set":
        assert body["certificate"] == {
            "file": str(certificate),
            "readable": True,
            "names": CERT_NAMES,
            "expires_on": CERT_EXPIRES.isoformat(),
        }
    elif tls == "unreadable":
        assert body["certificate"] == {"file": str(missing), "readable": False, "names": [], "expires_on": None}
    else:
        assert body["certificate"] is None
    assert body["passkey_name"] == (RP_ID if rp == "set" else "")
    assert body["visit_name"] == VISIT[visit]
    assert body["passkey_count"] == passkeys
    misfit = rp == "set" and visit != "the name"
    assert body["passkey_name_mismatch"] is (passkeys > 0 and misfit)
    # A LAN visit on the configured name itself is not past the proxy (#2166): its passkey is the
    # name's, whatever hop the visit took (split-horizon DNS).
    if reach == "proxy" and via == "the LAN" and not (rp == "set" and visit == "the name"):
        assert body["passkey_notice"] == "past_the_proxy"
    elif misfit:
        assert body["passkey_notice"] == ("mismatch" if passkeys else "cannot_add")
    else:
        assert body["passkey_notice"] is None
    shown = body["certificate"] and ("readable" if body["certificate"]["readable"] else "unreadable")
    answer = (body["https"], shown, body["passkey_notice"], body["passkey_name_mismatch"])
    assert answer == _outcome((reach, tls, rp, passkeys, visit, via))


# ── the cases behind the table, named ──────────────────────────────────────────────────────────


async def test_production_as_measured_on_30_september(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, write_env: Callable[..., None]
) -> None:
    """A proxy doing TLS, one passkey, no name configured, no TLS_CERT_FILE line: nothing is wrong."""
    _settings(monkeypatch, proxies=f"127.0.0.1,::1,{PROXY_ENTRY}", rp_id="")
    await _passkeys(db_session, 1)
    headers = {"X-Forwarded-Host": "balance.example", **THROUGH_THE_PROXY}
    body = (await client.get(URL, headers=headers)).json()
    assert body == {
        "reach": "proxy",
        "proxies": [PROXY_ENTRY],
        "https": "proxy",
        "certificate": None,
        "passkey_name": "",
        "visit_name": "balance.example",
        "passkey_count": 1,
        "passkey_name_mismatch": False,
        "passkey_notice": None,
    }


# ── the table of #2083, one test per row ───────────────────────────────────────────────────────

BEHIND = f"127.0.0.1,::1,{PROXY_ENTRY}"


@pytest.mark.parametrize("passkeys", [0, 1, 3])
async def test_row_1_behind_a_proxy_through_your_domain_the_name_is_this_visits(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, write_env: Callable[..., None],
    passkeys: int,
) -> None:
    _settings(monkeypatch, proxies=BEHIND, rp_id="")
    await _passkeys(db_session, passkeys)
    body = (await client.get(URL, headers={"X-Forwarded-Host": RP_ID, **THROUGH_THE_PROXY})).json()
    assert (body["passkey_name"], body["visit_name"]) == ("", RP_ID)
    assert body["passkey_notice"] is None


@pytest.mark.parametrize("passkeys", [0, 1])
@pytest.mark.parametrize("rp_id", ["", RP_ID, "home.local"])
async def test_row_2_behind_a_proxy_on_the_lan_address_the_calm_notice_goes_first(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, write_env: Callable[..., None],
    rp_id: str, passkeys: int,
) -> None:
    """Any name, any number of passkeys: before rows 4 and 5. Before a name that fits too until
    #2166: a visit on the configured name itself is not past the proxy (`each_case_of_the_covering_set`)."""
    _settings(monkeypatch, proxies=BEHIND, rp_id=rp_id)
    await _passkeys(db_session, passkeys)
    body = (await client.get(URL, headers={"X-Forwarded-Host": "192.0.2.35:3000", **ON_THE_LAN})).json()
    assert body["reach"] == "proxy"
    assert body["passkey_notice"] == "past_the_proxy"
    # The same visit from the LAN, as uvicorn hands it over: the bundled proxy's peer as the client.
    async with AsyncClient(
        transport=ASGITransport(app=app, client=(LAN_VISITOR, 40000)), base_url="http://test"
    ) as visitor:
        body = (await visitor.get(URL, headers=ON_THE_LAN)).json()
    assert body["passkey_notice"] == "past_the_proxy"


@pytest.mark.parametrize("reach", ["direct", "proxy"])
@pytest.mark.parametrize("passkeys", [0, 1])
async def test_row_3_a_configured_name_that_fits_says_nothing(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, write_env: Callable[..., None],
    reach: str, passkeys: int,
) -> None:
    _settings(monkeypatch, proxies=BEHIND if reach == "proxy" else "127.0.0.1,::1", rp_id=RP_ID)
    await _passkeys(db_session, passkeys)
    body = (await client.get(URL, headers={"X-Forwarded-Host": RP_ID, **THROUGH_THE_PROXY})).json()
    assert body["passkey_notice"] is None and body["passkey_name_mismatch"] is False


@pytest.mark.parametrize("reach", ["direct", "proxy"])
@pytest.mark.parametrize("passkeys", [1, 2])
async def test_row_4_a_name_that_does_not_fit_with_passkeys_is_the_mismatch(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, write_env: Callable[..., None],
    reach: str, passkeys: int,
) -> None:
    _settings(monkeypatch, proxies=BEHIND if reach == "proxy" else "127.0.0.1,::1", rp_id="home.local")
    await _passkeys(db_session, passkeys)
    body = (await client.get(URL, headers={"X-Forwarded-Host": RP_ID, **THROUGH_THE_PROXY})).json()
    assert body["passkey_notice"] == "mismatch" and body["passkey_name_mismatch"] is True


@pytest.mark.parametrize("reach", ["direct", "proxy"])
async def test_row_5_a_name_that_does_not_fit_with_no_passkeys_says_none_can_be_added(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, write_env: Callable[..., None],
    reach: str,
) -> None:
    """The case of #2083: `home.local` written by an installer, the visit through the proxy's domain."""
    _settings(monkeypatch, proxies=BEHIND if reach == "proxy" else "127.0.0.1,::1", rp_id="home.local")
    await _passkeys(db_session, 0)
    body = (await client.get(URL, headers={"X-Forwarded-Host": RP_ID, **THROUGH_THE_PROXY})).json()
    assert body["passkey_notice"] == "cannot_add"
    assert body["passkey_name_mismatch"] is False  # still about passkeys that exist (#1814)


async def test_a_name_that_only_ends_in_the_configured_one_does_not_fit(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, write_env: Callable[..., None]
) -> None:
    _settings(monkeypatch, proxies="127.0.0.1,::1", rp_id=RP_ID)
    await _passkeys(db_session, 1)
    body = (await client.get(URL, headers={"X-Forwarded-Host": "evilbalance.example"})).json()
    assert body["passkey_name_mismatch"] is True


async def test_the_configured_name_itself_fits_whatever_its_case(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, write_env: Callable[..., None]
) -> None:
    _settings(monkeypatch, proxies="127.0.0.1,::1", rp_id="Balance.Example")
    await _passkeys(db_session, 2)
    body = (await client.get(URL, headers={"X-Forwarded-Host": "balance.example:3000"})).json()
    assert body["visit_name"] == "balance.example"
    assert body["passkey_count"] == 2
    assert body["passkey_name_mismatch"] is False


#: (WEBAUTHN_RP_ID, WEBAUTHN_ORIGIN, the host this visit comes in on). Lower case and no port: the
#: screen judges names, and what a mixed case or a port does to a ceremony is not its question.
CEREMONY_CASES = [
    (RP_ID, "", RP_ID),
    (RP_ID, "", "app.balance.example"),
    (RP_ID, "", "evilbalance.example"),
    (RP_ID, "", "balance.lan"),
    (RP_ID, "https://app.balance.example", "app.balance.example"),
    (RP_ID, "https://app.balance.example", RP_ID),
    (RP_ID, "https://app.balance.example", "other.balance.example"),
    (RP_ID, "https://balance.lan", "balance.lan"),
]


@pytest.mark.parametrize(("rp_id", "origin", "visit"), CEREMONY_CASES)
async def test_the_warning_is_what_a_ceremony_on_this_visit_meets(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    write_env: Callable[..., None],
    rp_id: str,
    origin: str,
    visit: str,
) -> None:
    """The warning answers what `auth._request_origin` demands (#2020), not a rule of its own.

    A browser on `visit` signs `https://<visit>` and offers a passkey only when the visit is the RP
    ID or below it; the server then wants the origin `_request_origin` builds. The warning is up
    exactly when one of the two refuses, so a page below the name, which the server refuses without
    an origin of the operator's, is warned about."""
    _settings(monkeypatch, proxies="127.0.0.1,::1", rp_id=rp_id, origin=origin)
    await _passkeys(db_session, 1)
    seen = f"https://{visit}"
    browser_offers = visit == rp_id or visit.endswith("." + rp_id)
    ceremony = _req("127.0.0.1", host="127.0.0.1:8000", x_forwarded_host=visit, origin=seen)
    server_accepts = auth_endpoints._request_origin(ceremony) == seen
    body = (await client.get(URL, headers={"X-Forwarded-Host": visit, "Origin": seen})).json()
    assert body["visit_name"] == visit
    assert body["passkey_name_mismatch"] is not (browser_offers and server_accepts)


async def test_a_visitor_outside_the_list_is_not_believed_about_its_host(
    db_session: AsyncSession, client: AsyncClient, monkeypatch: pytest.MonkeyPatch, write_env: Callable[..., None]
) -> None:
    """The visit's name comes from the Host header when the peer is not a trusted proxy."""
    _settings(monkeypatch, proxies="127.0.0.1,::1", rp_id=RP_ID)
    await _passkeys(db_session, 1)
    async with AsyncClient(
        transport=ASGITransport(app=app, client=(LAN_VISITOR, 40000)), base_url="http://test"
    ) as visitor:
        body = (await visitor.get(URL, headers={"X-Forwarded-Host": RP_ID})).json()
    assert body["visit_name"] == "test"
    assert body["passkey_name_mismatch"] is True


async def test_a_file_that_is_not_a_certificate_is_reported_not_a_500(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch, write_env: Callable[..., None], tmp_path: Path
) -> None:
    _settings(monkeypatch, proxies="127.0.0.1,::1", rp_id="")
    garbage = tmp_path / "server.crt"
    garbage.write_text("not a certificate\n", encoding="utf-8")
    write_env(f"TLS_CERT_FILE={garbage}")
    response = await client.get(URL)
    assert response.status_code == 200, response.text
    assert response.json()["certificate"] == {"file": str(garbage), "readable": False, "names": [], "expires_on": None}


async def test_the_last_line_wins_and_spaces_or_quotes_are_not_a_path(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch, write_env: Callable[..., None], certificate: Path
) -> None:
    """`.env` is read the way the frontend's copy of it is: the last line for a name wins."""
    _settings(monkeypatch, proxies="127.0.0.1,::1", rp_id="")
    write_env(f"TLS_CERT_FILE={certificate}", "TLS_CERT_FILE=   ")
    assert (await client.get(URL)).json()["https"] == "none"
    write_env("TLS_CERT_FILE=", f'TLS_CERT_FILE="{certificate}"')
    body = (await client.get(URL)).json()
    assert body["https"] == "local"
    assert body["certificate"]["readable"] is True


async def test_quotes_inside_the_quotes_stay_part_of_the_path_as_the_frontend_opens_it(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch, write_env: Callable[..., None], certificate: Path
) -> None:
    """The value is decoded once, as the frontend reads it: a quoted `'path'` is that path with its
    single quotes, a file the frontend cannot open, not the certificate itself."""
    _settings(monkeypatch, proxies="127.0.0.1,::1", rp_id="")
    write_env(f"TLS_CERT_FILE=\"'{certificate}'\"")
    body = (await client.get(URL)).json()
    assert body["certificate"]["file"] == f"'{certificate}'"
    assert body["certificate"]["readable"] is False


async def test_no_env_file_reads_as_no_certificate(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("BALANCE_ENV_FILE", str(tmp_path / "missing.env"))
    _settings(monkeypatch, proxies="127.0.0.1,::1", rp_id="")
    response = await client.get(URL)
    assert response.status_code == 200, response.text
    assert response.json()["https"] == "none"


async def test_it_asks_for_a_session_like_the_rest_of_system(client: AsyncClient, write_env: Callable[..., None]) -> None:
    await _complete_setup(client)  # signs `client` in
    assert (await client.get(URL)).status_code == 200
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as stranger:
        assert (await stranger.get(URL)).status_code == 401


async def test_the_demo_does_not_have_it(client: AsyncClient, monkeypatch: pytest.MonkeyPatch, write_env: Callable[..., None]) -> None:
    monkeypatch.setattr(get_settings(), "DEMO_INSTANCE", True)
    monkeypatch.setenv("BALANCE_DEMO_SUBPROCESS", "true")
    assert (await client.get(URL)).status_code == 404


# ── the visit's name is the one a passkey registered now would get ─────────────────────────────


def _req(peer: str, **headers: str) -> Request:
    raw = [(k.replace("_", "-").encode(), v.encode()) for k, v in headers.items()]
    return Request(
        {
            "type": "http",
            "method": "GET",
            "scheme": "http",
            "path": "/",
            "headers": raw,
            "client": (peer, 12345),
            "server": ("test", 80),
            "query_string": b"",
        }
    )


VISITS = [
    _req("127.0.0.1", host="127.0.0.1:8000", x_forwarded_host="balance.example"),
    _req("127.0.0.1", host="127.0.0.1:8000", x_forwarded_host="balance.example:3000, other.example"),
    _req("127.0.0.1", host="balance.lan:3000"),
    _req(LAN_VISITOR, host="balance.lan:3000", x_forwarded_host="evil.example"),
    _req(LAN_VISITOR, host="[fd00::5]:3000"),  # balance:allow-host — a synthetic LAN host
    _req(LAN_VISITOR, host="Balance.LAN"),
]


@pytest.mark.parametrize("request_", VISITS)
def test_the_visit_name_is_what_registration_would_use(request_: Request, monkeypatch: pytest.MonkeyPatch) -> None:
    """With no name configured, `auth._request_rp_id` IS the visit's name; the endpoint derives it
    beside that function because a configured name short-cuts it, and the two must not drift."""
    monkeypatch.setattr(get_settings(), "WEBAUTHN_RP_ID", "")
    derived = auth_endpoints._request_rp_id(request_)
    assert visit_name(request_) == derived
    # A configured name changes what registration uses, not where this visit came in.
    monkeypatch.setattr(get_settings(), "WEBAUTHN_RP_ID", RP_ID)
    assert visit_name(request_) == derived
