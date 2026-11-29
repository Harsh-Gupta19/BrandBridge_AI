"""LangChain chain routes (docs/ai/langchain-chains.md), paths as in the Build Manual §6, all
behind AI_CHAINS_ENABLED (404 when off):

- POST /matches/{campaign_id}/{creator_id}/explain  "Why this match?" from stored evidence (F9);
  the campaign's brand or the matched creator; also needs MATCHING_V2_ENABLED
- POST /matches/{campaign_id}/{creator_id}/brief-summary  B12 "The brief in short": a few
  plain points about the campaign's brief; the same people as explain; also needs
  MATCHING_V2_ENABLED
- POST /ai/proposals/draft    an editable draft for either side of a stored match; not saved or
  sent (F10); also needs MATCHING_V2_ENABLED
- POST /campaigns/{campaign_id}/parse-brief  the brief read into a requirements draft with
  per-field confidence, for D08; never writes requirements (F6); the campaign's brand
- GET  /ai/runs/{run_id}       status, latency, prompt version and fallback of one AI call

Layer rule: route handlers call one service method and map domain errors to HTTP.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.api.deps import CurrentUser, DbSession, require_role
from app.core.config import settings
from app.core.errors import correlation_id_of
from app.models.enums import UserRole
from app.models.user import User
from app.schemas.ai import (
    AIRunOut,
    BriefDraftOut,
    BriefSummaryOut,
    MatchExplanationOut,
    ProposalDraftIn,
    ProposalDraftOut,
)
from app.services.ai_runs import AIRunNotFound, AIRunService
from app.services.brief_parse import BriefParseNotFound, BriefParseRejected, BriefParseService
from app.services.brief_summary import BriefSummaryService
from app.services.discovery import DiscoveryNotFound
from app.services.match_explanation import MatchExplanationService
from app.services.proposal_draft import ProposalDraftService


def ai_chains_enabled() -> None:
    if not settings.ai_chains_enabled:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")


def matching_enabled() -> None:
    if not settings.matching_v2_enabled:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")


router = APIRouter(tags=["ai"], dependencies=[Depends(ai_chains_enabled)])

Brand = Annotated[User, Depends(require_role(UserRole.BRAND))]


def get_explanation_service(db: DbSession) -> MatchExplanationService:
    return MatchExplanationService(db)


def get_brief_summary_service(db: DbSession) -> BriefSummaryService:
    return BriefSummaryService(db)


def get_proposal_service(db: DbSession) -> ProposalDraftService:
    return ProposalDraftService(db)


def get_brief_service(db: DbSession) -> BriefParseService:
    return BriefParseService(db)


def get_run_service(db: DbSession) -> AIRunService:
    return AIRunService(db)


@router.post("/matches/{campaign_id}/{creator_id}/explain", response_model=MatchExplanationOut,
             dependencies=[Depends(matching_enabled)],
             summary="Why this match? Written from the stored match only (F9, E02 / B12)")
def explain_match(
    campaign_id: UUID, creator_id: UUID, user: CurrentUser, request: Request,
    service: Annotated[MatchExplanationService, Depends(get_explanation_service)],
) -> MatchExplanationOut:
    try:
        return service.explain(campaign_id, creator_id, user,
                               correlation_id=correlation_id_of(request))
    except DiscoveryNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc


@router.post("/matches/{campaign_id}/{creator_id}/brief-summary", response_model=BriefSummaryOut,
             dependencies=[Depends(matching_enabled)],
             summary="The brief in short: plain points about the campaign's brief (B12)")
def summarise_brief(
    campaign_id: UUID, creator_id: UUID, user: CurrentUser, request: Request,
    service: Annotated[BriefSummaryService, Depends(get_brief_summary_service)],
) -> BriefSummaryOut:
    try:
        return service.summarise(campaign_id, creator_id, user,
                                 correlation_id=correlation_id_of(request))
    except DiscoveryNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc


@router.post("/ai/proposals/draft", response_model=ProposalDraftOut,
             dependencies=[Depends(matching_enabled)],
             summary="An editable draft for either side of a stored match; not saved or sent")
def draft_proposal(
    body: ProposalDraftIn, user: CurrentUser, request: Request,
    service: Annotated[ProposalDraftService, Depends(get_proposal_service)],
) -> ProposalDraftOut:
    try:
        return service.draft(user, body.campaign_id, body.creator_id,
                             correlation_id=correlation_id_of(request))
    except DiscoveryNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc


@router.post("/campaigns/{campaign_id}/parse-brief", response_model=BriefDraftOut,
             summary="Read the stored brief into a requirements draft for D08 (F6)")
def parse_brief(
    campaign_id: UUID, user: Brand, request: Request,
    service: Annotated[BriefParseService, Depends(get_brief_service)],
) -> BriefDraftOut:
    try:
        return service.parse(user, campaign_id, correlation_id=correlation_id_of(request))
    except BriefParseNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except BriefParseRejected as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc


@router.get("/ai/runs/{run_id}", response_model=AIRunOut,
            summary="One AI call: status, latency, prompt version, fallback (no text)")
def ai_run(
    run_id: UUID, user: CurrentUser,
    service: Annotated[AIRunService, Depends(get_run_service)],
) -> AIRunOut:
    try:
        return service.get(run_id, user)
    except AIRunNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
