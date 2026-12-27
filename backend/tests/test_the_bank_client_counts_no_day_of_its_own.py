"""The Enable Banking client holds no count of consent days of its own (#1983).

`EnableBankingClient.days_until_expiry` counted on the UTC day and had no caller: every figure the
reader sees comes from `sync_extractors._days_until_expiry`, on the installation's day (item 3.3).
A second rule nobody calls is the one the next caller reaches for, so it is gone.
"""
from __future__ import annotations

from app.services.enable_banking import EnableBankingClient


def test_the_client_has_no_days_until_expiry() -> None:
    assert not hasattr(EnableBankingClient, "days_until_expiry")
