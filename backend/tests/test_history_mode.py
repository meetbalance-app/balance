from datetime import date

from app.services.sync_service import _effective_history_days


def test_history_mode_ytd_counts_from_jan_first():
    days = _effective_history_days(mode="ytd", custom_days=90, date_to=date(2026, 3, 2))
    # 1 Jan up to and including 2 Mar 2026 = 61 days
    assert days == 61


def test_history_mode_fixed_windows():
    assert _effective_history_days(mode="12m", custom_days=90, date_to=date(2026, 6, 2)) == 365
    assert _effective_history_days(mode="24m", custom_days=90, date_to=date(2026, 6, 2)) == 730


def test_history_mode_custom_uses_custom_days():
    assert _effective_history_days(mode="custom", custom_days=45, date_to=date(2026, 6, 2)) == 45


def test_history_mode_auto_requests_max():
    assert _effective_history_days(mode="auto", custom_days=90, date_to=date(2026, 6, 2)) == 3650
