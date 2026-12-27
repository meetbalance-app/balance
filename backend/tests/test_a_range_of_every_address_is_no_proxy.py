"""A `/0` in TRUSTED_PROXY_IPS written into `.env` by hand refuses the start, and is ignored (#1383).

The screen refuses one on save; the `.env` reader took it unchecked, and a range of every address
let any visitor name their own address and host. Settings refuse it now; the reader still skips one,
for a line edited while the service runs.
"""
from __future__ import annotations

import ipaddress
from pathlib import Path

import pytest

from app.core.client_ip import _parse_trusted_proxies
from app.core.config import Settings


def _settings(tmp_path: Path, proxies: str) -> Settings:
    cert = tmp_path / "balance.pem"
    cert.write_text("dummy")
    cert.chmod(0o600)
    return Settings(
        SECRET_KEY="0123456789abcdef" * 3,
        ENABLE_BANKING_APP_ID="app-id",
        ENABLE_BANKING_CERT_PATH=cert,
        TRUSTED_PROXY_IPS=proxies,
    )


@pytest.mark.parametrize("every", ["0.0.0.0/0", "::/0", "0.0.0.0/0.0.0.0"])
def test_a_range_of_every_address_refuses_the_start(tmp_path: Path, every: str) -> None:
    with pytest.raises(ValueError, match=r"TRUSTED_PROXY_IPS contains .* a range of every address"):
        _settings(tmp_path, f"127.0.0.1,::1,{every}")


def test_a_proxy_range_that_is_not_everything_starts(tmp_path: Path) -> None:
    settings = _settings(tmp_path, "127.0.0.1,::1,198.51.100.0/24,192.0.2.10,not-an-address")
    assert settings.TRUSTED_PROXY_IPS == "127.0.0.1,::1,198.51.100.0/24,192.0.2.10,not-an-address"


def test_a_range_of_every_address_is_ignored() -> None:
    _parse_trusted_proxies.cache_clear()
    nets = _parse_trusted_proxies("127.0.0.1,::1,0.0.0.0/0,::/0,192.0.2.10")
    assert ipaddress.ip_network("0.0.0.0/0") not in nets
    assert ipaddress.ip_network("::/0") not in nets
    assert ipaddress.ip_network("192.0.2.10/32") in nets
    assert len(nets) == 3
