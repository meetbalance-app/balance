"""An MT940 file past the row cap is refused before the library reads it (#2944).

After #2832 a 5 MB MT940 file of tiny entries still took about 9 s and 430 MB before its 413: the
`mt940` library reads the whole file into its own objects, and the cap was checked on the rows it
gave back. Its `:61:` entries are now counted first, as the parse finds them and no further than one
past the cap, on every route that reads one: the reviewed import's preview and commit, the screen
that keys an old import from its file, the one-step import and its preview.
"""
from __future__ import annotations

import importlib
import time
import tracemalloc

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import transactions as txn_endpoints
from app.services import statement_formats
from app.services.bank_statement_import import TooManyStatementRows, build_bank_import_preflight
from app.services.statement_formats import count_mt940_entries, is_mt940, parse_mt940
from tests.test_six_statement_shapes_are_read_right import (
    ACCOUNT,
    _commit,
    _one_step,
    _preflight,
    _seed,
)

_HEAD = ":20:STARTUMS\n:25:NL91ABNA0417164300\n:28C:00000/001\n:60F:C260101EUR1000,00\n"
_TAIL = ":62F:C260101EUR1000,00\n-"


def _entry(n: int) -> str:
    return f":61:2601010101D{n},00NTRFNONREF\n:86:row {n}\n"


def _statement(entries: int) -> str:
    return _HEAD + "".join(_entry(n + 1) for n in range(entries)) + _TAIL


#: The issue's file: about 5 MB of tiny entries, some 145,000 of them.
_ENTRY = ":61:2601010101D1,00NTRFNONREF\n:86:x\n"
_THE_ISSUES_FILE = (_HEAD + _ENTRY * ((5 * 1024 * 1024 - 200) // len(_ENTRY)) + _TAIL).encode("ascii")


def _never(*_args: object, **_kwargs: object) -> None:
    raise AssertionError("the library read a file past the row cap")


@pytest.fixture
def no_parse(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every way in to the library's parse fails the test."""
    monkeypatch.setattr(statement_formats, "parse_mt940", _never)
    monkeypatch.setattr(statement_formats.Mt940Parser, "parse", _never)
    monkeypatch.setattr(txn_endpoints, "_parse_mt940", _never)


@pytest.mark.asyncio
async def test_the_issues_file_is_refused_in_little_time_and_memory(db_session: AsyncSession) -> None:
    """The bound the issue asks for, measured on the reviewed import's own reading of the file."""
    assert len(_THE_ISSUES_FILE) <= 5 * 1024 * 1024
    tracemalloc.start()
    started = time.perf_counter()
    try:
        with pytest.raises(TooManyStatementRows):
            await build_bank_import_preflight(
                db_session, _THE_ISSUES_FILE, ACCOUNT, "text/plain", "statement.sta", max_rows=10_000
            )
        took = time.perf_counter() - started
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    # Measured on the dev box: about 0.02 s and 5 MB, the decoded text included; the parse it
    # replaces took about 9 s and 430 MB. Loose bounds, so a slow runner does not cry wolf.
    assert took < 2, took
    assert peak < 32 * 1024 * 1024, peak


@pytest.mark.asyncio
@pytest.mark.parametrize("route", ["preflight", "commit", "keys", "one-step", "preview"])
async def test_every_route_refuses_the_issues_file_before_the_library_reads_it(
    client: AsyncClient, db_session: AsyncSession, no_parse: None, route: str
) -> None:
    await _seed(db_session)
    sent = await {
        "preflight": lambda: _preflight(client, "statement.sta", _THE_ISSUES_FILE),
        "commit": lambda: _commit(client, "statement.sta", _THE_ISSUES_FILE, []),
        "keys": lambda: client.post(
            "/api/v1/transactions/import/keys/plan",
            files={"file": ("statement.sta", _THE_ISSUES_FILE, "text/plain")},
            data={"account_id": ACCOUNT},
        ),
        "one-step": lambda: _one_step(client, "statement.sta", _THE_ISSUES_FILE),
        "preview": lambda: client.post(
            "/api/v1/transactions/import/preview",
            files={"file": ("statement.sta", _THE_ISSUES_FILE, "text/plain")},
        ),
    }[route]()
    assert sent.status_code == 413, sent.text
    assert "more than 10000 rows" in sent.text


@pytest.mark.asyncio
@pytest.mark.parametrize("route", ["preflight", "one-step", "preview"])
async def test_a_file_at_the_cap_is_read_and_one_past_it_is_refused_unread(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, route: str
) -> None:
    monkeypatch.setattr(txn_endpoints, "_IMPORT_MAX_ROWS", 3)
    await _seed(db_session)

    async def send(text: str):
        payload = text.encode("utf-8")
        if route == "preflight":
            return await _preflight(client, "statement.sta", payload)
        if route == "one-step":
            return await _one_step(client, "statement.sta", payload)
        return await client.post(
            "/api/v1/transactions/import/preview", files={"file": ("statement.sta", payload, "text/plain")}
        )

    sent = await send(_statement(3))
    assert sent.status_code == 200, sent.text

    monkeypatch.setattr(statement_formats, "parse_mt940", _never)
    monkeypatch.setattr(statement_formats.Mt940Parser, "parse", _never)
    monkeypatch.setattr(txn_endpoints, "_parse_mt940", _never)
    sent = await send(_statement(4))
    assert sent.status_code == 413, sent.text


def _samples() -> dict[str, str]:
    """Every MT940 file the other import tests read, by module and name."""
    found: dict[str, str] = {}
    for module in (
        "tests.test_camt053_and_mt940_are_one_parser",
        "tests.test_import_format_contract",
        "tests.test_transactions_import",
        "tests.test_readers_read_amounts_exactly",
    ):
        for name, value in vars(importlib.import_module(module)).items():
            if isinstance(value, bytes):
                value = value.decode("utf-8", errors="replace")
            if isinstance(value, str) and is_mt940(value):
                found[f"{module.rsplit('.', 1)[1]}.{name}"] = value
    return found


_SAMPLES = _samples()

#: Shapes a bank does not write but the parse reads, each counted as the parse reads it.
_ODD = {
    "crlf": _statement(3).replace("\n", "\r\n"),
    "a carriage return alone": _statement(3).replace("\n", "\r"),
    "a line separator": _statement(3).replace("\n", "\u2028"),
    "a vertical tab": _statement(3).replace("\n", "\x0b"),
    "the tag over two lines": _HEAD + _entry(1) + ":\n61:2601010101D2,00NTRFNONREF\n" + _TAIL,
    "blank and dash lines inside the tag": _HEAD + _entry(1) + ": \r\n\n - \n61:2601010101D2,00NTRF\n" + _TAIL,
    "a sub-tag": _HEAD + _entry(1) + ":61A:2601010101D2,00NTRFNONREF\n" + _TAIL,
    "an entry with a dot decimal": _HEAD + _entry(1) + ":61:2601010101D2.00NTRFNONREF\n" + _entry(3) + _TAIL,
    "an entry right after the details": _HEAD + ":61:2601010101D1,00NTRF\n:86:x\n:61:2601010101D2,00NTRF\n" + _TAIL,
}


def test_the_samples_are_found() -> None:
    assert len(_SAMPLES) >= 8, sorted(_SAMPLES)


@pytest.mark.parametrize("name", [*_SAMPLES, *_ODD])
def test_the_count_is_the_rows_the_parse_gives(name: str) -> None:
    """A row of the parse is a transaction or a skipped entry; each is one counted entry."""
    text = _SAMPLES.get(name) or _ODD[name]
    parsed, errors = parse_mt940(text)
    rows = len(parsed.transactions) + len(errors)
    assert count_mt940_entries(text, 10_000) == rows > 0
    if rows > 1:
        assert count_mt940_entries(text, rows - 1) == rows - 1, "the count did not stop"


def test_entries_without_a_type_code_count_one_each_and_are_one_skipped_row_each() -> None:
    """The library merges an entry without the type code SWIFT requires with the next one; such an
    entry is a skipped row since #2947, so the count is the rows here too."""
    text = _HEAD + ":61:2601010101D1,00\n:61:2601010101D2,00\n:61:2601010101D3,00\n" + _TAIL
    parsed, errors = parse_mt940(text)
    assert (len(parsed.transactions), len(errors)) == (0, 3)
    assert count_mt940_entries(text, 10_000) == 3


@pytest.mark.parametrize(
    "text",
    [
        ":" + "\r\n" * 2_000_000 + "x",
        ":\n" + " - \r\n" * 1_000_000 + "x",
        "\r:" * 2_000_000,
        ":" + " " * 4_000_000 + "x",
        _HEAD + _entry(1) + ":" + "\n" * 5_000_000,
    ],
    ids=[
        "blank lines after a colon",
        "dash lines after a colon",
        "colons",
        "spaces after a colon",
        "a statement ending in a colon and line feeds",
    ],
)
def test_a_file_of_near_entries_is_counted_in_linear_time_and_little_memory(text: str) -> None:
    """The pattern has one way to match a text and its repeats keep no backtrack point, so blank and
    dash lines cannot make it backtrack or pile up state: with plain repeats the last file took about
    1.4 GB to count."""
    tracemalloc.start()
    started = time.perf_counter()
    try:
        assert count_mt940_entries(text, 10_001) == (1 if text.startswith(_HEAD) else 0)
        took = time.perf_counter() - started
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert took < 5, took
    assert peak < 16 * 1024 * 1024, peak
