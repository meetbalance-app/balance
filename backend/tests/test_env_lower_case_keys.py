"""#2226 — a settings save and the frontend's settings file read a name in any case, as the app does.

The app reads `.env` with `case_sensitive=False`: `key=b` is KEY. Of python-dotenv's names, each
lower-cased in turn, the last wins, so with `KEY=a` then `key=b` the app is on b. The settings
route's writer (`system._upsert_env`) and the frontend file's copier (`core/frontend_env`) matched
upper-case names only: a save rewrote `KEY=a` and left the app on b, and a hand-written
`api_token=` never reached the frontend's render routes.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.api.v1.endpoints import system as system_endpoint
from app.core.config import Settings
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
    monkeypatch.delenv("SYNC_INTERVAL_HOURS", raising=False)
    return env


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("SYNC_INTERVAL_HOURS=6\nsync_interval_hours=12\n", "SYNC_INTERVAL_HOURS=3\nSYNC_INTERVAL_HOURS=3\n"),
        # dotenv keeps a name where its spelling first came: the app reads 12 here, not 24.
        (
            "SYNC_INTERVAL_HOURS=6\nsync_interval_hours=12\nSYNC_INTERVAL_HOURS=24\n",
            "SYNC_INTERVAL_HOURS=3\nSYNC_INTERVAL_HOURS=3\nSYNC_INTERVAL_HOURS=3\n",
        ),
        ("# note\nSync_Interval_Hours=12\nA=1\n", "# note\nSYNC_INTERVAL_HOURS=3\nA=1\n"),
        ("export sync_interval_hours = 12\n", "SYNC_INTERVAL_HOURS=3\n"),
    ],
    ids=["lower-after-upper", "lower-between-upper", "mixed-only", "exported-lower"],
)
def test_a_save_lands_on_every_spelling_the_app_reads(env_file: Path, before: str, after: str) -> None:
    env_file.write_text(before, encoding="utf-8")
    assert Settings(_env_file=env_file).SYNC_INTERVAL_HOURS == 12

    system_endpoint._upsert_env({"SYNC_INTERVAL_HOURS": 3})

    assert env_file.read_text(encoding="utf-8") == after
    assert Settings(_env_file=env_file).SYNC_INTERVAL_HOURS == 3


def test_a_lower_case_line_is_the_key_a_save_does_not_append_again(env_file: Path) -> None:
    env_file.write_text("expose_host=0.0.0.0\n", encoding="utf-8")

    system_endpoint._upsert_env({"EXPOSE_HOST": "127.0.0.1", "TRUSTED_PROXY_IPS": "127.0.0.1"})

    assert env_file.read_text(encoding="utf-8") == "EXPOSE_HOST=127.0.0.1\n\nTRUSTED_PROXY_IPS=127.0.0.1\n"


def test_the_frontend_reads_a_lower_case_token_as_its_name() -> None:
    trust = {"TRUSTED_PROXY_IPS": TRUST_DEFAULT}  # always written: the app's default when unset
    assert frontend_env_values("api_token=abc") == {"API_TOKEN": "abc", **trust}
    assert frontend_env_values("export Expose_Host=127.0.0.1\nsecret_key=never\n") == {"EXPOSE_HOST": "127.0.0.1", **trust}


@pytest.mark.parametrize(
    "text",
    [
        "API_TOKEN=a\napi_token=b\n",
        "API_TOKEN=a\napi_token=b\nAPI_TOKEN=c\n",
        "api_token=b\nAPI_TOKEN=c\n",
        "api_token=b\nexport api_token=d\n",
    ],
)
def test_the_frontend_takes_the_token_the_app_takes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, text: str) -> None:
    monkeypatch.delenv("API_TOKEN", raising=False)
    env = tmp_path / ".env"
    env.write_text(text, encoding="utf-8")

    assert frontend_env_values(text)["API_TOKEN"] == Settings(_env_file=env).API_TOKEN


def test_the_frontend_file_spells_a_lower_case_line_as_its_unit_reads_it(tmp_path: Path) -> None:
    """`EnvironmentFile=` names are case-sensitive and the frontend reads `API_TOKEN`."""
    env = tmp_path / ".env"
    env.write_text("secret_key=never-copied\napi_token=tok\ntrusted_proxy_ips=192.0.2.9\n", encoding="utf-8")
    (tmp_path / ".env.frontend").write_text("", encoding="utf-8")

    assert write_frontend_env(env) is True

    body = (tmp_path / ".env.frontend").read_text(encoding="utf-8").split("\n", 3)[-1]
    assert body == "API_TOKEN=tok\nTRUSTED_PROXY_IPS=192.0.2.9\n"
