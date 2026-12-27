"""A saved setting is the text that was saved, never a secret the server holds (#1613).

`backend/.env` holds SECRET_KEY and API_TOKEN beside the values `PUT /system/config` writes into
it, and the settings used to read that file through python-dotenv with `${VAR}` expansion on. A
signed-in session could save `http://x${SECRET_KEY}/api/v1/sync/callback` as the bank redirect
address — the address check passes it — and the response, and every GET after it, carried the
key in clear. API_TOKEN went the same way, and so did whatever only the process environment
holds, such as a value systemd hands the unit from a file the service user cannot open. The right
answer is the literal: what was saved comes back, and nothing else.

ONE FILE AT BOTH ENDS, as on an install: the endpoint writes it and `Settings` reads it back. It
carries its own key and token, because python-dotenv resolved a name against the file before the
environment. The conftest's environment keeps its key and its empty API_TOKEN, which win over the
file, so the settings stay valid and the /system gate stays open.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from httpx import AsyncClient

from app.api.v1.endpoints import system as system_endpoint
from app.core.config import Settings, get_settings

# What an install keeps in `.env`, and what only the process environment holds. Distinct from the
# conftest's values, so a failure says which of them a reference reached.
KEY_IN_FILE = "k1613" + "a7c3e9f1b5d8" * 3
TOKEN_IN_FILE = "t1613" + "4f8b2d6a0c9e" * 3
IN_PROCESS_ONLY = "https://hooks.invalid/t1613-process-only"

# Every form python-dotenv expanded: a name the file holds, a second one, a name only the process
# environment holds, and the default form, which answers even for a name that is set nowhere.
REFERENCES = [
    "${SECRET_KEY}",
    "${API_TOKEN}",
    "${PROCESS_ONLY_1613}",
    "${UNSET_1613:-fallback}",
]


@pytest.fixture
def env_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    env = tmp_path / ".env"
    env.write_text(
        f"SECRET_KEY={KEY_IN_FILE}\nAPI_TOKEN={TOKEN_IN_FILE}\nENABLE_BANKING_APP_ID=test-app-id\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(system_endpoint, "ENV_FILE", env)
    monkeypatch.setattr(system_endpoint, "ENV_BACKUP_DIR", tmp_path / ".env-backups")
    monkeypatch.setitem(Settings.model_config, "env_file", env)
    # On an install these come from the file alone. A value in the environment wins over the file,
    # and the test would read the environment back instead of what was saved.
    for name in (
        "ENABLE_BANKING_APP_ID",
        "ENABLE_BANKING_REDIRECT_URL",
        "SMTP_PASS",
        "ASSISTANT_API_KEY_ANTHROPIC",
        "ASSISTANT_API_KEY_OPENAI",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PROCESS_ONLY_1613", IN_PROCESS_ONLY)
    get_settings.cache_clear()
    yield env
    # Otherwise the next test is handed settings built from this file.
    get_settings.cache_clear()


def test_every_line_of_env_is_read_as_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Below the route, in each quoting form the file can hold: nothing expands."""
    env = tmp_path / ".env"
    env.write_text(
        f"SECRET_KEY={KEY_IN_FILE}\n"
        "ENABLE_BANKING_REDIRECT_URL=http://x${SECRET_KEY}/api/v1/sync/callback\n"
        'SMTP_PASS="${PROCESS_ONLY_1613}"\n'
        "SMTP_USER='${UNSET_1613:-fallback}'\n",
        encoding="utf-8",
    )
    for name in ("ENABLE_BANKING_REDIRECT_URL", "SMTP_PASS", "SMTP_USER"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PROCESS_ONLY_1613", IN_PROCESS_ONLY)

    settings = Settings(_env_file=env)

    assert settings.ENABLE_BANKING_REDIRECT_URL == "http://x${SECRET_KEY}/api/v1/sync/callback"
    assert settings.SMTP_PASS == "${PROCESS_ONLY_1613}"
    assert settings.SMTP_USER == "${UNSET_1613:-fallback}"


@pytest.mark.parametrize("reference", REFERENCES)
async def test_the_redirect_address_comes_back_exactly_as_saved(
    client: AsyncClient, env_file: Path, reference: str
) -> None:
    """The audit's input, on the one `.env` value the settings screen shows in clear."""
    sent = f"http://x{reference}/api/v1/sync/callback"

    saved = await client.put("/api/v1/system/config", json={"enable_banking_redirect_url": sent})
    assert saved.status_code == 200, saved.text
    read = await client.get("/api/v1/system/config")

    held = (KEY_IN_FILE, TOKEN_IN_FILE, IN_PROCESS_ONLY, get_settings().SECRET_KEY)
    for answer in (saved, read):
        assert answer.json()["enable_banking_redirect_url"] == sent
        # Checked with `in` and reported as a bool: the assertion names no value it finds.
        assert not any(value in answer.text for value in held)


@pytest.mark.parametrize(
    ("field", "setting"),
    [
        ("enable_banking_app_id", "ENABLE_BANKING_APP_ID"),
        ("smtp_pass", "SMTP_PASS"),
        ("assistant_api_key_anthropic", "ASSISTANT_API_KEY_ANTHROPIC"),
        ("assistant_api_key_openai", "ASSISTANT_API_KEY_OPENAI"),
    ],
)
async def test_what_the_route_stores_but_does_not_show_is_stored_as_saved(
    client: AsyncClient, env_file: Path, field: str, setting: str
) -> None:
    """The rest of what the route writes into `.env`. The screen masks these or leaves them out,
    but the server uses them: the app id goes out with every bank request and its last four
    characters are on the screen, the SMTP password goes to whichever mail host the settings name
    (a session can name its own), and a provider key goes to the provider."""
    res = await client.put("/api/v1/system/config", json={field: "${SECRET_KEY}"})

    assert res.status_code == 200, res.text
    assert getattr(get_settings(), setting) == "${SECRET_KEY}"
