from __future__ import annotations

from pathlib import Path

import pytest

from app.core.config import Settings


def _make_cert_file(tmp_path: Path, name: str = "balance.pem") -> Path:
    cert = tmp_path / name
    cert.write_text("dummy")
    cert.chmod(0o600)  # validator eist 0600
    return cert


@pytest.mark.parametrize(
    "weak_secret",
    [
        "",  # empty
        "change-this-to-a-secure-random-secret-key",  # the old config default
        "change-this-to-a-secure-random-secret-key-in-production",  # the old .env.example value
        "your-secret-key-please-change-this-now-really",  # placeholder-marker family
        "x" * 40,  # long enough, but no entropy
        "abc123",  # too short
    ],
)
def test_secret_key_rejects_non_random(tmp_path: Path, weak_secret: str) -> None:
    cert = _make_cert_file(tmp_path)
    with pytest.raises(ValueError, match="SECRET_KEY"):
        Settings(
            SECRET_KEY=weak_secret,
            ENABLE_BANKING_APP_ID="app-id",
            ENABLE_BANKING_CERT_PATH=cert,
        )


def test_secret_key_accepts_a_random_value(tmp_path: Path) -> None:
    cert = _make_cert_file(tmp_path)
    # A realistic random hex key (as `openssl rand -hex 32` would produce) is accepted.
    Settings(
        SECRET_KEY="9c1f4a7e2d5b8036f1a4c7e0b3d6598a2f5c8e1b4d7a0396c2e5f8b1d4a7c0e3f",
        ENABLE_BANKING_APP_ID="app-id",
        ENABLE_BANKING_CERT_PATH=cert,
    )


def test_secret_key_error_does_not_leak_the_key_value(tmp_path: Path) -> None:
    """A rejected SECRET_KEY must never be echoed back in the error.

    Pydantic annotates every ValidationError with ``input_value=…``, so a weak key would
    otherwise land in stderr/journald when Settings() fails at startup (config #49 / L5). The
    field name + reason are still reported so the operator knows what to fix.
    """
    cert = _make_cert_file(tmp_path)
    canary = "LEAKCANARY-short-secret-1234"  # 28 chars → rejected for length
    with pytest.raises(ValueError) as excinfo:
        Settings(
            SECRET_KEY=canary,
            ENABLE_BANKING_APP_ID="app-id",
            ENABLE_BANKING_CERT_PATH=cert,
        )
    assert canary not in str(excinfo.value)
    assert "SECRET_KEY" in str(excinfo.value)


@pytest.mark.parametrize("app_id", ["", "   "])
def test_enable_banking_app_id_may_be_empty(tmp_path: Path, app_id: str) -> None:
    # #2251 — no app id is "Enable Banking is not configured", not a start failure.
    cert = _make_cert_file(tmp_path)
    settings = Settings(
        SECRET_KEY="0123456789abcdef" * 3,
        ENABLE_BANKING_APP_ID=app_id,
        ENABLE_BANKING_CERT_PATH=cert,
    )
    assert settings.ENABLE_BANKING_APP_ID == ""


def test_cert_path_missing_is_tolerated(tmp_path: Path) -> None:
    # Item 7.3 — a fresh install may start before POST /system/cert; a cert path that
    # does not exist yet is therefore no longer a validation error.
    missing = tmp_path / "missing.pem"
    settings = Settings(
        SECRET_KEY="0123456789abcdef" * 3,
        ENABLE_BANKING_APP_ID="app-id",
        ENABLE_BANKING_CERT_PATH=missing,
    )
    assert settings.ENABLE_BANKING_CERT_PATH.name == "missing.pem"


def test_cert_path_rejects_insecure_permissions(tmp_path: Path) -> None:
    cert = tmp_path / "loose.pem"
    cert.write_text("dummy")
    cert.chmod(0o644)
    with pytest.raises(ValueError, match="insecure permissions"):
        Settings(
            SECRET_KEY="0123456789abcdef" * 3,
            ENABLE_BANKING_APP_ID="app-id",
            ENABLE_BANKING_CERT_PATH=cert,
        )


def test_production_rejects_localhost_cors_origin(tmp_path: Path) -> None:
    cert = _make_cert_file(tmp_path)
    with pytest.raises(ValueError, match="CORS_ORIGINS"):
        Settings(
            SECRET_KEY="0123456789abcdef" * 3,
            ENABLE_BANKING_APP_ID="app-id",
            ENABLE_BANKING_CERT_PATH=cert,
            ENVIRONMENT="production",
            CORS_ORIGINS=["http://localhost:3000"],
        )


def test_production_accepts_explicit_https_cors_origin(tmp_path: Path) -> None:
    cert = _make_cert_file(tmp_path)
    settings = Settings(
        SECRET_KEY="0123456789abcdef" * 3,
        ENABLE_BANKING_APP_ID="app-id",
        ENABLE_BANKING_CERT_PATH=cert,
        ENVIRONMENT="production",
        CORS_ORIGINS=["https://balance.example.com"],
        API_TOKEN="z" * 40,
    )

    assert settings.ENVIRONMENT == "production"


def test_log_format_must_be_text_or_json(tmp_path: Path) -> None:
    cert = _make_cert_file(tmp_path)
    with pytest.raises(ValueError, match="LOG_FORMAT"):
        Settings(
            SECRET_KEY="0123456789abcdef" * 3,
            ENABLE_BANKING_APP_ID="app-id",
            ENABLE_BANKING_CERT_PATH=cert,
            LOG_FORMAT="xml",
        )


def test_production_requires_api_token(tmp_path: Path) -> None:
    cert = _make_cert_file(tmp_path)
    with pytest.raises(ValueError, match="API_TOKEN"):
        Settings(
            SECRET_KEY="0123456789abcdef" * 3,
            ENABLE_BANKING_APP_ID="app-id",
            ENABLE_BANKING_CERT_PATH=cert,
            ENVIRONMENT="production",
            CORS_ORIGINS=["https://balance.example.com"],
            API_TOKEN="",
        )


def test_cert_file_with_world_readable_perms_rejected(tmp_path: Path) -> None:
    cert = tmp_path / "balance.pem"
    cert.write_text("dummy")
    cert.chmod(0o644)
    with pytest.raises(ValueError, match="insecure permissions"):
        Settings(
            SECRET_KEY="0123456789abcdef" * 3,
            ENABLE_BANKING_APP_ID="app-id",
            ENABLE_BANKING_CERT_PATH=cert,
        )
