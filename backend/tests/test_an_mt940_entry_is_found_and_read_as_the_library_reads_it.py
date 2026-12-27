"""An MT940 entry is found and judged as the library finds and reads it (#2947).

The guard that drops an entry with a dot-decimal amount (#100) read a line that starts with `:61:`.
The library finds an entry at `^:\\n?61[A-Z]?:` on the lines it keeps, so a `:61A:` tag and a `:61:`
whose ":" stands alone on the line before passed the guard, and `D10.50` imported as -10. The guard
now finds an entry as the library does, and judges it as the library reads it as well: what stands
where it reads the amount must be that amount, and an entry without the type code behind it, which
the library merges with the next one, is skipped too.

And a file of `:86:` or `:NS:` lines under the row cap kept the library busy for minutes: it copies an
entry's whole details for each one it adds. Its tags are bounded now, before it reads one.
"""
from __future__ import annotations

import time
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.transaction import Transaction
from app.services import statement_formats
from app.services.statement_formats import (
    MT940_TOO_MANY_TAGS,
    drop_dot_decimal_entries,
    parse_mt940,
)
from tests.test_six_statement_shapes_are_read_right import _commit, _one_step, _preflight, _seed

_HEAD = ":20:STARTUMS\n:25:NL91ABNA0417164300\n:28C:00000/001\n:60F:C260101EUR1000,00\n"
_TAIL = ":62F:C260101EUR1000,00\n-"
_GOOD = ":61:2601020102D3,25NTRFNONREF\n:86:/NAME/Good row\n"

#: The entry that must never become money, in every shape the library reads it from, with the line
#: its tag starts on (the head is lines 1-4).
_MISREAD = {
    "a sub-tag": (":61A:2601010101D10.50NTRFNONREF\n:86:/NAME/Bad row\n", 5),
    "the tag over two lines": (":\n61:2601010101D10.50NTRFNONREF\n:86:/NAME/Bad row\n", 5),
    "a sub-tag over two lines": (":\n61A:2601010101D10.50NTRFNONREF\n:86:/NAME/Bad row\n", 5),
    "spaces, empty and dash lines inside the tag": (
        ": \n\n - \n61:2601010101D10.50NTRFNONREF\n:86:/NAME/Bad row\n",
        5,
    ),
    "the tag over two lines, CRLF": (":\r\n61:2601010101D10.50NTRFNONREF\r\n:86:/NAME/Bad row\r\n", 5),
    "the tag over two lines, a line separator": (":\u202861:2601010101D10.50NTRFNONREF\n:86:/NAME/Bad row\n", 5),
    "its details over two lines too": (":61A:2601010101D10.50NTRFNONREF\n:\n86:/NAME/Bad row\n", 5),
    # The library reads 15 characters of an amount, the comma included, and then no type code.
    "sixteen digits and the cents": (":61:2601010101D1234567890123456,50NTRFNONREF\n:86:/NAME/Bad row\n", 5),
    # The amount runs to the end of its line: the library reads 10 and no type code behind it.
    "the cents on the next line": (":61:2601010101D10,\n50NTRFNONREF\n:86:/NAME/Bad row\n", 5),
    # No type code behind the amount: the library would book the next entry's amount in its place.
    "no type code": (":61:2601010101D10,50\n:86:/NAME/Bad row\n", 5),
    "a space before the type code": (":61:2601010101D10,50 NTRFNONREF\n:86:/NAME/Bad row\n", 5),
}


def _statement(*entries: str) -> str:
    return _HEAD + "".join(entries) + _TAIL


@pytest.mark.parametrize("shape", list(_MISREAD))
def test_an_entry_the_library_would_misread_is_skipped_and_reported(shape: str) -> None:
    entry, line = _MISREAD[shape]
    parsed, errors = parse_mt940(_statement(entry, _GOOD))
    # The good entry after it is read as written: not merged into it, not given its details.
    assert [(t.amount, t.description_raw) for t in parsed.transactions] == [(Decimal("-3.25"), "/NAME/Good row")]
    assert [e["row"] for e in errors] == [line]
    assert "10.50" not in str(errors) and "Bad row" not in str(errors), "a skipped row never echoes the line"


@pytest.mark.parametrize("shape", list(_MISREAD))
def test_the_entry_is_skipped_after_a_good_one_too(shape: str) -> None:
    """Dropped with its details, so the entry before it gets neither its amount nor its text."""
    entry, _ = _MISREAD[shape]
    good = _GOOD.replace("Good row", "First row")
    parsed, errors = parse_mt940(_statement(good, entry))
    assert [(t.amount, t.description_raw) for t in parsed.transactions] == [(Decimal("-3.25"), "/NAME/First row")]
    assert [e["row"] for e in errors] == [7]


@pytest.mark.parametrize(
    "entry",
    [
        ":61A:2601010101D10,50NTRFNONREF\n",
        ":\n61:2601010101D10,50NTRFNONREF\n",
        ": \r\n\r\n-\r\n61:2601010101D10,50NTRFNONREF\r\n",
        ":61:2601010101D123456789012,50NTRFNONREF\n",
    ],
    ids=["a sub-tag", "the tag over two lines", "CRLF with empty and dash lines", "15 characters"],
)
def test_a_conformant_entry_in_those_shapes_is_still_read(entry: str) -> None:
    """Refusing a good entry loses a real payment, the other way to be wrong here."""
    parsed, errors = parse_mt940(_statement(entry + ":86:/NAME/Shop\n"))
    assert errors == []
    amount = Decimal("-123456789012.50") if "123456789012" in entry else Decimal("-10.50")
    assert [(t.amount, t.description_raw) for t in parsed.transactions] == [(amount, "/NAME/Shop")]


def test_a_line_the_library_reads_as_text_is_not_an_entry() -> None:
    """" :61:", ":61a:" and ":" before " 61:" are no tag to the library; they stay what they were."""
    for text in (" :61:2601010101D10.50NTRF", ":61a:2601010101D10.50NTRF", ":\n 61:2601010101D10.50NTRF"):
        assert drop_dot_decimal_entries(_HEAD + text + "\n") == (_HEAD + text, [])


@pytest.mark.asyncio
@pytest.mark.parametrize("shape", ["a sub-tag", "the tag over two lines", "no type code"])
async def test_no_route_imports_the_entry(
    client: AsyncClient, db_session: AsyncSession, shape: str
) -> None:
    """The one-step import, and the reviewed import's preview and commit with every row it offers."""
    await _seed(db_session)
    payload = _statement(_MISREAD[shape][0], _GOOD).encode("utf-8")

    review = await _preflight(client, "statement.sta", payload)
    assert review.status_code == 200, review.text
    rows = review.json()["rows"]
    assert [Decimal(str(row["amount"])) for row in rows] == [Decimal("-3.25")]
    done = await _commit(client, "statement.sta", payload, [row["import_token"] for row in rows])
    assert done.status_code == 200, done.text

    one_step = await _one_step(client, "statement.sta", payload)
    assert one_step.status_code == 200, one_step.text
    assert [e["row"] for e in one_step.json()["errors"]] == [5]

    amounts = (await db_session.execute(select(Transaction.amount))).scalars().all()
    assert amounts and all(abs(amount + 3.25) < 0.005 for amount in amounts), amounts


# ---------------------------------------------------------------------------
# The library's work, bounded by its tags
# ---------------------------------------------------------------------------


@pytest.fixture
def small_bounds(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(statement_formats, "_MT940_MOST_TAGS", 12)
    monkeypatch.setattr(statement_formats, "_MT940_MOST_DETAIL_TAGS", 3)


def _entry(n: int, details: int, tag: str = ":86:") -> str:
    return f":61:26010101{n:02d}D{n},00NTRFNONREF\n" + f"{tag}row {n}\n" * details


@pytest.mark.parametrize("tag", [":86:", ":NS:", ":\n86:"], ids=["86", "NS", "86 over two lines"])
def test_an_entry_at_the_detail_bound_is_read_and_one_past_it_refused(small_bounds: None, tag: str) -> None:
    parsed, errors = parse_mt940(_statement(_entry(1, 3, tag)))
    assert (len(parsed.transactions), errors) == (1, [])
    with pytest.raises(ValueError, match="more tags than a bank statement does"):
        parse_mt940(_statement(_entry(1, 4, tag)))


def test_a_file_at_the_tag_bound_is_read_and_one_past_it_refused(small_bounds: None) -> None:
    # The head and tail are five tags; seven entries of one tag each make twelve.
    parsed, _ = parse_mt940(_statement(*(_entry(n, 0) for n in range(1, 8))))
    assert len(parsed.transactions) == 7
    with pytest.raises(ValueError, match="more tags than a bank statement does"):
        parse_mt940(_statement(*(_entry(n, 0) for n in range(1, 9))))


def test_details_count_toward_the_last_entry_whatever_stands_between(small_bounds: None) -> None:
    """The library adds a `:86:` to the last entry it read, after a balance tag too, and after an entry
    the guard dropped: counted on the text the library reads, not the file."""
    with pytest.raises(ValueError, match="more tags than a bank statement does"):
        parse_mt940(_HEAD + _entry(1, 2) + ":62M:C260101EUR1000,00\n" + ":86:more\n" * 2 + _TAIL)
    dropped = ":61:2601010102D9.99NTRFNONREF\n:62M:C260101EUR1000,00\n"
    with pytest.raises(ValueError, match="more tags than a bank statement does"):
        parse_mt940(_HEAD + _entry(1, 2) + dropped + ":86:more\n" * 2 + _TAIL)
    # Details before the first entry belong to none, and the library sets them aside.
    parsed, _ = parse_mt940(_HEAD + ":86:none\n" * 3 + _entry(1, 3) + _TAIL)
    assert len(parsed.transactions) == 1


def test_the_refusal_says_why_and_nothing_of_the_file(small_bounds: None) -> None:
    with pytest.raises(ValueError) as refused:
        parse_mt940(_statement(_entry(1, 4)))
    assert str(refused.value) == MT940_TOO_MANY_TAGS
    assert "row 1" not in str(refused.value)


@pytest.mark.parametrize("tag", [":86:", ":NS:"])
def test_the_issues_flood_is_refused_in_little_time(tag: str) -> None:
    """About 5 MB of one-character details on one entry: 65 s (`:86:`) and 107 s (`:NS:`) before."""
    text = _statement(":61:2601010101D1,00NTRFNONREF\n" + f"{tag}x\n" * 860_000)
    assert len(text.encode("ascii")) <= 5 * 1024 * 1024
    started = time.perf_counter()
    with pytest.raises(ValueError, match="more tags than a bank statement does"):
        parse_mt940(text)
    took = time.perf_counter() - started
    # Measured on the dev box: about 0.4 s. A loose bound, so a slow runner does not cry wolf.
    assert took < 5, took


@pytest.mark.asyncio
@pytest.mark.parametrize("route", ["preflight", "one-step"])
async def test_every_route_answers_the_flood_with_its_reason(
    client: AsyncClient, db_session: AsyncSession, small_bounds: None, route: str
) -> None:
    await _seed(db_session)
    payload = _statement(_entry(1, 4)).encode("utf-8")
    sent = await (_preflight if route == "preflight" else _one_step)(client, "statement.sta", payload)
    assert sent.status_code == 422, sent.text
    assert MT940_TOO_MANY_TAGS in sent.text


def test_an_entry_too_long_to_read_cheaply_is_skipped_unread() -> None:
    """The library's pattern backtracks over a long line it cannot read, about 2 s a megabyte."""
    long = ":61:2601010101D1,00NTRF" + "x" * 2_100 + "\ny\nz\n"
    started = time.perf_counter()
    parsed, errors = parse_mt940(_statement(long, _GOOD))
    assert time.perf_counter() - started < 2
    assert [t.amount for t in parsed.transactions] == [Decimal("-3.25")]
    assert [e["row"] for e in errors] == [5]


def test_an_entry_the_library_cannot_read_refuses_the_file_before_it_reads_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """As the library would refuse it, without its work: each such entry cost it a run of its pattern."""
    import mt940

    read: list[object] = []
    # A flag, not a raise: parse_mt940 turns every exception of the library's into its refusal.
    monkeypatch.setattr(mt940.models.Transactions, "parse", lambda *args, **_kwargs: read.append(args))
    unreadable = ":61:2601010101D1,00NTRF" + "x" * 2_000 + "\ny\nz\n"
    with pytest.raises(ValueError, match="not a valid MT940 statement"):
        parse_mt940(_statement(unreadable * 2_000))
    assert read == [], "the library read a file the guard refuses"


def test_a_line_of_spaces_is_judged_in_linear_time() -> None:
    """The amount pattern's two whitespace runs once took the square of their length: 14 s for 32,000."""
    started = time.perf_counter()
    assert statement_formats.is_nonconformant_entry_amount(":61:260101" + " " * 4_000_000 + "x") is True
    assert time.perf_counter() - started < 2


def test_details_with_long_space_runs_are_read_in_linear_time() -> None:
    """ABN AMRO's label boundary once tried every start and length of a space run: 9,990 entries with
    a 460-space run each, within every bound, took 120 s (about 10 ms an entry)."""
    entries = [f":61:26010101{n % 28 + 1:02d}D{n},00NTRF{n:06d}\n:86:a" + " " * 460 + "b\n" for n in range(1, 2_001)]
    started = time.perf_counter()
    parsed, errors = parse_mt940(_statement(*entries))
    assert time.perf_counter() - started < 5
    assert (len(parsed.transactions), errors) == (2_000, [])
    assert parsed.transactions[0].description_raw == "a" + " " * 460 + "b"
