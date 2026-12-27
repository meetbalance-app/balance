"""The review harness re-enrols its operator with the password it saved (#1614).

`provision_review_session.py` walked the setup wizard with a new password on every run, which
worked only because `/auth/setup` set whatever password it was handed while the authenticator was
not confirmed. The wizard now asks for the account's own password, so the script sends the one it
saved the last time, and stops with the way to set one on the host when that is refused. The
review backend here is a mock transport: nothing leaves the process.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import httpx
import pyotp
import pytest

from scripts import provision_review_session

SAVED = "the-password-saved-last-time"


def _review_backend(sent: list[str]) -> httpx.MockTransport:
    """A review backend whose operator exists: setup restarts only for its own password."""

    def handle(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/auth/status"):
            return httpx.Response(200, json={"setup_complete": False})
        if path.endswith("/auth/setup"):
            sent.append(json.loads(request.content)["password"])
            if sent[-1] != SAVED:
                return httpx.Response(401, json={"detail": "Invalid credentials."})
            secret = pyotp.random_base32()
            return httpx.Response(200, json={"secret": secret, "provisioning_uri": "otpauth://totp/x"})
        if path.endswith("/auth/setup/confirm"):
            return httpx.Response(
                200,
                json={"recovery_codes": []},
                headers={"set-cookie": "balance_session=review-token; Path=/"},
            )
        if path.endswith("/auth/me"):
            return httpx.Response(200, json={"username": "operator"})
        return httpx.Response(404)

    return httpx.MockTransport(handle)


@pytest.fixture
def review(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path, list[str]]:
    """The script pointed at the mock review backend, with its two files in a temporary directory."""
    creds, config = tmp_path / "operator.json", tmp_path / "local.config.json"
    config.write_text("{}\n")
    monkeypatch.setattr(provision_review_session, "CREDS", creds)
    monkeypatch.setattr(provision_review_session, "CONFIG", config)
    sent: list[str] = []
    transport = _review_backend(sent)
    real_client = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kwargs: real_client(transport=transport, **kwargs))

    def no_live_backend(*_args: object, **_kwargs: object) -> httpx.Response:
        raise httpx.ConnectError("no live backend in a test")

    monkeypatch.setattr(httpx, "get", no_live_backend)
    monkeypatch.setattr(
        sys,
        "argv",
        ["provision_review_session.py", "--username", "operator", "--base-url", "http://review.test/api/v1"],
    )
    return creds, config, sent


def test_an_operator_provisioned_before_is_re_enrolled_with_its_saved_password(
    review: tuple[Path, Path, list[str]],
) -> None:
    creds, config, sent = review
    creds.write_text(json.dumps({"username": "operator", "password": SAVED, "totp_secret": "x"}))

    assert provision_review_session.main() == 0

    assert sent == [SAVED]
    assert json.loads(config.read_text())["sessionToken"] == "review-token"


def test_a_refused_password_stops_with_the_way_to_set_one(
    review: tuple[Path, Path, list[str]], capsys: pytest.CaptureFixture[str]
) -> None:
    creds, config, sent = review
    creds.write_text(json.dumps({"username": "operator", "password": "not-it-any-more-1"}))

    assert provision_review_session.main() == 2

    assert sent == ["not-it-any-more-1"]
    assert "--new-password" in capsys.readouterr().out
    assert json.loads(config.read_text()) == {}
