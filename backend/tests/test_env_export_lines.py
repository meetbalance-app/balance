"""#2170 item 9 — a settings save and the frontend's settings file read an `export KEY=` line as the app does.

The app reads `.env` through python-dotenv, which takes `export KEY=value` as KEY, the last line of
a key winning. The settings route's writer and the frontend file's copier matched lines with
`^KEY=` only: in a `.env` with `KEY=a` and later `export KEY=b`, a save rewrote the first line and
the app stayed on b, and `.env.frontend` never carried an exported key (the dashboard's token, its
address, the proxies it believes).
"""

from __future__ import annotations

from pathlib import Path

import pytest
from dotenv import dotenv_values

from app.api.v1.endpoints import system as system_endpoint
from app.core.frontend_env import frontend_env_values, write_frontend_env
from app.core.frontend_env_copy import TRUST_DEFAULT


@pytest.fixture(autouse=True)
def _no_frontend_key_in_the_process_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """The backend unit sets none of these; the conftest sets two, and the copy reads them first."""
    for key in (
        "API_TOKEN",
        "DEMO_INSTANCE",
        "EXPOSE_HOST",
        "TRUSTED_PROXY_IPS",
        "TLS_CERT_FILE",
        "TLS_KEY_FILE",
        "TLS_CA_FILE",
    ):
        monkeypatch.delenv(key, raising=False)


@pytest.fixture
def env_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    env = tmp_path / ".env"
    monkeypatch.setattr(system_endpoint, "ENV_FILE", env)
    monkeypatch.setattr(system_endpoint, "ENV_BACKUP_DIR", tmp_path / "env-backups")
    return env


def test_a_save_lands_on_an_exported_line_the_app_would_read(env_file: Path) -> None:
    env_file.write_text("SECRET_KEY=keep-me\nENABLE_BANKING_APP_ID=a\nexport ENABLE_BANKING_APP_ID=b\n", encoding="utf-8")

    system_endpoint._upsert_env({"ENABLE_BANKING_APP_ID": "c"})

    assert dotenv_values(env_file)["ENABLE_BANKING_APP_ID"] == "c"
    assert env_file.read_text(encoding="utf-8") == "SECRET_KEY=keep-me\nENABLE_BANKING_APP_ID=c\nENABLE_BANKING_APP_ID=c\n"


def test_an_exported_line_with_spaces_after_export_is_found_too(env_file: Path) -> None:
    env_file.write_text("export\tEXPOSE_HOST=0.0.0.0\n", encoding="utf-8")

    system_endpoint._upsert_env({"EXPOSE_HOST": "127.0.0.1"})

    assert env_file.read_text(encoding="utf-8") == "EXPOSE_HOST=127.0.0.1\n"


def test_the_frontend_file_carries_an_exported_key_and_its_last_line(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text(
        "SECRET_KEY=never-copied\nexport API_TOKEN=tok\nTRUSTED_PROXY_IPS=192.0.2.1\nexport TRUSTED_PROXY_IPS=192.0.2.9\n",
        encoding="utf-8",
    )
    (tmp_path / ".env.frontend").write_text("", encoding="utf-8")

    assert write_frontend_env(env) is True

    copied = (tmp_path / ".env.frontend").read_text(encoding="utf-8")
    assert "API_TOKEN=tok\n" in copied
    assert "TRUSTED_PROXY_IPS=192.0.2.9\n" in copied and "192.0.2.1" not in copied
    assert "export" not in copied.split("\n", 3)[-1], "written as the unit's EnvironmentFile reads it"
    assert "SECRET_KEY" not in copied
    assert dotenv_values(tmp_path / ".env.frontend") == {"API_TOKEN": "tok", "TRUSTED_PROXY_IPS": "192.0.2.9"}


def test_settings_read_an_exported_certificate_path_as_the_frontend_does() -> None:
    assert frontend_env_values("export TLS_CERT_FILE=/etc/balance/tls/cert.pem\n") == {
        "TLS_CERT_FILE": "/etc/balance/tls/cert.pem",
        "TRUSTED_PROXY_IPS": TRUST_DEFAULT,
    }
