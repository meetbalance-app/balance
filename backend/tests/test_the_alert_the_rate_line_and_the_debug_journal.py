"""The crypto rate line and the journal with DEBUG on (#1777).

WHAT THIS PINS. Places #1722 left:

  * the "Crypto FX-refresh" line wrote the public coin rates beside a euro sign, so the amount
    pattern hid them and the line read as a row of markers. It now names how many rates came in
    and for which coins, and carries no figure at all: the rates are stored and shown by the app,
    and a line with no figure needs no exception in the filter;
  * with ``DEBUG=true`` the database driver's own logger wrote every call at DEBUG, the statement
    with its tuple of bound values, a shape the redaction has no key to recognise. ``aiosqlite``
    now logs from WARNING up; the engine's echo still shows the statements, its values hidden;
  * and that echo went out twice: through the root handlers, and through the stdout handler
    SQLAlchemy gives ``sqlalchemy.engine.Engine`` when an engine is built with ``echo=True``,
    which no filter sat on. ``configure_logging`` hands it to the root handlers, as it does
    uvicorn's (#1616).

Every check reads flags, never the text: a failure names what happened and prints no amount and
no name, red or green, as #1722's file does.
"""

from __future__ import annotations

import importlib.util
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import ModuleType

import pytest
from sqlalchemy import text

from app.core.logging import configure_logging
from tests.schema_template import create_schema

# Chosen so neither can turn up in a timestamp or an id by chance.
_SUM = 4213.57
_DIGITS = "4213.57"
_NAME = "Zonnebloem Vandermolen"

#: Every logger ``configure_logging`` touches, and the two the database writes through.
_LOGGERS = ("", "uvicorn", "uvicorn.error", "httpx", "httpcore", "aiosqlite", "sqlalchemy.engine.Engine")


@contextmanager
def _logging_restored() -> Iterator[None]:
    """``configure_logging`` rewires the root logger and sets levels on named ones; the engine's
    echo gives ``sqlalchemy.engine.Engine`` a stdout handler of its own. Put them all back."""
    loggers = [logging.getLogger(name) for name in _LOGGERS]
    saved = [(lg, list(lg.handlers), lg.level, lg.propagate, lg.disabled) for lg in loggers]
    try:
        yield
    finally:
        for lg, handlers, level, propagate, disabled in saved:
            lg.handlers = handlers
            lg.setLevel(level)
            lg.propagate = propagate
            lg.disabled = disabled


class _Messages(logging.Handler):
    """Each record's message as it was logged, taken before the redaction filter rewrites it."""

    def __init__(self) -> None:
        super().__init__()
        self.lines: list[tuple[str, str]] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append((record.name, record.getMessage()))


# ── 1. the crypto rate line stays readable ───────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_the_crypto_rate_line_reads_without_a_redaction_marker(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from app import main
    from app.services import crypto_service

    async def _rates(_session: object) -> dict[str, float]:
        return {"BTC": 60_000.0, "ETH": 3_000.0}

    monkeypatch.setattr(crypto_service, "refresh_crypto_rates", _rates)

    with _logging_restored():
        configure_logging("text", debug=False)
        await main._scheduled_crypto_fx_refresh()
        err = capsys.readouterr().err

    lines = [line for line in err.splitlines() if "Crypto FX-refresh" in line]
    written_once = len(lines) == 1
    assert written_once, "the rate line was written once"
    line = lines[0]
    carries_a_marker = "_REDACTED]" in line
    names_the_coins = "BTC" in line and "ETH" in line
    assert not carries_a_marker, "the rate line reads as redaction markers"
    assert names_the_coins, "the rate line names the coins it refreshed"


# ── 2. with DEBUG on, the journal carries no bound value ─────────────────────────────────────────


def _database_with_debug_on(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """``core/database.py`` itself, run once more with DEBUG on (the module the app imported stays
    as it is), then the logging by ``configure_logging`` as ``main.py`` calls it: after the engine.
    Call inside ``_logging_restored``. The engine's logger starts without a handler, as in a fresh
    process, so the echo gets the one SQLAlchemy gives it, not one an earlier test left."""
    from app.core import config, database

    with_debug = config.get_settings().model_copy(
        update={"DEBUG": True, "DATABASE_URL": f"sqlite+aiosqlite:///{tmp_path / 'debug.db'}"}
    )
    monkeypatch.setattr(config, "get_settings", lambda: with_debug)
    logging.getLogger("sqlalchemy.engine.Engine").handlers = []
    spec = importlib.util.spec_from_file_location("_database_with_debug_on", database.__file__)
    assert spec is not None and spec.loader is not None
    debug_database = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(debug_database)
    configure_logging("text", debug=True)
    return debug_database


@pytest.mark.asyncio
async def test_a_write_with_debug_on_leaves_no_bound_value_in_the_journal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The write is an account and a transaction with a known sum and a known payee."""
    from tests.test_reconciliation import IBAN_MAIN, OLD, _acct, _itxn

    with _logging_restored():
        debug_database = _database_with_debug_on(tmp_path, monkeypatch)
        messages = _Messages()
        logging.getLogger().handlers.insert(0, messages)

        try:
            async with debug_database.engine.begin() as conn:
                await conn.run_sync(create_schema)
            async with debug_database.AsyncSessionLocal() as session:
                session.add(_acct("a_main", IBAN_MAIN, "Main Checking"))
                session.add(_itxn("t1", "a_main", -_SUM, OLD, counterparty_name=_NAME, internal=False))
                await session.commit()
        finally:
            await debug_database.engine.dispose()
        written = capsys.readouterr()

    journal = written.out + written.err
    from_the_database = [
        message for name, message in messages.lines if name.startswith(("aiosqlite", "sqlalchemy.engine"))
    ]
    # Flags, not the text: a failure says what happened and never prints the log it read.
    echo_was_on = any("INSERT INTO transactions" in message for message in from_the_database)
    record_carries_the_sum = any(_DIGITS in message for message in from_the_database)
    record_carries_the_name = any(_NAME in message for message in from_the_database)
    journal_carries_the_sum = _DIGITS in journal
    journal_carries_the_name = _NAME in journal
    assert echo_was_on, "the engine's echo wrote the statement"
    assert not record_carries_the_sum, "a database log record carries the sum"
    assert not record_carries_the_name, "a database log record carries the payee"
    assert not journal_carries_the_sum, "the journal carries the sum"
    assert not journal_carries_the_name, "the journal carries the payee"


# ── 3. with DEBUG on, the echo goes out once, through the filter ─────────────────────────────────

_IBAN = "NL91ABNA0417164300"


@pytest.mark.asyncio
async def test_the_echo_with_debug_on_is_written_once_and_redacted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A statement whose text holds a value the filter redacts. Before, SQLAlchemy's own stdout
    handler wrote it as it was, and the root handlers wrote it a second time, redacted."""
    with _logging_restored():
        debug_database = _database_with_debug_on(tmp_path, monkeypatch)
        try:
            async with debug_database.engine.connect() as conn:
                await conn.execute(text(f"SELECT '{_IBAN}' AS echo_probe"))
        finally:
            await debug_database.engine.dispose()
        written = capsys.readouterr()

    journal = written.out + written.err
    statement_lines = [line for line in journal.splitlines() if "AS echo_probe" in line]
    # Flags, not the text: a failure says what happened and never prints the log it read.
    written_once = len(statement_lines) == 1
    reached_unredacted = _IBAN in journal
    redacted = any("[IBAN_REDACTED]" in line for line in statement_lines)
    assert not reached_unredacted, "the statement reached the journal unredacted"
    assert written_once, "the statement was written once"
    assert redacted, "the statement went through the filter"
