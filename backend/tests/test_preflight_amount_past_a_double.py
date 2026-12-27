"""An amount past a double's seventeen digits does not 500 the import preview (#1852).

Since #1852 the readers hand the exact `Decimal` the file prints. The preview read it onto its
currency's grid as it was, and a figure with more digits than a JSON number carries exactly made
the response's serializer raise: one such line in a statement took the whole preview down. The
preview reads each amount, and each header total, from its float again, as it did before #1852,
which is also the float the commit stores.
"""

from __future__ import annotations

import json
from decimal import Decimal

import pytest
from httpx import AsyncClient

from app.api.v1.endpoints.transactions import _statement_totals
from app.services.bank_importers import StatementTotals
from tests.test_bank_importers import _ICS_SEPTEMBER_TOTALS, _ics_statement

PREFLIGHT = "/api/v1/transactions/import/bank/preflight"
# Past seventeen significant digits, past 2**53, and an ordinary amount beside them.
AMOUNTS = ["12345678901234567.89", "9007199254740993", "123.45"]


def _camt(amount: str) -> bytes:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Document xmlns="urn:iso:std:iso:20022:tech:xsd:camt.053.001.02"><BkToCstmrStmt><Stmt>'
        "<Acct><Id><IBAN>NL91ABNA0417164300</IBAN></Id><Ccy>EUR</Ccy></Acct>\n"
        f'<Ntry><Amt Ccy="EUR">{amount}</Amt><CdtDbtInd>CRDT</CdtDbtInd>'
        "<BookgDt><Dt>2026-05-01</Dt></BookgDt><NtryDtls><TxDtls><RltdPties><Dbtr><Nm>X</Nm></Dbtr>"
        "</RltdPties><RmtInf><Ustrd>t</Ustrd></RmtInf></TxDtls></NtryDtls></Ntry>\n"
        "</Stmt></BkToCstmrStmt></Document>\n"
    ).encode()


def _upload(kind: str, amount: str) -> dict:
    if kind == "csv":
        body = f"date,amount,description\n2026-05-01,{amount},Coffee\n".encode()
        return {"file": ("bank.csv", body, "text/csv")}
    return {"file": ("statement.xml", _camt(amount), "application/xml")}


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["csv", "camt"])
@pytest.mark.parametrize("amount", AMOUNTS)
async def test_the_preview_reads_an_amount_past_a_double(client: AsyncClient, kind: str, amount: str) -> None:
    response = await client.post(PREFLIGHT, files=_upload(kind, amount))

    assert response.status_code == 200, response.text
    (row,) = response.json()["rows"]
    assert abs(row["amount"]) == float(amount)


@pytest.mark.parametrize("figure", ["12345678901234567.89", "9007199254740993"])
def test_header_totals_past_a_double_reach_the_wire(figure: str) -> None:
    exact = Decimal(figure)
    totals = StatementTotals(
        stated_out=Decimal(0), stated_in=exact, read_out=Decimal(0), read_in=exact,
        opening=Decimal(0), closing=exact,
    )

    shown = _statement_totals(totals, "EUR")

    assert shown is not None
    wire = json.loads(shown.model_dump_json())
    assert wire["stated_in"] == wire["closing"] == float(figure)


# Two rows each a double holds, whose sum it does not: 1e308 + 1e308 is past 2**1024.
_NEAR_MAX = "1" + "0" * 308 + ",00"
_TWO_NEAR_MAX_ROWS = "".join(
    f"          {day} aug.        {day} aug.    TERUGBETALING {day}                                    {_NEAR_MAX}     Bij\n"
    for day in (21, 22)
)


@pytest.mark.asyncio
async def test_header_totals_whose_sum_is_past_a_double_leave_the_preview_without_totals(
    client: AsyncClient,
) -> None:
    """The rows' own sum past a double is no figure: the preview leaves the totals out and still
    answers, as it did before #1852, instead of a 500 over the whole statement."""
    text = _ics_statement("3 september 2026", _ICS_SEPTEMBER_TOTALS, _TWO_NEAR_MAX_ROWS)
    response = await client.post(PREFLIGHT, files={"file": ("statement.txt", text.encode(), "text/plain")})

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["bank_key"] == "ics_card_text"
    assert len(body["rows"]) == 2
    assert body["totals"] is None


@pytest.mark.parametrize("figure", ["read_in", "closing"])
def test_a_header_total_past_a_double_is_no_figure(figure: str) -> None:
    fields = dict.fromkeys(("stated_out", "stated_in", "read_out", "read_in", "opening", "closing"), Decimal(0))
    fields[figure] = Decimal("2e308")

    shown = _statement_totals(StatementTotals(**fields), "EUR")

    if figure == "read_in":
        assert shown is None
    else:
        assert shown is not None
        assert shown.closing is None
