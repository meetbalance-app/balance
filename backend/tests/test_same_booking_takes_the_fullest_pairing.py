"""The same-booking check pairs as many rows as the window allows, the closest days together (#1577).

WHAT THIS PINS. `same_booking.pair_arrivals` gave each arriving row its nearest candidate first,
and that is not always the most pairs: arrivals of 13 and 14 May against rows of 11 and 13 May
paired 13 with 13 and left the 14th over, where 13 with 11 and 14 with 13 both fit. The import
dialog kept a loop of its own, in file order and on the likeliest name: a file of the 19th, 20th
and 21st against synced rows of the 20th and 21st flagged the 19th, a real payment, as a copy, and
offered the 21st as new. Both now read the one fullest pairing, and the dialog reads it per amount.
"""
from __future__ import annotations

from datetime import date

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.same_booking import Booking, pair_arrivals
from tests.test_import_no_duplicates import _csv, _dialog, _eb, _preflight, _rows, _sync

KIOSK_IBAN = "NL55RABO0444444444"


def _row(key: str, day: int, name: str = "Kiosk Centraal") -> Booking:
    return Booking(
        key=key,
        booking_date=date(2026, 5, day),
        amount=-4.20,
        currency="EUR",
        counterparty_name=name,
        counterparty_iban=None,
        description=name,
    )


def _kiosk(day: int) -> tuple[str, str, str, str | None]:
    """One kiosk payment as a file or the bank writes it."""
    return (f"2026-05-{day:02d}", "-4.20", "Kiosk Centraal", KIOSK_IBAN)


def _pairs(arrivals: list[Booking], candidates: list[Booking]) -> dict[str, str]:
    return {key: match.key for key, match in pair_arrivals(arrivals, candidates).items()}


def test_two_arrivals_that_both_fit_are_both_paired() -> None:
    """Nearest-first took 13 with 13 and left the 14th with nothing to stand for."""
    arrivals = [_row("in-13", 13), _row("in-14", 14)]
    candidates = [_row("had-11", 11), _row("had-13", 13)]
    assert _pairs(arrivals, candidates) == {"in-13": "had-11", "in-14": "had-13"}


def test_at_an_equal_count_the_closest_days_win() -> None:
    arrivals = [_row("in-19", 19), _row("in-20", 20), _row("in-21", 21)]
    candidates = [_row("had-20", 20), _row("had-21", 21)]
    assert _pairs(arrivals, candidates) == {"in-20": "had-20", "in-21": "had-21"}


def test_a_likelier_name_breaks_a_tie_of_days() -> None:
    arrivals = [_row("in", 12, "Bakker Jansen")]
    candidates = [_row("near", 12, "Bakker Janssen"), _row("same", 12, "Bakker Jansen")]
    assert _pairs(arrivals, candidates) == {"in": "same"}


def test_a_file_a_day_behind_the_bank_pairs_every_line() -> None:
    """The same payment every day, the file one day behind the bank for a month: nearest-first
    paired the 29 same-day rows and left a line and a booking over, each then a row of its own."""
    arrivals = [_row(f"in-{day}", day) for day in range(1, 31)]
    candidates = [_row(f"had-{day}", day) for day in range(2, 32)]
    paired = pair_arrivals(arrivals, candidates)
    assert len(paired) == 30
    assert len({match.key for match in paired.values()}) == 30, "one to one"
    days = {arrival.key: arrival.booking_date for arrival in arrivals}
    assert all(abs((days[key] - match.booking_date).days) <= 2 for key, match in paired.items())


async def test_the_dialog_flags_the_rows_the_commit_marks_when_the_days_shift(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The dialog's own loop took the 19th for a copy of the 20th, the 20th for the 21st, and
    offered the 21st as new, while the commit marked the 20th and the 21st. One pairing now."""
    uid, iban = "acc-1577-shift", "NL01TEST0015770101"
    await _sync(db_session, uid, iban, [_eb("bank-20", _kiosk(20)), _eb("bank-21", _kiosk(21))])
    statement = _csv([_kiosk(19), _kiosk(20), _kiosk(21)])

    preview = await _preflight(client, uid, "may.csv", statement, "text/csv")
    flags = [
        (row["booking_date"], (row["duplicate_match"] or {}).get("transaction_id"))
        for row in preview["rows"]
    ]
    assert flags == [("2026-05-19", None), ("2026-05-20", "bank-20"), ("2026-05-21", "bank-21")]
    assert [row["potential_duplicate"] for row in preview["rows"]] == [False, True, True]

    body = await _dialog(client, uid, "may.csv", statement, "text/csv")
    assert (body["imported"], body["marked_duplicate"]) == (3, 2)
    hidden = {
        row.booking_date.day: row.duplicate_of_id
        for row in await _rows(db_session, uid)
        if row.duplicate_of_id
    }
    assert hidden == {20: "bank-20", 21: "bank-21"}
