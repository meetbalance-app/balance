"""The browser suite's mock bank answers the real client, checks its signature, and stays on this machine (#1949).

`scripts/e2e_mock_bank.py` stands in for Enable Banking in the E2E stack, where
`frontend/e2e/enable-banking-roundtrip.spec.ts` drives it through a browser. This file holds the
two promises that spec cannot see: a call signed with another key is refused, as the real API
refuses it, and a redirect address off this machine is refused, so the mock never sends a browser
out. The walk through every endpoint is here too, on the client the backend uses, so a change to
the client that the mock no longer answers fails in seconds rather than in a browser run.
"""

from __future__ import annotations

import importlib.util
import threading
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import ModuleType
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from app.core.config import get_settings
from app.services.enable_banking import EnableBankingClient, EnableBankingError

MOCK = Path(__file__).resolve().parents[2] / "scripts" / "e2e_mock_bank.py"
APP_ID = "mock-bank-test"


def _pem() -> bytes:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048).private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("e2e_mock_bank", MOCK)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def mock(tmp_path: Path) -> Iterator[tuple[ModuleType, str, Path]]:
    """The mock on a free loopback port, holding the key at a path of its own; its base URL."""
    module = _load()
    key = tmp_path / "balance.pem"
    key.write_bytes(_pem())
    key.chmod(0o600)
    module.Handler.bank = module.Bank(key, APP_ID)
    server = ThreadingHTTPServer(("127.0.0.1", 0), module.Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield module, f"http://127.0.0.1:{server.server_address[1]}", key
    server.shutdown()
    server.server_close()


@pytest.fixture
def client_on(mock: tuple[ModuleType, str, Path]) -> Iterator[Path]:
    """The backend's settings pointed at the mock, as the E2E stack points them: its base URL, the
    app-id and a copy of its key. Yields the key file the client signs with."""
    _, base_url, key = mock
    signing_key = key.with_name("client.pem")
    signing_key.write_bytes(key.read_bytes())
    signing_key.chmod(0o600)
    settings = get_settings()
    moved = {
        "ENABLE_BANKING_BASE_URL": base_url,
        "ENABLE_BANKING_APP_ID": APP_ID,
        "ENABLE_BANKING_CERT_PATH": signing_key,
    }
    previous = {name: getattr(settings, name) for name in moved}
    for name, value in moved.items():
        object.__setattr__(settings, name, value)
    yield signing_key
    for name, value in previous.items():
        object.__setattr__(settings, name, value)


async def test_the_real_client_walks_the_mock_from_consent_to_bookings(
    mock: tuple[ModuleType, str, Path], client_on: Path
) -> None:
    module, base_url, _ = mock
    today = datetime.now(UTC).date()  # the day the mock dates its bookings by
    async with EnableBankingClient() as client:
        assert await client.consent_days(module.BANK, "NL") == 180
        url = await client.start_auth(
            module.BANK, "NL", "http://localhost:3000/api/v1/sync/callback", state="the-state"
        )
        assert url.startswith(f"{base_url}/consent/")
        assert "Allow access" in httpx.get(url).text
        back = httpx.get(f"{url}/approve")
        assert back.status_code == 302
        sent_to = urlsplit(back.headers["location"])
        assert (sent_to.hostname, sent_to.path) == ("localhost", "/api/v1/sync/callback")
        query = parse_qs(sent_to.query)
        assert query["state"] == ["the-state"]

        session = await client.create_session(query["code"][0])
        account = session["accounts"][0]
        assert account["account_id"]["iban"].startswith("NL") and "MOCK" in account["account_id"]["iban"]
        with pytest.raises(EnableBankingError) as reused:
            await client.create_session(query["code"][0])
        assert reused.value.error_code == "WRONG_AUTHORIZATION_CODE"
        assert (await client.get_session(session["session_id"]))["status"] == "AUTHORIZED"

        balances = await client.get_balances(account["uid"])
        assert balances[0]["balance_amount"] == {"currency": "EUR", "amount": "1234.56"}
        pages = [
            page
            async for page in client.iter_transaction_pages(
                account["uid"], today - timedelta(days=365), today
            )
        ]
        assert [len(page) for page in pages] == [2, 1]
        rows = [row for page in pages for row in page]
        assert [(r["credit_debit_indicator"], r["transaction_amount"]["amount"]) for r in rows] == [
            ("CRDT", "2500.00"),
            ("DBIT", "52.40"),
            ("DBIT", "19.99"),
        ]

        await client.delete_session(session["session_id"])
        with pytest.raises(EnableBankingError) as closed:
            await client.get_balances(account["uid"])
        assert closed.value.is_session_gone


async def test_every_session_holds_an_account_of_its_own(
    mock: tuple[ModuleType, str, Path], client_on: Path
) -> None:
    module, _, _ = mock
    ibans = set()
    async with EnableBankingClient() as client:
        for _ in range(2):
            url = await client.start_auth(module.BANK, "NL", "http://127.0.0.1:3000/cb", state="s")
            code = parse_qs(urlsplit(httpx.get(f"{url}/approve").headers["location"]).query)["code"][0]
            ibans.add((await client.create_session(code))["accounts"][0]["account_id"]["iban"])
    assert len(ibans) == 2


async def test_a_call_signed_with_another_key_is_refused(
    mock: tuple[ModuleType, str, Path], client_on: Path
) -> None:
    module, base_url, _ = mock
    client_on.write_bytes(_pem())
    async with EnableBankingClient() as client:
        with pytest.raises(EnableBankingError) as refused:
            await client.consent_days(module.BANK, "NL")
    assert refused.value.status_code == 401
    assert httpx.get(f"{base_url}/aspsps").status_code == 401, "no token at all is refused too"


async def test_a_redirect_address_off_this_machine_is_refused(
    mock: tuple[ModuleType, str, Path], client_on: Path
) -> None:
    module, _, _ = mock
    async with EnableBankingClient() as client:
        with pytest.raises(EnableBankingError) as refused:
            await client.start_auth(
                module.BANK, "NL", "https://203.0.113.7/api/v1/sync/callback", valid_days=30
            )
    assert refused.value.error_code == "REDIRECT_URI_NOT_ALLOWED"


def test_its_ibans_carry_a_valid_check() -> None:
    module = _load()
    for number in (1, 1234567, 9_999_999_999):
        value = module.iban(number)
        moved = value[4:] + value[:4]
        assert int("".join(str(int(ch, 36)) for ch in moved)) % 97 == 1, value
