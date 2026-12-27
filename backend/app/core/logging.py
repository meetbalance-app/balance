from __future__ import annotations

import json
import logging
import os
from contextlib import suppress
from datetime import UTC, datetime
from logging import LogRecord
from logging.handlers import RotatingFileHandler
from pathlib import Path

from app.core.redaction import redact_sensitive_text


def _redact_block(text: str) -> str:
    """Redact a multi-line block (traceback/stack) line by line so secrets/PII in an exception
    are masked while the structure stays readable."""
    return "\n".join(redact_sensitive_text(line) for line in text.splitlines())


class JsonLogFormatter(logging.Formatter):
    """Structured JSON formatter for service and sync logs."""

    def format(self, record: LogRecord) -> str:
        payload: dict[str, str] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }

        # Tracebacks/stacks bypass the message-only SensitiveDataFilter, so redact them here —
        # otherwise a secret in an exception leaks into the log file, journald and the logpack.
        if record.exc_info:
            payload["exception"] = _redact_block(self.formatException(record.exc_info))

        if record.stack_info:
            payload["stack"] = _redact_block(self.formatStack(record.stack_info))

        return json.dumps(payload, separators=(",", ":"), ensure_ascii=True)


class RedactingTextFormatter(logging.Formatter):
    """The console's text format, redacted after formatting (#1616).

    `SensitiveDataFilter` rewrites only the message; the stock `Formatter` then appended the
    traceback and stack as they were (or a traceback another formatter had already cached on the
    record), so in text mode a secret in an exception reached journald unredacted. Every line of
    the output goes through the redactor instead, as `JsonLogFormatter` does with its exception."""

    def format(self, record: LogRecord) -> str:
        return _redact_block(super().format(record))


class SensitiveDataFilter(logging.Filter):
    """Redact sensitive values from all log messages before formatting."""

    def filter(self, record: LogRecord) -> bool:
        sanitized = redact_sensitive_text(record.getMessage())
        record.msg = sanitized
        record.args = ()
        return True


def default_log_file() -> Path:
    """`<data dir>/logs/balance.jsonl` — the structured copy of the service log.

    Resolved through `config.data_dir()` (#1155) so a second backend started from the same
    checkout with `BALANCE_DATA_DIR` set writes its own log instead of taking this one over.
    `main.py` hands it to `configure_logging`; the logpack in `system.py` reads the same path.
    """
    from app.core.config import data_dir

    return data_dir() / "logs" / "balance.jsonl"


def configure_logging(log_format: str, debug: bool, *, log_file: str | None = None) -> None:
    """Configure root logger in text or JSON mode.

    When ``log_file`` is given, ALSO write structured JSON to a rotating file (always JSON,
    regardless of the console ``log_format``). This makes the logpack reliable even on hosts
    where the systemd journal does not capture the uvicorn process's stdout: the diagnostics
    bundle can read the file directly instead of depending on ``journalctl``.
    """
    level = logging.DEBUG if debug else logging.INFO

    console = logging.StreamHandler()
    console.addFilter(SensitiveDataFilter())
    if log_format == "json":
        console.setFormatter(JsonLogFormatter())
    else:
        console.setFormatter(
            RedactingTextFormatter(
                fmt="%(asctime)s %(levelname)s %(name)s - %(message)s",
                datefmt="%Y-%m-%dT%H:%M:%S%z",
            )
        )

    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(console)

    if log_file:
        try:
            log_dir = Path(log_file).parent
            log_dir.mkdir(parents=True, exist_ok=True)
            file_handler = RotatingFileHandler(
                log_file, maxBytes=5_000_000, backupCount=3, encoding="utf-8"
            )
            file_handler.addFilter(SensitiveDataFilter())
            file_handler.setFormatter(JsonLogFormatter())  # always JSON on disk, for the logpack
            root.addHandler(file_handler)
            # Logs may contain operational detail — keep them owner-only (not world-readable).
            with suppress(OSError):
                os.chmod(log_dir, 0o700)
                os.chmod(log_file, 0o600)
        except OSError:
            # Never let a logging-destination problem (read-only FS, perms) stop the app;
            # the console handler still works and journald typically captures it.
            root.warning("Could not open log file %s; continuing with console logging only.", log_file)

    # uvicorn's own loggers (#1616). Its CLI configures logging before it imports this app and
    # gives "uvicorn" a plain stderr handler with propagate=False, so "Exception in ASGI
    # application" — the traceback Starlette re-raises after the 500 handler — reached journald
    # past the redaction filter, and never reached the file. Their records go to the root handlers
    # above instead. "uvicorn.access" is left as uvicorn set it: any handler it can reach, root's
    # included, is what switches its access log on, and the unit runs with --no-access-log.
    for name in ("uvicorn", "uvicorn.error"):
        uvicorn_logger = logging.getLogger(name)
        uvicorn_logger.handlers.clear()
        uvicorn_logger.propagate = True

    # The engine's echo, the same way (#1777). With DEBUG on, `core/database.py` builds the engine
    # with echo=True, and SQLAlchemy gives "sqlalchemy.engine.Engine" a plain stdout handler of its
    # own: every statement reached the journal past the redaction filter, then a second time
    # through the root handlers. `main.py` imports the engine before it calls this, so the handler
    # is there to take away; an echo engine built after this call would get one again.
    engine_logger = logging.getLogger("sqlalchemy.engine.Engine")
    engine_logger.handlers.clear()
    engine_logger.propagate = True

    # The HTTP clients' own loggers from WARNING up (#1722). httpx writes every request's full URL
    # at INFO, and a crypto sync's carries the wallet's whole address; at DEBUG urllib3 writes a
    # push endpoint, token and all, apprise a bot token and the message (#2021), and the OAuth
    # libraries apprise brings a token (#2105). The caller logs a failure, the address shortened.
    for name in (
        "httpx", "httpcore", "apprise", "urllib3", "requests", "oauthlib", "requests_oauthlib",
    ):
        logging.getLogger(name).setLevel(logging.WARNING)

    # The database driver's own logger from WARNING up too (#1777). With DEBUG on, aiosqlite writes
    # every call it runs at DEBUG: the statement with its tuple of bound values, a shape with no
    # key the redaction could recognise. The engine's echo still shows the statements, with the
    # values hidden (`hide_parameters` in `core/database.py`).
    logging.getLogger("aiosqlite").setLevel(logging.WARNING)

    root.setLevel(level)
