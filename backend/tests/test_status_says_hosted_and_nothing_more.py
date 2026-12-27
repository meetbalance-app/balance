"""THE STATUS SAYS WHETHER THE INSTALLATION IS HOSTED, AND NOTHING MORE ABOUT IT (#2903).

Before a session the setup screen cannot read the system config, so a hosted installation without a
recovery page showed a refused password's `reset_2fa` hint. `/auth/status` now carries one boolean,
`hosted` (BALANCE_DEPLOYMENT=cloud), for anyone who asks: the screens before a session name no server
steps on it. The status keeps its fields otherwise, so the flag is the only deployment fact it adds.
"""

from __future__ import annotations

import pytest
from httpx import AsyncClient

from app.api.v1.endpoints import auth as auth_endpoints
from app.core.config import get_settings

STATUS = "/api/v1/auth/status"
FIELDS = {
    "setup_complete",
    "authenticated",
    "username",
    "totp_enabled",
    "demo_instance",
    "forgot_password_url",
    "hosted",
    "setup_token_required",
}


async def test_a_self_hosted_installation_says_it_is_not_hosted(client: AsyncClient) -> None:
    body = (await client.get(STATUS)).json()
    assert body["hosted"] is False
    assert set(body) == FIELDS


@pytest.mark.parametrize("url", ["", "https://billing.example.com/recover"])
async def test_a_hosted_installation_says_so_with_or_without_its_recovery_page(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch, url: str
) -> None:
    cloud = get_settings().model_copy(
        update={"FORGOT_PASSWORD_URL": url, "BALANCE_DEPLOYMENT": "cloud"}
    )
    monkeypatch.setattr(auth_endpoints, "get_settings", lambda: cloud)
    body = (await client.get(STATUS)).json()
    assert body["hosted"] is True
    assert body["forgot_password_url"] == (url or None)
    # The flag is the one deployment fact a visitor without a session learns: no field is added.
    assert set(body) == FIELDS
    assert body["authenticated"] is False and body["username"] is None
