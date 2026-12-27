"""One invalid settings row is skipped on its own; every other stored setting still applies (#2026).

`get_settings` built the whole layer of stored settings in one go and, on any validation error,
fell back to `.env` for all of them: one row out of range — written by an older version, or by
hand — put the sync interval, the salary day and every other preference the reader had saved back
to the file's values without a word on any screen. The store's own docstring promised that an
invalid value is ignored, that value alone. Now the row that fails is named in a log line and left
out, and the rest stay.
"""

from __future__ import annotations

import logging

import pytest

from app.core.config import Settings, apply_db_overrides, get_settings


def _other_than(value: int, *choices: int) -> int:
    return next(choice for choice in choices if choice != value)


def test_the_bad_row_is_skipped_and_the_good_ones_stay(caplog: pytest.LogCaptureFixture) -> None:
    from_env = Settings()
    salary_day = _other_than(from_env.SALARY_DAY, 3, 4)
    window = _other_than(from_env.TRANSFER_MATCH_WINDOW_DAYS, 1, 2)
    with caplog.at_level(logging.WARNING, logger="app.core.config"):
        apply_db_overrides(
            {"SALARY_DAY": str(salary_day), "TRANSFER_MATCH_WINDOW_DAYS": str(window), "SYNC_INTERVAL_HOURS": "0"}
        )
        settings = get_settings()

    assert salary_day == settings.SALARY_DAY
    assert window == settings.TRANSFER_MATCH_WINDOW_DAYS
    assert settings.SYNC_INTERVAL_HOURS == from_env.SYNC_INTERVAL_HOURS, "the bad row's key keeps the file's value"
    named = [record.getMessage() for record in caplog.records if "SYNC_INTERVAL_HOURS" in record.getMessage()]
    assert len(named) == 1, caplog.text
    assert "SALARY_DAY" not in caplog.text


def test_two_bad_rows_are_both_skipped(caplog: pytest.LogCaptureFixture) -> None:
    from_env = Settings()
    auto = not from_env.LOW_BALANCE_AUTO
    with caplog.at_level(logging.WARNING, logger="app.core.config"):
        apply_db_overrides({"SYNC_INTERVAL_HOURS": "0", "SALARY_DAY": "40", "LOW_BALANCE_AUTO": str(auto).lower()})
        settings = get_settings()

    assert settings.LOW_BALANCE_AUTO is auto
    assert settings.SYNC_INTERVAL_HOURS == from_env.SYNC_INTERVAL_HOURS
    assert settings.SALARY_DAY == from_env.SALARY_DAY
    assert "SYNC_INTERVAL_HOURS" in caplog.text and "SALARY_DAY" in caplog.text


def test_the_skipped_value_itself_is_not_written_to_the_log(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING, logger="app.core.config"):
        apply_db_overrides({"SMTP_PORT": "not-a-port-4711"})
        get_settings()

    assert "SMTP_PORT" in caplog.text
    assert "not-a-port-4711" not in caplog.text
