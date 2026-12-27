"""The journal carries no amount and no wallet address (#1722).

WHAT THIS PINS. Two ways a figure or an address reached the log past the redaction filter:

  * an amount beside a currency, or after a money word and a space: `residual EUR 1234.56`,
    `(€1234.56)`, `balance 1234.56 EUR`, `amount -45.00`, and the trace's `breakdown=4213.57`.
    The filter knew a money field only as `key=value` or `key: value`, so each of these came
    through as written;
  * the request line httpx writes at INFO for every call, with the whole URL: a crypto sync asks
    blockstream.info and Etherscan with the wallet's full address in it. `crypto_service` shortens
    the address in its own lines only. `httpx` and `httpcore` now log from WARNING up.

The wallet case runs a real crypto sync through the app's own logging setup, the real httpx client
answered by a fake transport; nothing reaches the network.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from decimal import Decimal
from logging.handlers import BufferingHandler

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import configure_logging
from app.core.money import Money
from app.core.redaction import redact_sensitive_text
from app.services import crypto_service
from tests.test_crypto import _seed_rate, _wallet

# name -> (a log line, the digits that must not come back from it)
_FORMS: dict[str, tuple[str, str]] = {
    "code-before": ("reconciliation: 2 orphan(s), residual EUR 1234.56 - review them", "1234"),
    "sign-before": ("Internal transfer linked: t-1 <-> t-2 (€1234.56)", "1234"),
    "code-after": ("balance 1234.56 EUR", "1234"),
    "money-word-and-a-space": ("amount -45.00", "45"),
    "trace-breakdown": ("trace did not reconcile (breakdown=4213.57)", "4213"),
}


# Parametrized by name and looked up inside, so a failure names the form and never prints a figure.
@pytest.mark.parametrize("form", list(_FORMS))
def test_an_amount_beside_a_currency_or_a_money_word_is_redacted(form: str) -> None:
    line, digits = _FORMS[form]
    redacted = redact_sensitive_text(line)

    came_back = digits in redacted
    assert not came_back, "the amount came back"
    assert "[AMOUNT_REDACTED]" in redacted
    assert redact_sensitive_text(redacted) == redacted, "a second pass changes nothing"


def test_a_count_beside_a_word_that_is_no_currency_stays() -> None:
    """Targeted, like the key/value pattern: the counts are the diagnostic signal."""
    line = "retired 12 OSM aliases, loaded 3 accounts over TLS 1.3 in 120 ms, status 404"

    assert redact_sensitive_text(line) == line


@contextmanager
def _logging_restored() -> Iterator[None]:
    """``configure_logging`` rewires the root logger, uvicorn's two and the HTTP client's two."""
    names = ("", "uvicorn", "uvicorn.error", "httpx", "httpcore")
    loggers = [logging.getLogger(name) for name in names]
    saved = [(lg, list(lg.handlers), lg.level, lg.propagate, lg.disabled) for lg in loggers]
    try:
        yield
    finally:
        for lg, handlers, level, propagate, disabled in saved:
            lg.handlers = handlers
            lg.setLevel(level)
            lg.propagate = propagate
            lg.disabled = disabled


def _chain(request: httpx.Request) -> httpx.Response:
    """blockstream.info and Etherscan, each with one coin on the address."""
    if request.url.host == "blockstream.info":
        return httpx.Response(200, json={"chain_stats": {"funded_txo_sum": 100_000_000, "spent_txo_sum": 0}})
    if request.url.host == "api.etherscan.io":
        return httpx.Response(200, json={"status": "1", "message": "OK", "result": str(10**18)})
    return httpx.Response(404)


#: Looked up inside the test, like the forms above: a failure never prints an address.
_ADDRESSES = {
    "BTC": "bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq",
    "ETH": "0xAbCd1234abcd1234abcd1234abcd1234abcd1234",
}


@pytest.mark.asyncio
@pytest.mark.parametrize("blockchain", list(_ADDRESSES))
async def test_a_crypto_sync_logs_no_wallet_address(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    blockchain: str,
) -> None:
    address = _ADDRESSES[blockchain]
    _seed_rate(db_session, "BTC", 60_000.0)
    _seed_rate(db_session, "ETH", 3_000.0)
    wallet = _wallet(blockchain=blockchain, address=address)
    db_session.add(wallet)
    await db_session.flush()
    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        crypto_service.httpx,
        "AsyncClient",
        lambda **kwargs: real_client(transport=httpx.MockTransport(_chain), **kwargs),
    )

    with _logging_restored():
        configure_logging("text", debug=False)
        await crypto_service.sync_wallet(wallet, db_session)
        err = capsys.readouterr().err

    # Flags, not the text: a failure says what happened and never prints the log it read.
    logged_shortened = f"Crypto sync OK — {address[:10]}..." in err
    reached_the_log = address in err
    assert wallet.last_error is None
    assert logged_shortened, "the sync logged, with the address shortened"
    assert not reached_the_log, "the full wallet address reached the log"


# ── the four lines themselves carry no figure ────────────────────────────────────────────────────
# Read off the raw records, before the filter: the redaction is the belt, the line is the rule.
# Each case forces its line with a sum of 1234.56, so the digits 1234 are what must not appear.
_SUM = 1234.56


@contextmanager
def _records_of(name: str) -> Iterator[list[logging.LogRecord]]:
    """One logger's records, at every level, kept out of pytest's report: a failure prints no
    figure."""
    handler = BufferingHandler(capacity=10_000)
    lg = logging.getLogger(name)
    saved = (lg.level, lg.propagate)
    lg.addHandler(handler)
    lg.setLevel(logging.DEBUG)
    lg.propagate = False
    try:
        yield handler.buffer
    finally:
        lg.removeHandler(handler)
        lg.setLevel(saved[0])
        lg.propagate = saved[1]


async def _forced_sum(*_args: object, **_kwargs: object) -> Money:
    """The authoritative total, exact since #1849, forced to a figure no breakdown makes."""
    return Money(Decimal(repr(_SUM)), "EUR")


async def _buffer_line(db: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    """The breakdown of no account against an authoritative total forced apart from it."""
    from app.services import buffer, money_agg

    monkeypatch.setattr(money_agg, "sum_by_currency_in_base", _forced_sum)
    await buffer.compute_buffer_in_base(db, "EUR", {"EUR": Decimal(1)})


async def _cashflow_line(db: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.models.transaction import Transaction
    from app.services import cashflow, money_agg

    monkeypatch.setattr(money_agg, "sum_amount_in_base", _forced_sum)
    await cashflow._traced_total(
        db,
        [Transaction.amount > 0],
        "EUR",
        {},
        None,
        absolute=False,
        figure_id=cashflow.INCOME_FIGURE_ID,
        op_prefix="income",
        noun="income",
    )


async def _orphan_line(db: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    """One internal transfer out with no counterpart, past the grace: an orphan of 1234.56."""
    from app.services import reconciliation
    from tests.test_reconciliation import IBAN_MAIN, IBAN_SAV, OLD, TODAY, _acct, _itxn

    db.add_all([
        _acct("a_main", IBAN_MAIN, "Main Checking"),
        _acct("a_sav", IBAN_SAV, "Savings Buffer"),
        _itxn("d", "a_main", -_SUM, OLD, counterparty_iban=IBAN_SAV),
    ])
    await db.commit()
    await reconciliation.run_orphan_monitor(db, today=TODAY)


async def _pair_line(db: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    """A transfer between two own accounts, both legs listed: the matcher links the pair."""
    from app.services.transfer_matcher import match_internal_transfers
    from tests.test_reconciliation import IBAN_MAIN, IBAN_SAV, OLD, _acct, _itxn

    db.add_all([
        _acct("a_main", IBAN_MAIN, "Main Checking"),
        _acct("a_sav", IBAN_SAV, "Savings Buffer"),
        _itxn("d", "a_main", -_SUM, OLD, counterparty_iban=IBAN_SAV, internal=False),
        _itxn("c", "a_sav", _SUM, OLD, counterparty_iban=IBAN_MAIN, internal=False),
    ])
    await db.commit()
    await match_internal_transfers(db, timeframe_days=2, adjust_manual_balances=False)


_LINES = {
    "buffer-trace": (_buffer_line, "app.services.buffer", "breakdown did not reconcile"),
    "cashflow-trace": (_cashflow_line, "app.services.cashflow", "breakdown did not reconcile"),
    "orphan-monitor": (_orphan_line, "app.services.reconciliation", "internal-transfer orphan(s)"),
    "transfer-pair": (_pair_line, "app.services.transfer_matcher", "Internal transfer linked"),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("line", list(_LINES))
async def test_the_line_carries_no_amount(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, line: str
) -> None:
    trigger, logger_name, words = _LINES[line]

    with _records_of(logger_name) as records:
        await trigger(db_session, monkeypatch)

    written = [record.getMessage() for record in records if words in record.getMessage()]
    carries_a_figure = any("1234" in message for message in written)
    assert written, "the line was written"
    assert not carries_a_figure, "the line carries the amount"
