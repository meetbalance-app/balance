"""The five Enable Banking routes carry a read model (#1030).

They stood on `response_model=None` and answered a bare `JSONResponse`, so the snapshot said `{}`
for each, the API-docs gate could not see a drift, and the frontend typed them by hand. Now each
names its model in the snapshot and its answer is validated on the way out — and the gate refuses
a JSON operation with no schema unless it is a named stream or file.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import sync as sync_endpoints
from app.main import app
from app.models.account import Account
from scripts.check_api_docs import JSON_WITHOUT_MODEL_ALLOWED, check_snapshot

pytestmark = pytest.mark.asyncio

BACKEND_DIR = Path(__file__).resolve().parents[1]
FIVE = {
    ("get", "/api/v1/sync/list-aspsps"): "AspspListRead",
    ("get", "/api/v1/sync/connect"): "ConnectRead",
    ("get", "/api/v1/sync/callback"): "CallbackRead",
    ("get", "/api/v1/sync/list-sessions"): "SessionsListRead",
    ("delete", "/api/v1/sync/disconnect/{session_id}"): "DisconnectRead",
}


def test_the_live_schema_names_a_model_for_each_of_the_five() -> None:
    schema = app.openapi()
    for (method, path), model in FIVE.items():
        ok = schema["paths"][path][method]["responses"]["200"]["content"]["application/json"]["schema"]
        assert ok.get("$ref", "").endswith(f"/{model}"), f"{method.upper()} {path}: {ok}"


def test_the_committed_snapshot_has_no_unnamed_json_operation() -> None:
    errors = [e for e in check_snapshot(BACKEND_DIR / "openapi.snapshot.json") if "answers JSON with no schema" in e]
    assert errors == [], "\n".join(errors)
    snapshot = json.loads((BACKEND_DIR / "openapi.snapshot.json").read_text(encoding="utf-8"))
    for label in JSON_WITHOUT_MODEL_ALLOWED:
        method, path = label.split(" ", 1)
        assert path in snapshot["paths"] and method.lower() in snapshot["paths"][path], f"{label} is not an operation any more — drop it from the allowlist"


async def test_the_gate_refuses_a_json_operation_with_no_schema(tmp_path: Path) -> None:
    snapshot = {
        "paths": {"/x": {"get": {"summary": "s", "description": "d", "responses": {"200": {"content": {"application/json": {"schema": {}}}}}}}},
        "components": {"schemas": {}},
    }
    (tmp_path / "snap.json").write_text(json.dumps(snapshot), encoding="utf-8")
    assert any("answers JSON with no schema" in e for e in check_snapshot(tmp_path / "snap.json"))


async def test_list_sessions_answers_through_the_model(client: AsyncClient, db_session: AsyncSession) -> None:
    """A db-only account rides the same model as a session (#1094): the shape is one shape."""
    db_session.add(Account(id="acc-db-only", iban="NL00TEST0000000001", name="Current", balance=10.0, currency="EUR",
                           is_manual=False, is_active=True, is_own_account=True))
    await db_session.commit()

    body = (await client.get("/api/v1/sync/list-sessions")).json()

    assert body["total"] == 1
    entry = body["sessions"][0]
    assert entry["source"] == "database_only" and entry["session_id"] == "db-only:acc-db-only"
    assert entry["psu_type"] is None and entry["can_disconnect"] is False
    assert entry["accounts"][0]["account_id"] == "acc-db-only"


async def test_connect_and_list_aspsps_answer_through_their_models(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    class _Bank:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return None

        async def _get(self, path: str, **_: object) -> dict:
            return {"aspsps": [{"name": "ING", "maximum_consent_validity": 7776000}]}

        async def consent_days(self, *_: object, **__: object) -> int:
            return 90

        async def start_auth(self, **_: object) -> str:
            return "https://bank.example/auth"

    monkeypatch.setattr(sync_endpoints, "EnableBankingClient", _Bank)

    banks = (await client.get("/api/v1/sync/list-aspsps?country=NL")).json()
    assert banks == {"country": "NL", "aspsps": ["ING"], "consent_days": {"ING": 90}}
    link = (await client.get("/api/v1/sync/connect?aspsp_name=ING&aspsp_country=NL")).json()
    assert link == {"auth_url": "https://bank.example/auth", "message": "Open this URL in your browser."}
