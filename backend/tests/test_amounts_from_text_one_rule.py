"""Amounts from text: the PDF and the pension import read the rule every import shares (#1576).

Since #1348 one rule reads an amount out of text, `bank_importers.parse_statement_amount`. Two
readers kept their own. The ABN AMRO text reader guessed at a zero OCR dropped, so "2.50,0" became
2.500 and "12.34,5" 12.340,50, and a booking line whose amount it could not read took the amount of
a line further down. The pension (UPO) import read `float(x.replace(",", "."))`: it refused
"1.234,56", read "1.234" as one euro twenty-three, and dropped an expected payout it could not read
without a word.

The same rule refuses a figure no float holds, of which both readers made a row of infinity: money
is finite (#1624).
"""
from __future__ import annotations

from decimal import Decimal

import pytest
from httpx import AsyncClient, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.investment import Investment
from app.services.bank_importers import (
    AMBIGUOUS_AMOUNT_MESSAGE,
    AbnAmroTextParser,
    parse_statement_amount,
)

# A statement header with its date, and booking lines as a plain text layer prints them: the
# amount on the line and "AF" behind it. The shops and the amounts are made up.
_HEADER = "Rekeningafschrift\nX ABN-AMRO\nDatum afschrift 31-03-2026\n"
_UPO_HEAD = "datum,opgebouwd_kapitaal,verwachte_uitkering_per_maand\n"


@pytest.mark.parametrize(("printed", "read"), [("2.50,0", 250.0), ("12.34,5", 1234.5)])
def test_the_abn_amro_reader_reads_a_scanned_figure_as_the_shared_rule_does(
    printed: str, read: float
) -> None:
    """It guessed at a dropped zero: 2.500 and 12.340,50. The shared rule reads what is printed."""
    parsed = AbnAmroTextParser().parse(_HEADER + f"15-03 BEA Supermarkt {printed} AF\n")

    assert parse_statement_amount(printed, dutch=True) == pytest.approx(read)
    assert [tx.amount for tx in parsed.transactions] == [pytest.approx(-read)]
    assert parsed.skipped == []


def test_a_booking_line_the_rule_refuses_is_named_and_takes_no_later_amount() -> None:
    """A Dutch statement never writes a decimal point, so "12.50" reads two ways and is refused
    with the rule's sentence. The amount line under it is not taken in its place: that would be
    the row read another way."""
    parsed = AbnAmroTextParser().parse(
        _HEADER + "15-03 BEA Supermarkt 12.50 AF\n45,00\n14-03 BEA Bakkerij 4,95 AF\n"
    )

    assert [tx.amount for tx in parsed.transactions] == [Decimal("-4.95")]
    assert parsed.skipped == [f"line 4: {AMBIGUOUS_AMOUNT_MESSAGE}"]


def test_a_figure_no_float_holds_is_refused_without_repeating_it() -> None:
    """Four hundred nines read as infinity, and the row carried it (#1624). The shared rule refuses
    the figure; the row goes with a sentence that does not repeat it, rather than taking the
    amount under it."""
    huge = "9" * 400 + ",00"
    parsed = AbnAmroTextParser().parse(
        _HEADER + f"15-03 BEA Supermarkt {huge} AF\n45,00\n14-03 BEA Bakkerij 4,95 AF\n"
    )

    assert [tx.amount for tx in parsed.transactions] == [Decimal("-4.95")]
    assert parsed.skipped == ["line 4: the amount could not be read"]


def test_a_refused_row_leaves_the_rows_around_it_as_they_were() -> None:
    """An amount under a booking line that carried one is the next row's. Refusing that booking
    line's amount does not change whose amount it is: the next row keeps it, rather than losing it
    to the refused row and vanishing without a sentence."""
    rows = "15-03 BEA Supermarkt {} AF\n45,00\n14-03 BEA Bakkerij\n"
    read = AbnAmroTextParser().parse(_HEADER + rows.format("12,50"))
    refused = AbnAmroTextParser().parse(_HEADER + rows.format("12.50"))

    assert [tx.amount for tx in read.transactions] == [pytest.approx(-12.5), pytest.approx(-45.0)]
    assert [tx.amount for tx in refused.transactions] == [pytest.approx(-45.0)]
    assert refused.skipped == [f"line 4: {AMBIGUOUS_AMOUNT_MESSAGE}"]


def test_a_statement_whose_one_row_is_refused_names_it_rather_than_finding_no_rows() -> None:
    parsed = AbnAmroTextParser().parse(_HEADER + "15-03 BEA Supermarkt 12.50 AF\n")

    assert parsed.transactions == []
    assert parsed.skipped == [f"line 4: {AMBIGUOUS_AMOUNT_MESSAGE}"]


async def _pension(db: AsyncSession) -> str:
    """A pension whose figure carries no date of its own, so the file's newest row becomes its
    figure and its payout. One created through the API is stated today (#1565), and a statement
    from 2025 would land as history only."""
    db.add(
        Investment(
            id="inv_upo_one_rule",
            name="Pension",
            kind="pension",
            current_value=0.0,
            currency="EUR",
            is_active=True,
        )
    )
    await db.flush()
    return "inv_upo_one_rule"


async def _upo(client: AsyncClient, investment_id: str, rows: str) -> Response:
    return await client.post(
        f"/api/v1/investments/{investment_id}/upo-import",
        files={"file": ("upo.csv", (_UPO_HEAD + rows).encode(), "text/csv")},
    )


async def _holding(client: AsyncClient, investment_id: str) -> dict[str, object]:
    listed = (await client.get("/api/v1/investments")).json()
    return next(row for row in listed if row["id"] == investment_id)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("capital", "payout", "read_capital", "read_payout"),
    [
        ('"45.000,00"', '"1.234,56"', 45000.0, 1234.56),
        ("45000.00", "1234.56", 45000.0, 1234.56),
        ('"45000,50"', '"850,5"', 45000.5, 850.5),
    ],
)
async def test_a_upo_amount_is_read_as_the_shared_rule_reads_it(
    client: AsyncClient,
    db_session: AsyncSession,
    capital: str,
    payout: str,
    read_capital: float,
    read_payout: float,
) -> None:
    """A point and a comma together: the last one is the decimal, where float() refused it."""
    investment_id = await _pension(db_session)
    resp = await _upo(client, investment_id, f"2025-01-01,{capital},{payout}\n")

    assert resp.status_code == 201
    assert resp.json()[0]["value_eur"] == pytest.approx(read_capital)
    holding = await _holding(client, investment_id)
    assert holding["expected_monthly_payout"] == pytest.approx(read_payout)


@pytest.mark.asyncio
@pytest.mark.parametrize("row", ["2025-01-01,1.234,\n", "2025-01-01,45000.00,1.234\n"])
async def test_a_upo_amount_that_reads_two_ways_refuses_the_file_with_the_rules_sentence(
    client: AsyncClient, db_session: AsyncSession, row: str
) -> None:
    """A figure like "1.234" is a thousand or one euro twenty-three, and the format is not known."""
    investment_id = await _pension(db_session)
    resp = await _upo(client, investment_id, row)

    assert resp.status_code == 422
    assert AMBIGUOUS_AMOUNT_MESSAGE in resp.json()["detail"]["message"]
    assert resp.json()["detail"]["code"] == "upo.amount_ambiguous"
    snapshots = (await client.get(f"/api/v1/investments/{investment_id}/snapshots")).json()
    assert snapshots == []


@pytest.mark.asyncio
@pytest.mark.parametrize("figure", ["1e999", "nan"])
async def test_a_upo_figure_that_is_no_finite_amount_refuses_the_file(
    client: AsyncClient, db_session: AsyncSession, figure: str
) -> None:
    """Money is finite (#1624). `float()` read these as infinity and not-a-number and stored them,
    and a stored infinity reads back as no figure at all. The shared rule refuses them."""
    investment_id = await _pension(db_session)
    resp = await _upo(client, investment_id, f"2025-01-01,{figure},\n")

    assert resp.status_code == 422
    snapshots = (await client.get(f"/api/v1/investments/{investment_id}/snapshots")).json()
    assert snapshots == []


@pytest.mark.asyncio
async def test_a_payout_that_cannot_be_read_is_refused_not_dropped(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """`except ValueError: pass` imported the file and dropped the payout without a word."""
    investment_id = await _pension(db_session)
    resp = await _upo(client, investment_id, "2025-01-01,45000.00,twaalf\n")

    assert resp.status_code == 422
    assert "payout" in resp.json()["detail"]["message"]
    assert resp.json()["detail"]["code"] == "upo.payout_invalid"
    holding = await _holding(client, investment_id)
    assert holding["current_value"] == pytest.approx(0.0), "nothing of the file was stored"
