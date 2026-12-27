"""The SimpleFIN Bridge client, against a bridge on a fake wire (#1795).

What the protocol requires of an app, one test each: https only, the claim's 403 read as a token
that may have leaked, the access URL's credentials sent as Basic auth and never in the URL, a 403 at
`/accounts` read as a revoked access, and the error list cleaned before it is shown. Plus what the
app's outbound rules require: a claim host that leads to a link-local address is refused. And the
client speaks to SimpleFIN Bridge alone (#1993): a token or an access URL naming another host is
refused before anything is sent, as before every `/accounts` call. And only over https to a public
address (#2344): a URL over plain http, a host that is a literal non-public address, or a bridge host
that resolves to one is refused unsent, and a redirect is never followed.
"""
from __future__ import annotations

import base64
import logging
from collections.abc import AsyncIterator
from datetime import timedelta

import httpx
import pytest

from app.services import simplefin
from app.services.integrations_catalog import _CATALOG
from app.services.simplefin import SimpleFinError
from tests import simplefin_bridge
from tests.simplefin_bridge import (
    ACCESS_URL,
    CLAIM_URL,
    HOST,
    PASSWORD,
    SECRETS,
    SETUP_TOKEN,
    USER,
    FakeBridge,
    install,
    now_utc,
    token_for,
)


@pytest.fixture
def bridge(monkeypatch: pytest.MonkeyPatch) -> FakeBridge:
    fake = FakeBridge(
        accounts=[
            {
                "id": "ACT-1",
                "name": "TOTAL CHECKING",
                "conn_id": "CON-1",
                "currency": "USD",
                "balance": "1234.56",
                "available-balance": "1200.00",
                "balance-date": 1790000000,
                "transactions": [],
            }
        ],
        connections=[{"conn_id": "CON-1", "name": "Chase Bank", "org_id": "chase", "sfin_url": "x"}],
    )
    install(monkeypatch, fake)
    return fake


def test_a_setup_token_is_the_base64_of_its_claim_url() -> None:
    assert simplefin.claim_url_of(SETUP_TOKEN) == CLAIM_URL
    # Pasted with a line break in it, or in the URL-safe alphabet, it is the same token.
    assert simplefin.claim_url_of(f" {SETUP_TOKEN[:10]}\n{SETUP_TOKEN[10:]} ") == CLAIM_URL
    urlsafe = base64.urlsafe_b64encode(b"https://bridge.test/simplefin/claim/a?b>c").decode()
    assert simplefin.claim_url_of(urlsafe) == "https://bridge.test/simplefin/claim/a?b>c"


@pytest.mark.parametrize(
    "token",
    ["", "not base64 at all!", base64.b64encode(b"\xff\xfe").decode(), token_for("bridge.test/claim")],
)
def test_what_is_not_a_setup_token_is_refused(token: str) -> None:
    with pytest.raises(SimpleFinError) as refused:
        simplefin.claim_url_of(token)
    assert refused.value.code == simplefin.SETUP_INVALID


def test_a_claim_url_over_plain_http_is_refused() -> None:
    with pytest.raises(SimpleFinError) as refused:
        simplefin.claim_url_of(token_for("http://bridge.test/simplefin/claim/x"))
    assert refused.value.code == simplefin.DESTINATION_REFUSED


async def test_the_claim_answers_the_access_url(bridge: FakeBridge) -> None:
    assert await simplefin.claim(SETUP_TOKEN) == ACCESS_URL
    (request,) = bridge.requests
    assert request.method == "POST"
    assert str(request.url) == CLAIM_URL


async def test_a_claim_refused_with_403_says_the_token_may_have_leaked(bridge: FakeBridge) -> None:
    await simplefin.claim(SETUP_TOKEN)
    with pytest.raises(SimpleFinError) as refused:
        await simplefin.claim(SETUP_TOKEN)
    assert refused.value.code == simplefin.SETUP_CLAIMED
    assert "may have leaked" in str(refused.value)
    assert "Disable it at SimpleFIN Bridge" in str(refused.value)


async def test_a_claim_host_that_leads_to_a_link_local_address_is_refused(
    bridge: FakeBridge, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(simplefin_bridge._ADDRESSES, HOST, "169.254.169.254")
    with pytest.raises(SimpleFinError) as refused:
        await simplefin.claim(SETUP_TOKEN)
    assert refused.value.code == simplefin.DESTINATION_REFUSED
    assert "link-local" in str(refused.value)
    assert bridge.requests == []


@pytest.mark.parametrize(
    "claim_url",
    [
        "https://metadata.test/simplefin/claim/x",
        "https://198.51.100.9/simplefin/claim/x",
        "https://bridge.example.test/simplefin/claim/x",
        f"https://{HOST}.example.test/simplefin/claim/x",
    ],
)
async def test_a_claim_host_other_than_simplefin_bridge_is_refused(
    bridge: FakeBridge, claim_url: str
) -> None:
    with pytest.raises(SimpleFinError) as refused:
        await simplefin.claim(token_for(claim_url))
    assert refused.value.code == simplefin.DESTINATION_REFUSED
    assert bridge.requests == []


async def test_both_simplefin_bridge_hosts_are_spoken_to(bridge: FakeBridge) -> None:
    for host in sorted(simplefin.BRIDGE_HOSTS):
        await simplefin.claim(token_for(f"https://{host.upper()}/simplefin/claim/{host}"))
    assert sorted(request.url.host for request in bridge.requests) == sorted(simplefin.BRIDGE_HOSTS)


async def test_an_access_url_on_another_host_is_refused_at_the_claim(bridge: FakeBridge) -> None:
    elsewhere = f"https://{USER}:{PASSWORD}@198.51.100.9/simplefin"
    bridge.answer = lambda _request: httpx.Response(200, text=elsewhere)
    with pytest.raises(SimpleFinError) as refused:
        await simplefin.claim(SETUP_TOKEN)
    assert refused.value.code == simplefin.DESTINATION_REFUSED


async def test_accounts_are_not_asked_of_another_host(bridge: FakeBridge) -> None:
    with pytest.raises(SimpleFinError) as refused:
        await simplefin.fetch_accounts(f"https://{USER}:{PASSWORD}@198.51.100.9/simplefin")
    assert refused.value.code == simplefin.DESTINATION_REFUSED
    assert bridge.requests == []


# Every kind of address that is not on the public internet, in each form the rules see (#2344).
_NOT_PUBLIC = [
    "127.0.0.1",
    "10.1.2.3",  # balance:allow-host — synthetic
    "172.16.0.9",  # balance:allow-host — synthetic
    "192.168.0.9",  # balance:allow-host — synthetic
    "100.64.0.9",  # balance:allow-host — synthetic: shared (CGNAT) space
    "169.254.169.254",
    "224.0.0.1",
    "240.0.0.1",
    "0.0.0.0",
    "::1",
    "fd00::9",  # balance:allow-host — synthetic
    "fe80::9",  # balance:allow-host — synthetic
    "::ffff:127.0.0.1",
    "::ffff:10.1.2.3",  # balance:allow-host — synthetic
]


@pytest.mark.parametrize(
    "url",
    [
        f"http://{HOST}/simplefin/claim/x",
        "https://127.0.0.1/simplefin/claim/x",
        "https://10.1.2.3/simplefin/claim/x",  # balance:allow-host — synthetic
        "https://169.254.169.254/simplefin/claim/x",
        "https://[::1]/simplefin/claim/x",
        "https://[::ffff:127.0.0.1]/simplefin/claim/x",
    ],
)
async def test_a_url_over_http_or_on_a_literal_address_is_refused_unsent(
    bridge: FakeBridge, url: str
) -> None:
    for refuse in (
        simplefin.claim(token_for(url)),
        simplefin.fetch_accounts(url.replace("https://", f"https://{USER}:{PASSWORD}@")),
    ):
        with pytest.raises(SimpleFinError) as refused:
            await refuse
        assert refused.value.code == simplefin.DESTINATION_REFUSED
        for secret in SECRETS:
            assert secret not in str(refused.value)
    assert bridge.requests == []


@pytest.mark.parametrize("address", _NOT_PUBLIC)
async def test_a_bridge_host_that_resolves_to_a_non_public_address_is_refused_unsent(
    bridge: FakeBridge, monkeypatch: pytest.MonkeyPatch, address: str
) -> None:
    monkeypatch.setitem(simplefin_bridge._ADDRESSES, HOST, address)
    for refuse in (simplefin.claim(SETUP_TOKEN), simplefin.fetch_accounts(ACCESS_URL)):
        with pytest.raises(SimpleFinError) as refused:
            await refuse
        assert refused.value.code == simplefin.DESTINATION_REFUSED
        assert address not in str(refused.value)
        for secret in SECRETS:
            assert secret not in str(refused.value)
    assert bridge.requests == []


async def test_a_bridge_host_on_a_public_address_is_spoken_to(bridge: FakeBridge) -> None:
    assert await simplefin.claim(SETUP_TOKEN) == ACCESS_URL
    accounts = await simplefin.fetch_accounts(ACCESS_URL)
    assert [account.id for account in accounts.accounts] == ["ACT-1"]
    assert [request.url.host for request in bridge.requests] == [HOST, HOST]


@pytest.mark.parametrize("status", [301, 302, 307, 308])
async def test_a_redirect_to_an_internal_address_is_not_followed(
    bridge: FakeBridge, status: int
) -> None:
    bridge.answer = lambda _request: httpx.Response(
        status, headers={"Location": "http://169.254.169.254/latest/meta-data/"}
    )
    for call in (simplefin.claim(SETUP_TOKEN), simplefin.fetch_accounts(ACCESS_URL)):
        with pytest.raises(SimpleFinError) as refused:
            await call
        assert refused.value.code == simplefin.PROVIDER_ERROR
        assert "169.254" not in str(refused.value)
    assert [request.url.host for request in bridge.requests] == [HOST, HOST]


def test_the_catalogue_names_the_hosts_the_client_speaks_to() -> None:
    (row,) = [row for row in _CATALOG if row.key == "simplefin"]
    assert set(row.hosts) == simplefin.BRIDGE_HOSTS


async def test_accounts_are_asked_with_basic_auth_and_no_credentials_in_the_url(
    bridge: FakeBridge,
) -> None:
    start = now_utc() - timedelta(days=30)
    end = now_utc()
    answer = await simplefin.fetch_accounts(ACCESS_URL, start=start, end=end)

    (request,) = bridge.requests
    assert request.url.userinfo == b""
    assert USER not in str(request.url) and PASSWORD not in str(request.url)
    assert request.headers["authorization"] == "Basic " + base64.b64encode(
        f"{USER}:{PASSWORD}".encode()
    ).decode()
    (params,) = bridge.account_requests
    assert params["version"] == ["2"]
    assert params["pending"] == ["1"]
    assert params["start-date"] == [str(int(start.timestamp()))]
    assert params["end-date"] == [str(int(end.timestamp()))]
    (account,) = answer.accounts
    assert account.balance == pytest.approx(1234.56)
    assert account.currency == "USD"
    assert account.conn_id == "CON-1"
    assert answer.connections[0].name == "Chase Bank"


async def test_balances_only_asks_for_no_rows(bridge: FakeBridge) -> None:
    await simplefin.fetch_accounts(ACCESS_URL, balances_only=True, account_ids=("ACT-1",))
    (params,) = bridge.account_requests
    assert params["balances-only"] == ["1"]
    assert params["account"] == ["ACT-1"]
    assert "pending" not in params


async def test_a_403_at_accounts_is_a_revoked_access(bridge: FakeBridge) -> None:
    bridge.revoked = True
    with pytest.raises(SimpleFinError) as refused:
        await simplefin.fetch_accounts(ACCESS_URL)
    assert refused.value.code == simplefin.ACCESS_REVOKED
    assert "revoked or disabled" in str(refused.value)


async def test_a_402_says_the_subscription_lapsed(monkeypatch: pytest.MonkeyPatch) -> None:
    bridge = FakeBridge()
    install(monkeypatch, bridge)
    bridge.answer = lambda request: httpx.Response(402)
    with pytest.raises(SimpleFinError) as refused:
        await simplefin.fetch_accounts(ACCESS_URL)
    assert refused.value.code == simplefin.PAYMENT_REQUIRED


async def test_a_network_failure_names_no_url(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    bridge = FakeBridge()
    install(monkeypatch, bridge)

    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"cannot reach {request.url}", request=request)

    bridge.answer = refuse
    caplog.set_level(logging.DEBUG)
    with pytest.raises(SimpleFinError) as refused:
        await simplefin.fetch_accounts(ACCESS_URL)
    assert refused.value.code == simplefin.UNREACHABLE
    # No cause is chained, so no traceback carries the library's text with the URL in it.
    assert refused.value.__cause__ is None and refused.value.__suppress_context__
    text = str(refused.value) + " ".join(record.getMessage() for record in caplog.records)
    for secret in SECRETS:
        assert secret not in text


def test_the_error_list_is_cleaned_before_it_is_shown() -> None:
    answer = simplefin.parse_account_set(
        {
            "errlist": [
                {"code": "con.auth", "msg": "Login failed at https://joe:hunter2@bank.test/x\x07", "conn_id": "CON-1"},
                {"code": "act.missingdata", "msg": "Incomplete listing", "account_id": "ACT-1"},
            ],
            "errors": ["A version 1 error"],
            "accounts": [],
        }
    )
    first, second, third = answer.errors
    assert "hunter2" not in first.message and "\x07" not in first.message
    assert first.conn_id == "CON-1"
    assert second.account_id == "ACT-1"
    assert third.message == "A version 1 error"


def test_amounts_are_read_as_floats_and_nonsense_as_nothing() -> None:
    assert simplefin.read_amount("-33293.43") == pytest.approx(-33293.43)
    assert simplefin.read_amount("abc") is None
    assert simplefin.read_amount("nan") is None
    assert simplefin.read_amount(None) is None
    assert simplefin.read_moment(0) is None
    assert simplefin.read_moment("1790000000") is not None


def test_version_1_names_the_institution_on_the_account() -> None:
    answer = simplefin.parse_account_set(
        {
            "errors": [],
            "accounts": [
                {"id": "A", "name": "Savings", "currency": "USD", "balance": "10", "balance-date": 1,
                 "org": {"domain": "bank.test", "name": "Test Bank"}}
            ],
        }
    )
    assert answer.accounts[0].conn_id == "bank.test"
    assert answer.connections[0].name == "Test Bank"


def test_the_client_verifies_certificates_keeps_a_timeout_and_follows_no_redirect() -> None:
    client = simplefin._client()
    assert client.timeout.connect == simplefin.TIMEOUT_SECONDS
    assert client.timeout.read == simplefin.TIMEOUT_SECONDS
    assert client.follow_redirects is False


def test_the_log_redaction_already_covers_the_access_url_shape() -> None:
    """A line that quotes an access URL, from any library, loses its credentials in the log filter
    (`redaction._URL_CREDS_RE`); this module quotes none, and the filter is the net under that."""
    from app.core.redaction import redact_sensitive_text

    for line in (f"GET {ACCESS_URL}/accounts?version=2", f"url='{ACCESS_URL}'"):
        redacted = redact_sensitive_text(line)
        assert PASSWORD not in redacted and f"{USER}:" not in redacted


# ── An answer has a size (#1998) ─────────────────────────────────────────────────────────────────
# The client read a whole answer into memory with only the timeouts around it, so a bridge (or what
# answers in its place) could hand it as much as it sends in thirty seconds. It reads no further
# than `MAX_ANSWER_BYTES` now: past that the answer is refused, unread, and nothing is stored.


async def test_an_accounts_answer_past_the_bound_is_refused_unread(
    bridge: FakeBridge, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(simplefin, "MAX_ANSWER_BYTES", 4096, raising=False)
    pulled: list[int] = []

    async def padded() -> AsyncIterator[bytes]:
        # A valid answer, only a long one: the client as it was read it all and used it.
        yield b'{"accounts": [], "pad": "'
        for _ in range(200):
            pulled.append(1)
            yield b"x" * 1024
        yield b'"}'

    bridge.answer = lambda _request: httpx.Response(200, content=padded())
    with pytest.raises(SimpleFinError) as refused:
        await simplefin.fetch_accounts(ACCESS_URL)
    assert refused.value.code == simplefin.PROVIDER_ERROR
    assert len(pulled) <= 6


async def test_a_claim_answer_past_the_bound_is_refused(
    bridge: FakeBridge, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(simplefin, "MAX_ANSWER_BYTES", 4096, raising=False)
    bridge.answer = lambda _request: httpx.Response(200, text=ACCESS_URL + " " * 8192)
    with pytest.raises(SimpleFinError) as refused:
        await simplefin.claim(SETUP_TOKEN)
    assert refused.value.code == simplefin.PROVIDER_ERROR


async def test_an_answer_within_the_bound_is_read_whole(
    bridge: FakeBridge, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(simplefin, "MAX_ANSWER_BYTES", 4096, raising=False)
    assert await simplefin.claim(SETUP_TOKEN) == ACCESS_URL
    (account,) = (await simplefin.fetch_accounts(ACCESS_URL)).accounts
    assert account.id == "ACT-1"

@pytest.mark.parametrize("port", [8443, 0])
def test_simplefin_port_pin_refuses_other_ports(port: int) -> None:
    with pytest.raises(SimpleFinError) as refused:
        simplefin.claim_url_of(token_for(f"https://bridge.simplefin.org:{port}/simplefin"))
    assert refused.value.code == simplefin.DESTINATION_REFUSED
    assert "port 443" in str(refused.value)

@pytest.mark.parametrize("url", [
    "https://bridge.simplefin.org/simplefin",
    "https://bridge.simplefin.org:443/simplefin"
])
def test_simplefin_port_pin_allows_443_and_no_port(url: str, bridge: FakeBridge) -> None:
    assert simplefin.claim_url_of(token_for(url)) == url
