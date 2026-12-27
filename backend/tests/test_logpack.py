"""The diagnostics logpack bundles the sections needed to triage a problem, and never the
secrets needed to exploit one."""
from __future__ import annotations

import io
import json
import zipfile

import pytest


@pytest.mark.asyncio
async def test_logpack_has_diagnostic_sections_and_no_secrets(client) -> None:
    resp = await client.get("/api/v1/system/logpack")
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "application/zip"

    zf = zipfile.ZipFile(io.BytesIO(resp.content))
    names = set(zf.namelist())
    for expected in (
        "manifest.json", "system/version.json", "system/config.json",
        "system/sync-status.json", "system/services.json", "system/storage.json",
        "system/migrations.json", "logs/backend.jsonl",
    ):
        assert expected in names, f"missing {expected} in {names}"

    config = json.loads(zf.read("system/config.json"))
    # Only booleans/names/paths — the actual keys are represented as presence flags.
    assert isinstance(config["assistant_key_present"], bool)
    assert isinstance(config["enable_banking_configured"], bool)
    assert isinstance(config["api_token_set"], bool)
    # No field should carry a raw key/secret value.
    blob = json.dumps(config).lower()
    assert "secret_key" not in blob and "bearer" not in blob

    manifest = json.loads(zf.read("manifest.json"))
    assert "error_summary" in manifest
    assert manifest["redaction"]["amount_fields"] is True
    assert manifest["backend_log_source"] in ("journald", "file", "none")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("provider", "keys", "present"),
    [
        ("anthropic", {"ASSISTANT_API_KEY_ANTHROPIC": "   "}, False),
        ("anthropic", {"ASSISTANT_API_KEY_OPENAI": "sk-openai"}, False),
        ("", {"ASSISTANT_API_KEY_ANTHROPIC": "sk-ant"}, False),
        ("anthropic", {"ASSISTANT_API_KEY": "  "}, False),
        ("anthropic", {"ASSISTANT_API_KEY_ANTHROPIC": " sk-ant "}, True),
        ("openai", {"ASSISTANT_API_KEY": "sk-legacy"}, True),
    ],
    ids=["spaces", "another provider's", "no provider", "legacy spaces", "its own", "legacy for its own"],
)
async def test_the_key_present_is_the_key_the_copilot_would_send(
    client, monkeypatch: pytest.MonkeyPatch, provider: str, keys: dict[str, str], present: bool
) -> None:
    """#2155, item 2: a key of spaces, or one saved for another provider, read as present here while
    the copilot (`llm_providers.provider_key`) and Settings → System treat it as none."""
    from app.core.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "ASSISTANT_PROVIDER", provider)
    for name in ("ASSISTANT_API_KEY", "ASSISTANT_API_KEY_ANTHROPIC", "ASSISTANT_API_KEY_OPENAI"):
        monkeypatch.setattr(settings, name, keys.get(name, ""))

    resp = await client.get("/api/v1/system/logpack")
    assert resp.status_code == 200
    config = json.loads(zipfile.ZipFile(io.BytesIO(resp.content)).read("system/config.json"))
    assert config["assistant_key_present"] is present
