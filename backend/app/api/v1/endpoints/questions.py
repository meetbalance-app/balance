"""The question screen and the pill in the dashboard's month row (#1310), and the opt-in model behind them."""
from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db
from app.core.config import get_settings
from app.schemas.questions import (
    CloseQuestion,
    ProposalsPreview,
    ProposalsRunStarted,
    QuestionsOverview,
    QuestionsStrip,
)
from app.services import model_answers, model_proposals, questions
from app.services.pseudonymise import install_salt

router = APIRouter()


@router.get(
    "/proposals/preview",
    response_model=ProposalsPreview,
    summary="What the category proposals would send",
    description=(
        "The lines that would leave this machine if the reader switched the category proposals on — "
        "exactly as they would be sent, a person's name already replaced by its code — and how many "
        "counterparties there are to ask about. Sends nothing. While they are on, it also says why "
        "the last run failed, as a reason code."
    ),
)
async def proposals_preview(db: AsyncSession = Depends(get_db)) -> ProposalsPreview:
    groups = await model_proposals.pending_groups(db, install_salt(get_settings().SECRET_KEY), limit=None)
    settings = get_settings()
    key_configured = bool(model_proposals.proposals_key(settings))
    enabled = settings.CATEGORY_PROPOSALS_ENABLED
    return ProposalsPreview(
        counterparties=len(groups),
        examples=[{"counterparty": g["counterparty"], "description": g["description"]} for g in groups[:3]],
        key_configured=key_configured,
        enabled=enabled,
        # Only while it is on with a key: a failure kept from before is not what the switch does now.
        failure=model_answers.load_failure() if enabled and key_configured else None,
    )


@router.post(
    "/proposals/run",
    response_model=ProposalsRunStarted,
    status_code=202,
    summary="Ask about the pending counterparties now",
    description=(
        "Runs the nightly job once, in the background, so switching the proposals on does not mean "
        "waiting a night. Does nothing unless they are switched on and a key is configured."
    ),
)
async def proposals_run(background: BackgroundTasks) -> ProposalsRunStarted:
    settings = get_settings()
    started = bool(settings.CATEGORY_PROPOSALS_ENABLED and model_proposals.proposals_key(settings))
    if started:
        background.add_task(model_proposals.run_if_enabled)
    return ProposalsRunStarted(started=started)


@router.get(
    "",
    response_model=QuestionsOverview,
    summary="The question screen",
    description=(
        "The share of the ledger Balance files now, the running round of twenty questions, and every "
        "open question — one per counterparty, ranked by how many rows one answer covers."
    ),
)
async def read_questions(db: AsyncSession = Depends(get_db)) -> QuestionsOverview:
    return QuestionsOverview.model_validate(await questions.overview(db))


@router.post(
    "/round",
    response_model=QuestionsOverview,
    summary="Start a round",
    description="Snapshots the first twenty questions with impact and the share they promise.",
)
async def start_round(db: AsyncSession = Depends(get_db)) -> QuestionsOverview:
    return QuestionsOverview.model_validate(await questions.start_round(db))


@router.get(
    "/strip",
    response_model=QuestionsStrip,
    summary="The questions pill on the dashboard",
    description="Begin, resume or done — or none: no questions with impact, or a promise under two points.",
)
async def read_strip(db: AsyncSession = Depends(get_db)) -> QuestionsStrip:
    return QuestionsStrip.model_validate(await questions.strip(db))


@router.post(
    "/strip/seen",
    status_code=204,
    summary="A finished round was noticed",
    description="Marks a finished round as seen, so the next read offers the next round when there is one.",
)
async def strip_seen(db: AsyncSession = Depends(get_db)) -> None:
    await questions.strip_seen(db)


@router.post(
    "/{question_id}/close",
    status_code=204,
    summary="Close a question",
    description=(
        "\"I don't know\", \"Not a trip\", labelled as a trip, or \"No\" to a card repayment: the question "
        "does not come back."
    ),
)
async def close_question(question_id: str, body: CloseQuestion, db: AsyncSession = Depends(get_db)) -> None:
    if not await questions.close(db, question_id, body.kind):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No open question has that id.")


@router.delete(
    "/{question_id}/close",
    status_code=204,
    summary="Undo a close",
    description="The five-second undo after \"I don't know\": the question comes back where it was.",
)
async def reopen_question(question_id: str, db: AsyncSession = Depends(get_db)) -> None:
    if not await questions.reopen(db, question_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No closed question has that id.")
