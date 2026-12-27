"""A TRUSTED_PROXY_IPS range is judged by what it trusts, and read the same in both languages (#2019).

`::ffff:0:0/96` is no `/0`, and all four checks on a range of every address looked only for a
`/0`: the start, a save from the screen, and both readers. But the frontend proxy reads an IPv4
peer and its IPv4-mapped form as one address, so that range trusted every IPv4 visitor there, and
every visitor reaching the backend as `::ffff:a.b.c.d`. A save also tested the saver's own address
only against a range of the same family, so a mapped range around it went through.

The frontend proxy read prefixes the backend refuses (`/8.0`, `/0x8`): JavaScript's `Number()`
is not Python's `ipaddress`. The cases in `fixtures/trusted_proxy_entries.json` are walked here
and by `frontend/lib/trusted-proxy-entries.test.mjs`, so the two readers answer one list.
"""
from __future__ import annotations

import ipaddress
import json
from pathlib import Path

import pytest

from app.core.client_ip import (
    TrustedProxiesError,
    _is_trusted_proxy,
    _parse_trusted_proxies,
    normalise_trusted_proxies,
)
from app.core.config import Settings

CASES = json.loads(
    (Path(__file__).parent / "fixtures" / "trusted_proxy_entries.json").read_text(encoding="utf-8")
)["cases"]
EVERY = [case["entry"] for case in CASES if case.get("every")]
SAVER = "203.0.113.9"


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


def test_the_list_holds_the_ranges_this_issue_is_about() -> None:
    assert {"::ffff:0:0/96", "::/64", "12.0.0.0/8.0", "12.0.0.0/0x8"} <= {c["entry"] for c in CASES}


@pytest.mark.parametrize("case", CASES, ids=[c["entry"] for c in CASES])
def test_the_backend_reader_reads_each_entry_as_the_list_says(case: dict) -> None:
    _parse_trusted_proxies.cache_clear()
    nets = _parse_trusted_proxies(case["entry"])
    if case.get("read") is False:
        assert nets == ()
        return
    assert len(nets) == 1
    for peer in case["in"]:
        assert _is_trusted_proxy(peer, nets), peer
    for peer in case["out"]:
        assert not _is_trusted_proxy(peer, nets), peer


@pytest.mark.parametrize("every", EVERY)
def test_a_range_that_trusts_every_address_refuses_the_start(tmp_path: Path, every: str) -> None:
    with pytest.raises(ValueError, match=r"TRUSTED_PROXY_IPS contains .* a range of every address"):
        _settings(tmp_path, f"127.0.0.1,::1,{every}")


@pytest.mark.parametrize("every", EVERY)
def test_a_range_that_trusts_every_address_is_refused_on_save(every: str) -> None:
    with pytest.raises(TrustedProxiesError, match="every address"):
        normalise_trusted_proxies(every, SAVER)


def test_a_mapped_range_that_is_not_everything_still_starts_and_saves(tmp_path: Path) -> None:
    assert _settings(tmp_path, "127.0.0.1,::1,::ffff:198.51.100.0/120").TRUSTED_PROXY_IPS
    saved = normalise_trusted_proxies("::ffff:198.51.100.0/120", SAVER).split(",")
    assert saved[:2] == ["127.0.0.1", "::1"]
    assert [ipaddress.ip_network(entry) for entry in saved[2:]] == [
        ipaddress.ip_network("::ffff:198.51.100.0/120")
    ]


@pytest.mark.parametrize(
    ("entry", "saver"),
    [("::ffff:203.0.113.0/120", "203.0.113.9"), ("203.0.113.0/24", "::ffff:203.0.113.9")],
)
def test_a_range_around_the_savers_address_in_its_other_form_is_refused(entry: str, saver: str) -> None:
    with pytest.raises(TrustedProxiesError, match="your own address"):
        normalise_trusted_proxies(entry, saver)
