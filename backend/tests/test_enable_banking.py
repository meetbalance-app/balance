"""Coverage for EnableBankingClient: retry/backoff, pagination cap, JWT building (item 8.1)."""
from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from app.core.config import get_settings
from app.services import enable_banking
from app.services.enable_banking import (
    EnableBankingClient,
    EnableBankingError,
    _make_jwt,
    _redact_error_text,
)


def _rsa_pem() -> bytes:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )


def _bare_client() -> EnableBankingClient:
    """Construct a client without touching settings/cert files."""
    client = object.__new__(EnableBankingClient)
    client._base_url = "https://api.enablebanking.com"
    client._app_id = "app-123"
    client._private_key = b""
    client._client = None
    return client


def test_make_jwt_sets_kid_header() -> None:
    pem = _rsa_pem()
    token = _make_jwt("app-xyz", pem)
    headers = jwt.get_unverified_header(token)
    assert headers["kid"] == "app-xyz"
    assert headers["alg"] == "RS256"


def test_the_signing_key_is_parsed_once_not_on_every_request(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """`_make_jwt` handed the PEM bytes to `jwt.encode`, which parsed them again on every request:
    68 ms of CPU each, measured by #1698 (#1776). The key is parsed once, and again only when the
    file holds another key, as after an upload under Settings -> Enable Banking."""
    loads: list[int] = []  # one entry per parse; never the key itself, which would print on a failure
    real_load = jwt.algorithms.load_pem_private_key

    def counted(data: bytes, *args: Any, **kwargs: Any) -> Any:
        loads.append(1)
        return real_load(data, *args, **kwargs)

    monkeypatch.setattr(jwt.algorithms, "load_pem_private_key", counted)
    key_file = tmp_path / "private.pem"
    settings = get_settings().model_copy(
        update={"ENABLE_BANKING_CERT_PATH": key_file, "ENABLE_BANKING_APP_ID": "app-1776"}
    )
    monkeypatch.setattr(enable_banking, "get_settings", lambda: settings)

    def token(client: EnableBankingClient) -> str:
        return client._headers()["Authorization"].removeprefix("Bearer ")

    def signed_by(key: rsa.RSAPrivateKey, signed: str) -> bool:
        claims = jwt.decode(signed, key.public_key(), algorithms=["RS256"], audience="api.enablebanking.com")
        return claims["iss"] == "enablebanking.com"

    first = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    key_file.write_bytes(first.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                             serialization.NoEncryption()))
    client = EnableBankingClient()
    tokens = [token(client) for _ in range(5)] + [token(EnableBankingClient())]
    assert len(loads) == 1, f"the key was parsed {len(loads)} times for {len(tokens)} requests"
    assert all(signed_by(first, signed) for signed in tokens)
    assert jwt.get_unverified_header(tokens[0])["kid"] == "app-1776"

    second = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    key_file.write_bytes(second.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                              serialization.NoEncryption()))
    assert signed_by(second, token(EnableBankingClient())), "a new key file signs with the new key"
    assert len(loads) == 2


@pytest.mark.asyncio
async def test_a_200_whose_body_is_not_json_is_a_provider_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """A 200 with an empty or HTML body left the client as JSONDecodeError, which no caller catches
    as a provider error, and stopped the whole sync (#1776). It is an `EnableBankingError` now,
    asked once, and its message carries the status and the path, not the body."""
    request = httpx.Request("GET", "https://api.enablebanking.com/x")
    for body in (b"", b"<!DOCTYPE html><html><body>CANARY_MAINTENANCE</body></html>"):
        client = _bare_client()
        fake = _FakeAsyncClient([httpx.Response(200, content=body, request=request)])
        client._client = fake
        monkeypatch.setattr(client, "_headers", lambda: {})

        with pytest.raises(EnableBankingError) as exc:
            await client._request_with_retry("GET", "/x")
        assert exc.value.status_code == 200
        assert "/x" in str(exc.value) and "CANARY" not in str(exc.value)
        assert fake.calls == 1


def test_compute_backoff_honours_retry_after() -> None:
    assert EnableBankingClient._compute_backoff(0, "12") == 12.0
    # An invalid header → fall back to exponential (positive, bounded).
    assert EnableBankingClient._compute_backoff(0, "abc") >= 0.05


class _FakeAsyncClient:
    def __init__(self, responses: list[httpx.Response]) -> None:
        self._responses = responses
        self.calls = 0

    async def request(self, *_: Any, **__: Any) -> httpx.Response:
        response = self._responses[self.calls]
        self.calls += 1
        return response


def _response(status: int, *, json_body: Any = None, headers: dict[str, str] | None = None) -> httpx.Response:
    return httpx.Response(
        status,
        json=json_body if json_body is not None else {},
        headers=headers or {},
        request=httpx.Request("GET", "https://api.enablebanking.com/x"),
    )


@pytest.mark.asyncio
async def test_retry_then_success(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _bare_client()
    fake = _FakeAsyncClient([
        _response(503, headers={"Retry-After": "0"}),
        _response(200, json_body={"ok": True}),
    ])
    client._client = fake
    monkeypatch.setattr(client, "_headers", lambda: {})

    result = await client._request_with_retry("GET", "/x")
    assert result == {"ok": True}
    assert fake.calls == 2


@pytest.mark.asyncio
async def test_4xx_not_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _bare_client()
    fake = _FakeAsyncClient([_response(404, json_body={"error": "nope"})])
    client._client = fake
    monkeypatch.setattr(client, "_headers", lambda: {})

    with pytest.raises(EnableBankingError) as exc:
        await client._request_with_retry("GET", "/x")
    assert exc.value.status_code == 404
    assert fake.calls == 1  # no retry on a 4xx


def test_redact_error_text_masks_sensitive_values() -> None:
    raw = (
        "contact john.doe@example.com "
        "iban NL91ABNA0417164300 "
        "Authorization: Bearer abc.def.ghi"
    )

    redacted = _redact_error_text(raw)

    assert "john.doe@example.com" not in redacted
    assert "NL91ABNA0417164300" not in redacted
    assert "abc.def.ghi" not in redacted
    assert "[EMAIL_REDACTED]" in redacted
    assert "[IBAN_REDACTED]" in redacted
    assert "Authorization: Bearer [REDACTED]" in redacted


def test_redact_error_text_truncates_long_payload() -> None:
    raw = "x" * 600
    redacted = _redact_error_text(raw)

    assert len(redacted) == 501
    assert redacted.endswith("…")


@pytest.mark.asyncio
async def test_http_error_message_uses_redacted_payload(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _bare_client()
    sensitive_text = (
        "contact john.doe@example.com "
        "iban NL91ABNA0417164300 "
        "Authorization: Bearer abc.def.ghi"
    )
    fake = _FakeAsyncClient([
        httpx.Response(
            400,
            text=sensitive_text,
            request=httpx.Request("GET", "https://api.enablebanking.com/sessions/abc?continuation_key=secret"),
        ),
    ])
    client._client = fake
    monkeypatch.setattr(client, "_headers", lambda: {})

    with pytest.raises(EnableBankingError) as exc:
        await client._request_with_retry("GET", "/sessions/abc")

    message = str(exc.value)
    assert "john.doe@example.com" not in message
    assert "NL91ABNA0417164300" not in message
    assert "abc.def.ghi" not in message
    assert "/sessions/abc" in message
    assert "continuation_key=secret" not in message


@pytest.mark.asyncio
async def test_error_parses_aspsp_error_code(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _bare_client()
    fake = _FakeAsyncClient([
        httpx.Response(
            422,
            json={"code": "WRONG_CONTINUATION_KEY", "message": "stale key"},
            request=httpx.Request(
                "GET", "https://api.enablebanking.com/accounts/uid/transactions"
            ),
        ),
    ])
    client._client = fake
    monkeypatch.setattr(client, "_headers", lambda: {})

    with pytest.raises(EnableBankingError) as exc:
        await client._request_with_retry("GET", "/accounts/uid/transactions")

    assert exc.value.error_code == "WRONG_CONTINUATION_KEY"
    assert exc.value.is_session_interrupted is True


@pytest.mark.asyncio
async def test_error_without_code_has_none_error_code(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _bare_client()
    fake = _FakeAsyncClient([
        httpx.Response(
            400,
            text="plain text failure",
            request=httpx.Request("GET", "https://api.enablebanking.com/x"),
        ),
    ])
    client._client = fake
    monkeypatch.setattr(client, "_headers", lambda: {})

    with pytest.raises(EnableBankingError) as exc:
        await client._request_with_retry("GET", "/x")

    assert exc.value.error_code is None
    assert exc.value.is_session_interrupted is False


@pytest.mark.asyncio
async def test_get_transactions_follows_continuation_key(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _bare_client()
    fake = _FakeAsyncClient([
        _response(200, json_body={"transactions": [{"entry_reference": "a"}], "continuation_key": "k1"}),
        _response(200, json_body={"transactions": [{"entry_reference": "b"}]}),
    ])
    client._client = fake
    monkeypatch.setattr(client, "_headers", lambda: {})

    txns = await client.get_transactions("uid-1", date(2026, 1, 1), date(2026, 2, 1))
    assert [t["entry_reference"] for t in txns] == ["a", "b"]
    assert fake.calls == 2


@pytest.mark.asyncio
async def test_transaction_window_clamped_on_wrong_period(monkeypatch: pytest.MonkeyPatch) -> None:
    """A bank that only allows ~90 days of history (422 WRONG_TRANSACTIONS_PERIOD) must not
    fail the account: the window is clamped to the last 90 days and retried once."""
    captured: list[dict[str, str]] = []

    class _Recorder:
        def __init__(self, responses: list[httpx.Response]) -> None:
            self._responses = responses
            self.calls = 0

        async def request(self, *_: Any, **kw: Any) -> httpx.Response:
            captured.append(dict(kw.get("params") or {}))
            response = self._responses[self.calls]
            self.calls += 1
            return response

    client = _bare_client()
    body = {"code": 422, "message": "Wrong transactions period requested",
            "error": "WRONG_TRANSACTIONS_PERIOD"}
    fake = _Recorder([
        _response(422, json_body=body),                                  # wide window rejected
        _response(200, json_body={"transactions": [{"entry_reference": "t1"}]}),  # clamped retry
    ])
    client._client = fake
    monkeypatch.setattr(client, "_headers", lambda: {})

    date_to = date(2026, 6, 22)
    pages = [p async for p in client.iter_transaction_pages("uid", date(2024, 1, 1), date_to)]

    assert fake.calls == 2
    assert pages == [[{"entry_reference": "t1"}]]
    assert captured[0]["date_from"] == "2024-01-01"  # first tried the full window
    second_from = date.fromisoformat(captured[1]["date_from"])
    assert 0 < (date_to - second_from).days <= 90  # retry clamped into the allowed window


@pytest.mark.asyncio
async def test_iter_pages_signals_truncation_at_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    """When the page cap is reached with a continuation key still pending the
    oldest transactions are dropped; the generator must invoke ``on_truncation``."""
    # 50 pages all returning a continuation key → cap hit while more remain.
    responses = [
        _response(
            200,
            json_body={
                "transactions": [{"entry_reference": f"e{i}"}],
                "continuation_key": f"k{i}",
            },
        )
        for i in range(50)
    ]
    client = _bare_client()
    fake = _FakeAsyncClient(responses)
    client._client = fake
    monkeypatch.setattr(client, "_headers", lambda: {})

    truncated = False

    def _mark(_reason: str, _listed_from: date | None) -> None:
        nonlocal truncated
        truncated = True

    pages = [
        page
        async for page in client.iter_transaction_pages(
            "uid-1", date(2026, 1, 1), date(2026, 2, 1), on_truncation=_mark
        )
    ]

    assert fake.calls == 50
    assert len(pages) == 50
    assert truncated is True


@pytest.mark.asyncio
async def test_iter_pages_no_truncation_when_exhausted(monkeypatch: pytest.MonkeyPatch) -> None:
    """Happy path: when pagination ends naturally ``on_truncation`` is not called."""
    responses = [
        _response(200, json_body={"transactions": [{"entry_reference": "a"}], "continuation_key": "k1"}),
        _response(200, json_body={"transactions": [{"entry_reference": "b"}]}),
    ]
    client = _bare_client()
    fake = _FakeAsyncClient(responses)
    client._client = fake
    monkeypatch.setattr(client, "_headers", lambda: {})

    truncated = False

    def _mark(_reason: str, _listed_from: date | None) -> None:
        nonlocal truncated
        truncated = True

    async for _ in client.iter_transaction_pages(
        "uid-1", date(2026, 1, 1), date(2026, 2, 1), on_truncation=_mark
    ):
        pass

    assert truncated is False
