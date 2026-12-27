from __future__ import annotations

import json
import logging

from app.core.logging import JsonLogFormatter, configure_logging


def test_json_log_formatter_emits_expected_fields() -> None:
    formatter = JsonLogFormatter()
    record = logging.LogRecord(
        name="tests.logging",
        level=logging.INFO,
        pathname=__file__,
        lineno=12,
        msg="hello %s",
        args=("world",),
        exc_info=None,
    )

    payload = json.loads(formatter.format(record))

    assert payload["level"] == "INFO"
    assert payload["logger"] == "tests.logging"
    assert payload["message"] == "hello world"
    assert "timestamp" in payload


def test_configure_logging_sets_json_formatter() -> None:
    root_logger = logging.getLogger()
    original_handlers = list(root_logger.handlers)
    original_level = root_logger.level

    try:
        configure_logging("json", debug=False)

        assert len(root_logger.handlers) == 1
        assert isinstance(root_logger.handlers[0].formatter, JsonLogFormatter)
        assert root_logger.level == logging.INFO
    finally:
        root_logger.handlers.clear()
        for handler in original_handlers:
            root_logger.addHandler(handler)
        root_logger.setLevel(original_level)
