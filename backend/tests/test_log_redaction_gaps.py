"""Sensitive values that escaped the log redaction (#1616).

Each line below is a shape the redactor let through before: an IBAN glued to an underscore, an
Etherscan ``apikey=`` in the URL httpx puts in its error text, a Python-repr dict, SQLAlchemy's
``[parameters: (…)]`` tuple, and money keys with a prefix (``new_balance=``, ``rolled_over=``,
``closing_balance``). The same controlled set goes through both ways out of the process: the log
handler (filter and formatter, a traceback included) and the diagnostics logpack. After them come
the three places a record went around the filter altogether: uvicorn's own handler, the text
formatter's traceback, and the engine's bound values.
"""

from __future__ import annotations

import io
import json
import logging
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from logging.handlers import RotatingFileHandler
from pathlib import Path

import pytest
from httpx import AsyncClient

from app.api.v1.endpoints import system as system_endpoint
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.core.redaction import redact_sensitive_text

_IBAN = "NL91ABNA0417164300"

# name -> (a log line, what must not come back from it)
_LINES: dict[str, tuple[str, tuple[str, ...]]] = {
    "iban-glued-to-an-underscore": (f"wrote export_{_IBAN}.csv", ("NL91ABNA04",)),
    "apikey-in-an-httpx-url": (
        "Failed to fetch ETH balance: Client error '403 Forbidden' for url "
        "'https://api.etherscan.io/api?module=account&action=balance&tag=latest&apikey=PROBEKEY123'",
        ("PROBEKEY123",),
    ),
    "python-repr-dict": (
        "payload {'counterparty_name': 'Jane Doe', 'amount': '-42.50'}",
        ("Jane Doe", "-42.5"),
    ),
    "sql-parameters": (
        "(sqlite3.IntegrityError) NOT NULL constraint failed: transactions.account_id "
        "[SQL: INSERT INTO transactions (account_id, amount, counterparty_name, creditor_name) "
        "VALUES (?, ?, ?, ?)] [parameters: ('acc-1', -42.5, 'Albert Heijn', 'Jane Doe')] "
        "(Background on this error at: https://sqlalche.me/e/20/gkpj)",
        ("-42.5", "Albert Heijn", "Jane Doe"),
    ),
    "prefixed-money-keys": ("pot new_balance=1234.56 rolled_over=99.10", ("1234.56", "99.10")),
    "prefixed-json-keys": (
        '{"closing_balance": 1234.56, "creditor_name": "Albert Heijn"}',
        ("1234.56", "Albert Heijn"),
    ),
}
_RAW = [line for line, _secrets in _LINES.values()]
_SECRETS = sorted({secret for _line, secrets in _LINES.values() for secret in secrets})


@pytest.mark.parametrize(("line", "secrets"), list(_LINES.values()), ids=list(_LINES))
def test_the_redactor_leaves_none_of_it_readable(line: str, secrets: tuple[str, ...]) -> None:
    redacted = redact_sensitive_text(line)

    assert "REDACTED]" in redacted
    for secret in secrets:
        assert secret not in redacted
    # The logpack and the text console run the redactor again over what the filter wrote.
    assert redact_sensitive_text(redacted) == redacted, "a second pass changes nothing"


def test_a_value_across_the_length_cap_is_still_redacted() -> None:
    """An Enable Banking error body is capped at 500 characters. Cut before the patterns ran, an
    IBAN across the cap lost its tail, no longer looked like one, and kept its first ten
    characters."""
    redacted = redact_sensitive_text("x" * 490 + f" iban={_IBAN}", max_length=506)

    assert "NL91ABNA04" not in redacted
    assert redacted.endswith("…")
    assert len(redacted) <= 507


def test_a_quoted_secret_longer_than_the_window_is_still_redacted() -> None:
    """A quoted credential whose closing quote lies past the patterns' window is masked to the end
    of the window, not skipped for no longer looking closed."""
    redacted = redact_sensitive_text('{"access_token": "' + "t" * 600 + '"}', max_length=100)

    assert "t" * 10 not in redacted
    assert "access_token" in redacted and redacted.endswith("…")


def _through_the_log_handler(lines: list[str], log_file: Path) -> str:
    """What the app's own log file holds for these lines — `configure_logging` with a log file, as
    `main.py` calls it — once as a message and once inside an exception, the two ways a value
    reaches a log. The file handler it builds, not a copy of it: a copy with its own filter stayed
    green with the filter taken off the app's file handler (#1745). And that handler on its own:
    through the root, the console's filter rewrites the same record before the file handler sees
    it, so the file would read redacted without a filter of its own."""
    with _logging_restored("tests.redaction.gaps"):
        configure_logging("json", debug=False, log_file=str(log_file))
        (file_handler,) = [
            handler for handler in logging.getLogger().handlers
            if isinstance(handler, RotatingFileHandler)
        ]
        logger = logging.getLogger("tests.redaction.gaps")
        logger.handlers = [file_handler]
        logger.propagate = False
        try:
            for line in lines:
                logger.warning("%s", line)
                try:
                    raise RuntimeError(line)
                except RuntimeError:
                    logger.exception("the call failed")
        finally:
            for handler in logging.getLogger().handlers:
                handler.close()
    return log_file.read_text(encoding="utf-8")


def test_the_log_handler_leaves_none_of_it_readable(tmp_path: Path) -> None:
    written = _through_the_log_handler(_RAW, tmp_path / "balance.jsonl")

    assert len(written.splitlines()) == 2 * len(_RAW), "every record came out"
    for secret in _SECRETS:
        assert secret not in written, f"{secret!r} reached the log"


async def test_the_logpack_reads_the_filtered_file_and_carries_none_of_it(
    client: AsyncClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The backend's lines come from the file the filter wrote, not from journald, an error row with
    its traceback's last line as a journal row has it; the journal's raw lines (the frontend's
    here) come back through the sanitizer just as unreadable."""
    log_file = tmp_path / "balance.jsonl"
    _through_the_log_handler(_RAW, log_file)
    monkeypatch.setattr(system_endpoint, "_LOG_FILE_PATH", log_file)
    service_unit = get_settings().SERVICE_UNIT_NAME

    async def fake_safe_journal(unit: str, *, lines: int) -> list[dict[str, str]]:
        if unit == service_unit:
            return [{"timestamp": "", "level": "INFO", "logger": "", "message": "only in the journal"}]
        return [{"timestamp": "", "level": "ERROR", "logger": "", "message": line} for line in _RAW]

    async def no_status() -> dict[str, object]:
        return {}

    monkeypatch.setattr(system_endpoint, "_safe_journal", fake_safe_journal)
    monkeypatch.setattr(system_endpoint, "_service_status", no_status)

    response = await client.get("/api/v1/system/logpack?lines=50")

    assert response.status_code == 200, response.text
    pack = zipfile.ZipFile(io.BytesIO(response.content))
    assert json.loads(pack.read("manifest.json"))["backend_log_source"] == "file"
    backend = pack.read("logs/backend.jsonl").decode("utf-8")
    assert "export_[IBAN_REDACTED].csv" in backend
    assert "the call failed — RuntimeError: wrote export_[IBAN_REDACTED].csv" in backend
    assert "only in the journal" not in backend
    assert "logs/frontend.jsonl" in pack.namelist()
    carried = "\n".join(
        pack.read(name).decode("utf-8")
        for name in pack.namelist()
        if name.startswith("logs/") or name == "manifest.json"
    )
    for secret in _SECRETS:
        assert secret not in carried, f"{secret!r} is in the logpack"


@contextmanager
def _logging_restored(*others: str) -> Iterator[None]:
    """``configure_logging`` rewires the root logger and uvicorn's two; put all three back, and any
    other logger named here."""
    loggers = [logging.getLogger(name) for name in ("", "uvicorn", "uvicorn.error", *others)]
    saved = [(lg, list(lg.handlers), lg.level, lg.propagate, lg.disabled) for lg in loggers]
    try:
        yield
    finally:
        for lg, handlers, level, propagate, disabled in saved:
            lg.handlers = handlers
            lg.setLevel(level)
            lg.propagate = propagate
            lg.disabled = disabled


def test_uvicorn_tracebacks_reach_the_redacting_handlers(capsys: pytest.CaptureFixture[str]) -> None:
    """What uvicorn's CLI leaves before it imports the app (its ``LOGGING_CONFIG``): "uvicorn"
    with a plain stderr handler of its own and no propagation. "Exception in ASGI application" —
    the traceback Starlette re-raises after the 500 handler — went out through it, unredacted."""
    uvicorn_own = io.StringIO()
    with _logging_restored():
        uvicorn_logger = logging.getLogger("uvicorn")
        uvicorn_logger.handlers = [logging.StreamHandler(uvicorn_own)]
        uvicorn_logger.propagate = False
        uvicorn_logger.disabled = False
        error_logger = logging.getLogger("uvicorn.error")
        error_logger.disabled = False

        configure_logging("text", debug=False)
        try:
            raise ValueError(f"payment to iban={_IBAN} failed")
        except ValueError:
            error_logger.error("Exception in ASGI application", exc_info=True)
        err = capsys.readouterr().err

    assert uvicorn_own.getvalue() == "", "uvicorn's own handler must not see the record"
    assert "Exception in ASGI application" in err
    assert _IBAN not in err
    assert "[IBAN_REDACTED]" in err


def test_the_text_console_redacts_a_traceback(capsys: pytest.CaptureFixture[str]) -> None:
    """The filter rewrites the message only; the stock text formatter then printed the exception
    as it was."""
    with _logging_restored():
        configure_logging("text", debug=False)
        try:
            raise ValueError(f"auth failed for iban={_IBAN}")
        except ValueError:
            logging.getLogger("tests.redaction.text").exception("the call failed")
        err = capsys.readouterr().err

    assert "the call failed" in err and "ValueError" in err
    assert _IBAN not in err
    assert "[IBAN_REDACTED]" in err


def test_the_engine_keeps_bound_values_out_of_its_errors() -> None:
    """With them, a failed INSERT printed the row's amount, shop and counterparty as
    ``[parameters: (…)]`` into the log and the traceback."""
    from app.core.database import engine

    assert engine.sync_engine.hide_parameters is True
