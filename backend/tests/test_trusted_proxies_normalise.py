"""`normalise_trusted_proxies` — what a save from the screen becomes, and what it refuses.

The rules the maintainer set for the screen (14 September 2026), held server-side: loopback is
not editable, additions only; `/0` refused; any range containing the saver's own address refused.
"""

from __future__ import annotations

import pytest

from app.core.client_ip import LOOPBACK_ENTRIES, TrustedProxiesError, normalise_trusted_proxies

SAVER = "203.0.113.9"


def test_an_empty_value_is_loopback() -> None:
    assert normalise_trusted_proxies("", SAVER) == "127.0.0.1,::1"


def test_loopback_omitted_comes_back() -> None:
    assert normalise_trusted_proxies("198.51.100.7", SAVER) == "127.0.0.1,::1,198.51.100.7"


def test_loopback_cannot_be_moved_or_doubled() -> None:
    assert normalise_trusted_proxies("198.51.100.7, 127.0.0.1, ::1, 127.0.0.1/32", SAVER) == "127.0.0.1,::1,198.51.100.7"


def test_a_range_is_kept_as_a_range_and_an_address_as_an_address() -> None:
    assert normalise_trusted_proxies("198.51.100.0/24, 2001:db8::5", SAVER) == "127.0.0.1,::1,198.51.100.0/24,2001:db8::5"


def test_a_host_bits_range_is_canonicalised() -> None:
    assert normalise_trusted_proxies("198.51.100.77/24", SAVER) == "127.0.0.1,::1,198.51.100.0/24"


def test_duplicates_collapse() -> None:
    assert normalise_trusted_proxies("198.51.100.7,198.51.100.7", SAVER) == "127.0.0.1,::1,198.51.100.7"


@pytest.mark.parametrize("bad", ["0.0.0.0/0", "::/0"])
def test_every_address_is_refused(bad: str) -> None:
    with pytest.raises(TrustedProxiesError, match="every address"):
        normalise_trusted_proxies(bad, SAVER)


def test_a_range_containing_the_saver_is_refused() -> None:
    with pytest.raises(TrustedProxiesError, match="your own address"):
        normalise_trusted_proxies("203.0.113.0/24", SAVER)


def test_the_savers_exact_address_is_refused() -> None:
    with pytest.raises(TrustedProxiesError, match="your own address"):
        normalise_trusted_proxies(SAVER, SAVER)


def test_the_saver_on_loopback_is_not_a_reason_to_refuse_loopback() -> None:
    # The operator at the box itself: their address is 127.0.0.1, which is fixed, not an addition.
    assert normalise_trusted_proxies("127.0.0.1", "127.0.0.1") == "127.0.0.1,::1"


def test_nonsense_is_refused_by_name() -> None:
    with pytest.raises(TrustedProxiesError, match="'not-an-ip' is not"):
        normalise_trusted_proxies("198.51.100.7, not-an-ip", SAVER)


def test_no_requester_means_no_self_check() -> None:
    assert normalise_trusted_proxies("203.0.113.0/24", None) == "127.0.0.1,::1,203.0.113.0/24"


def test_loopback_entries_are_the_two_the_backend_defaults_to() -> None:
    from app.core.config import Settings

    assert ",".join(LOOPBACK_ENTRIES) == Settings.model_fields["TRUSTED_PROXY_IPS"].default
