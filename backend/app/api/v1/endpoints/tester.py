"""The tester's label screen (#1563) and the anonymised export beside it (#1562).

Behind the login like every route under /api/v1, and linked from no menu: the screen is at
`/tester`, and a tester is given that address. Its own module rather than a route in
`endpoints/system.py`, a guarded path: nothing here touches a key, a session, a balance or a
backup. The two files are written by the tester's browser; Balance sends nothing anywhere.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db
from app.core.timezone import today_local
from app.schemas.currency import twin_code
from app.schemas.tester import TesterChoice, TesterSample
from app.services import exact_figures, tester_anonymise, tester_labels

router = APIRouter()


def _sample(found: dict[str, Any]) -> TesterSample:
    """The sample with each row's amount read once on its currency's grid (#1850)."""
    rows = [{**row, "amount": exact_figures.read(row["amount"], twin_code(row["currency"]))} for row in found["rows"]]
    return TesterSample.model_validate({**found, "rows": rows})


def _csv_file(content: str, stem: str) -> Response:
    # The byte-order mark is for the spreadsheet: without it Excel reads UTF-8 as a local code page
    # and the range's minus sign and the month's dot arrive as noise.
    return Response(
        content="\ufeff" + content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{stem}-{today_local():%Y%m%d}.csv"'},
    )


@router.get(
    "/sample",
    response_model=TesterSample,
    summary="The tester's fifty transactions",
    description=(
        "Fifty random transactions for a tester to label, without the category Balance chose: no "
        "category, source or confidence is in the answer. The first read sets them aside and the "
        "same fifty come back until a new sample is drawn. A row filed by hand is never sampled."
    ),
)
async def read_sample(db: AsyncSession = Depends(get_db)) -> TesterSample:
    return _sample(await tester_labels.sample(db))


@router.post(
    "/sample",
    response_model=TesterSample,
    summary="Draw a new sample",
    description="Sets fifty new random transactions aside and drops the choices made on the old ones.",
)
async def new_sample(db: AsyncSession = Depends(get_db)) -> TesterSample:
    return _sample(await tester_labels.draw(db))


@router.put(
    "/choices/{transaction_id}",
    response_model=TesterSample,
    summary="Save one choice",
    description=(
        "The tester's category for one sampled transaction, `dont_know`, or null to clear it. Saved "
        "at once; answers with the whole sample."
    ),
    responses={
        404: {"description": "The transaction is not in the sample"},
        422: {"description": "No category has that id"},
    },
)
async def save_choice(
    transaction_id: str, body: TesterChoice, db: AsyncSession = Depends(get_db)
) -> TesterSample:
    try:
        result = await tester_labels.choose(db, transaction_id, body.choice)
    except tester_labels.UnknownCategory:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "No category has that id.")
    if result is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That transaction is not in the sample.")
    return _sample(result)


@router.get(
    "/labels.csv",
    response_class=Response,
    summary="Write out the labels",
    description=(
        "A CSV file with, per sampled row, the tester's choice beside the category Balance chose and "
        "its source when known. Account numbers, names of people, amounts and dates are replaced as "
        "in the anonymised export; the top of the file says how many. Writes nothing."
    ),
)
async def labels_file(db: AsyncSession = Depends(get_db)) -> Response:
    return _csv_file(await tester_labels.labels_csv(db), "balance-tester-labels")


@router.get(
    "/export.csv",
    response_class=Response,
    summary="Anonymised export for a tester",
    description=(
        "Every transaction as a CSV file with account numbers as codes, a person's name as PERSON, "
        "amounts as a signed range and dates as month and weekday; the shop's name, the rest of the "
        "description and the category stay. The top of the file says how many were replaced and asks "
        "for it to be read before it is sent. Writes nothing."
    ),
)
async def export_file(db: AsyncSession = Depends(get_db)) -> Response:
    export = await tester_anonymise.build_export(db)
    return _csv_file(tester_anonymise.export_csv(export), "balance-tester-export")
