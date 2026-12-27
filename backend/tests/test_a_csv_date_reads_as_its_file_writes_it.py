"""#1831 — a CSV's date such as 09/10/2026 is read as the file writes it, not day first always.

WHAT WAS WRONG. The generic CSV reader tried day-month first, so in an American file `09/10/2026`
was 9 October instead of 10 September; only a date whose second number was above 12 fell through
to month-day, row by row.

WHAT HOLDS NOW. The order is decided once per file: by the file itself where one of its dates has
a number above 12 in one place, else by the installation's country, which the preview shows with
the other order to choose; where neither decides (a country that writes the year first) nothing is
chosen and the import waits for the answer. The reader's answer travels with the check and with
the commit, so both read the rows the same way.
Dates with dots, ISO dates and a bare `yyyymmdd` read one way only and are not part of it.
"""
from __future__ import annotations

import asyncio
import json
from collections.abc import Callable, Iterator
from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import apply_db_overrides
from app.core.region import date_order
from app.models.account import Account
from app.models.transaction import Transaction
from app.services import task_queue
from app.services.bank_importers import BankImporterFactory, GenericCsvParser, parse_generic_date

Choose = Callable[[str], None]
_PREFLIGHT = "/api/v1/transactions/import/bank/preflight"
_COMMIT = "/api/v1/transactions/import/bank/commit"
_START = "/api/v1/transactions/import/bank/start"

# An American bank's export: month first, and 09/15 says so.
_AMERICAN = "Date,Amount,Description\n09/10/2026,-12.50,Coffee\n09/15/2026,2000.00,Paycheck\n"
# A file whose dates read both ways: every number is 12 or less.
_TWO_WAY = "Date,Amount,Description\n09/10/2026,-12.50,Coffee\n09/11/2026,-3.00,Bus\n"


@pytest.fixture
def installation_in() -> Iterator[Choose]:
    def choose(code: str) -> None:
        apply_db_overrides({"INSTALLATION_COUNTRY": code})

    yield choose
    apply_db_overrides({})


def _dates(text: str) -> list[date]:
    return [tx.booking_date for tx in GenericCsvParser().parse(text).transactions]


def test_an_american_csv_is_read_month_first_by_its_own_dates(installation_in: Choose) -> None:
    installation_in("NL")  # the file decides, whatever the country
    parsed = GenericCsvParser().parse(_AMERICAN)
    assert [tx.booking_date for tx in parsed.transactions] == [date(2026, 9, 10), date(2026, 9, 15)]
    assert parsed.date_reading is not None
    assert (parsed.date_reading.order, parsed.date_reading.decided_by) == ("mdy", "file")
    assert parsed.skipped == []


def test_a_day_above_12_in_first_place_reads_the_file_day_first(installation_in: Choose) -> None:
    installation_in("US")
    text = "Datum,Bedrag\n09-10-2026,-1.00\n13-10-2026,-2.00\n"
    assert _dates(text) == [date(2026, 10, 9), date(2026, 10, 13)]


def test_a_file_that_reads_both_ways_follows_the_country(installation_in: Choose) -> None:
    installation_in("US")
    parsed = GenericCsvParser().parse(_TWO_WAY)
    assert [tx.booking_date for tx in parsed.transactions] == [date(2026, 9, 10), date(2026, 9, 11)]
    assert parsed.date_reading is not None
    assert (parsed.date_reading.order, parsed.date_reading.decided_by) == ("mdy", "country")
    # The preview's question: the first date that reads both ways, and its two readings.
    assert parsed.date_reading.example == "09/10/2026"
    assert parsed.date_reading.example_day_first == date(2026, 10, 9)
    assert parsed.date_reading.example_month_first == date(2026, 9, 10)

    installation_in("NL")
    assert _dates(_TWO_WAY) == [date(2026, 10, 9), date(2026, 11, 9)]


def test_where_neither_the_file_nor_the_country_decides_the_preview_asks(installation_in: Choose) -> None:
    installation_in("CA")  # Canada writes the year first: 2026-09-10
    parsed = GenericCsvParser().parse(_TWO_WAY)
    assert parsed.date_reading is not None
    assert parsed.date_reading.decided_by == "none"
    assert len(parsed.transactions) == 2, "the rows stand, so the review can show them"


def test_the_readers_answer_decides(installation_in: Choose) -> None:
    installation_in("CA")
    parsed = GenericCsvParser(date_order="mdy").parse(_TWO_WAY)
    assert [tx.booking_date for tx in parsed.transactions] == [date(2026, 9, 10), date(2026, 9, 11)]
    assert parsed.date_reading is not None
    assert (parsed.date_reading.order, parsed.date_reading.decided_by) == ("mdy", "reader")
    # Through the factory, as the preflight builds it.
    factory = BankImporterFactory(date_order="dmy").parse_text(_TWO_WAY)
    assert [tx.booking_date for tx in factory.transactions] == [date(2026, 10, 9), date(2026, 11, 9)]


def test_a_date_that_does_not_fit_the_files_order_is_skipped_not_turned_round(installation_in: Choose) -> None:
    installation_in("NL")
    # Both kinds of evidence: the file does not decide; the country reads it day first, and the one
    # row that cannot be read so is skipped and said, never read the other way in silence.
    text = "Date,Amount\n13/01/2026,-1.00\n01/13/2026,-2.00\n"
    parsed = GenericCsvParser().parse(text)
    assert parsed.date_reading is not None
    assert parsed.date_reading.decided_by == "country"
    assert [tx.booking_date for tx in parsed.transactions] == [date(2026, 1, 13)]
    assert parsed.skipped == ["row 3: the date or the amount could not be read"]


def test_dates_that_read_one_way_ask_nothing(installation_in: Choose) -> None:
    installation_in("US")
    iso = GenericCsvParser().parse("Date,Amount\n2026-09-10,-1.00\n")
    dots = GenericCsvParser().parse("Datum,Bedrag\n09.10.2026,-1.00\n")
    compact = GenericCsvParser().parse("Datum,Bedrag\n20260910,-1.00\n")
    assert [tx.booking_date for tx in iso.transactions] == [date(2026, 9, 10)]
    assert [tx.booking_date for tx in dots.transactions] == [date(2026, 10, 9)], "a dot is day first"
    assert [tx.booking_date for tx in compact.transactions] == [date(2026, 9, 10)]
    assert iso.date_reading is None and dots.date_reading is None and compact.date_reading is None


def test_parse_generic_date_reads_the_order_it_is_given() -> None:
    assert parse_generic_date("09/10/2026") == date(2026, 10, 9)
    assert parse_generic_date("09/10/2026", "mdy") == date(2026, 9, 10)
    assert parse_generic_date("9-1-2026", "mdy") == date(2026, 9, 1)
    with pytest.raises(ValueError):
        parse_generic_date("09/13/2026", "dmy")


def test_the_country_says_which_number_comes_first(installation_in: Choose) -> None:
    assert (date_order("US"), date_order("PH"), date_order("NL"), date_order("GB")) == (
        "mdy", "mdy", "dmy", "dmy"
    )
    assert date_order("CA") is None and date_order("SE") is None and date_order("JP") is None
    installation_in("US")
    assert date_order() == "mdy"


# ── Through the routes the dialog calls ─────────────────────────────────────────────────────────


async def test_the_preview_says_how_it_read_the_dates_and_takes_the_answer(
    client: AsyncClient, installation_in: Choose
) -> None:
    installation_in("CA")
    files = {"file": ("bank.csv", _TWO_WAY.encode(), "text/csv")}
    asked = await client.post(_PREFLIGHT, files=files)
    assert asked.status_code == 200, asked.text
    reading = asked.json()["date_reading"]
    assert reading == {
        "order": "dmy",
        "decided_by": "none",
        "example": "09/10/2026",
        "example_day_first": "2026-10-09",
        "example_month_first": "2026-09-10",
    }

    answered = await client.post(
        _PREFLIGHT, files=files, data={"date_order": "mdy"}
    )
    assert answered.status_code == 200, answered.text
    body = answered.json()
    assert [row["booking_date"] for row in body["rows"]] == ["2026-09-10", "2026-09-11"]
    assert body["date_reading"]["decided_by"] == "reader"

    refused = await client.post(
        _PREFLIGHT, files=files, data={"date_order": "ymd"}
    )
    assert refused.status_code == 422


async def test_a_file_whose_dates_read_one_way_has_no_question(client: AsyncClient) -> None:
    files = {"file": ("bank.csv", b"Date,Amount\n2026-09-10,-1.00\n", "text/csv")}
    response = await client.post(_PREFLIGHT, files=files)
    assert response.status_code == 200, response.text
    assert response.json()["date_reading"] is None


async def _answered(client: AsyncClient, db: AsyncSession) -> list[str]:
    """A checking account, and the tokens of the preview answered month first."""
    db.add(
        Account(
            id="acc_usd",
            iban="US00DOLLAR0000000001",
            name="Checking",
            balance=0.0,
            currency="USD",
            is_active=True,
            is_manual=True,
            manual_account_kind="checking",
        )
    )
    await db.commit()
    preview = await client.post(
        _PREFLIGHT,
        files={"file": ("bank.csv", _TWO_WAY.encode(), "text/csv")},
        data={"target_account_id": "acc_usd", "date_order": "mdy"},
    )
    assert preview.status_code == 200, preview.text
    return [row["import_token"] for row in preview.json()["rows"]]


async def _stored_days(db: AsyncSession) -> list[date]:
    stored = await db.execute(select(Transaction.booking_date).where(Transaction.account_id == "acc_usd"))
    return sorted(stored.scalars().all())


async def test_the_commit_reads_the_rows_as_the_answered_preview_did(
    client: AsyncClient, db_session: AsyncSession, installation_in: Choose
) -> None:
    installation_in("CA")
    tokens = await _answered(client, db_session)
    commit = await client.post(
        _COMMIT,
        files={"file": ("bank.csv", _TWO_WAY.encode(), "text/csv")},
        data={"target_account_id": "acc_usd", "date_order": "mdy", "selected_tokens_json": json.dumps(tokens)},
    )
    assert commit.status_code == 200, commit.text
    assert commit.json()["imported"] == 2, "the tokens of the answered preview are the commit's"
    assert await _stored_days(db_session) == [date(2026, 9, 10), date(2026, 9, 11)]


async def test_the_import_task_carries_the_answer_to_its_commit(
    client: AsyncClient, db_session: AsyncSession, own_session: None, installation_in: Choose
) -> None:
    """The dialog imports through the task (#1541): the answer rides in its plan, per file."""
    installation_in("CA")
    task_queue.reset_for_tests()
    tokens = await _answered(client, db_session)

    def plan(order: str) -> dict[str, object]:
        entry = {"target_account_id": "acc_usd", "selected_tokens": tokens, "date_order": order}
        return {
            "files": [("files", ("bank.csv", _TWO_WAY.encode(), "text/csv"))],
            "data": {"plan_json": json.dumps([entry])},
        }

    refused = await client.post(_START, **plan("ymd"))
    assert refused.status_code == 422

    started = await client.post(_START, **plan("mdy"))
    assert started.status_code == 202, started.text
    for _ in range(500):
        task = task_queue.current("import")
        if task is not None and task.status != "running":
            break
        await asyncio.sleep(0.01)
    assert task is not None and task.status == "done", task and task.error
    assert task.result["imported"] == 2
    assert await _stored_days(db_session) == [date(2026, 9, 10), date(2026, 9, 11)]
    task_queue.reset_for_tests()
