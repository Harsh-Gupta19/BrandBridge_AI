"""Recommendations (Build Manual F7, discovery stage 6; screens E01 to E03).

POST /api/v1/campaigns/{campaign_id}/recommendations/generate   run the pipeline, persist, return
GET  /api/v1/campaigns/{campaign_id}/recommendations             the stored ranking
GET  /api/v1/campaigns/{campaign_id}/exclusions                  who was left out, and why
GET  /api/v1/creators/me/opportunity-feed                        Direction B: my feed (B11)
POST /api/v1/creators/me/opportunities/refresh                   recompute my feed
GET  /api/v1/creators/me/opportunities/{campaign_id}             one feed item (B12)
GET  /api/v1/campaigns/{campaign_id}/recommendations/{creator_id}/explanation   grounded text (E02)
GET  /api/v1/creators/me/opportunities/{campaign_id}/explanation           grounded text (B12)
GET  /api/v1/creators/me/opportunities/{campaign_id}/brand     the brand behind it (B16, B15)

Both need the BRAND role and the brand's own campaign. The response is built from the rows
written to match_scores and match_evidence.
"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.deps import DbSession, require_role
from app.models.enums import UserRole
from app.models.user import User
from app.repositories.creator_repo import CreatorRepository
from app.schemas.brand_view import BrandViewOut
from app.schemas.proposal import ApplyContextOut
from app.schemas.recommendation import (
    ExclusionsOut,
    ExplanationOut,
    InviteDraftsOut,
    LeftOutOut,
    OpportunitiesOut,
    OpportunityItemOut,
    RecommendationsOut,
)
from app.services.apply import ApplyError, ApplyService
from app.services.brand_view import BrandViewError, BrandViewService
from app.services.discovery import DiscoveryError, DiscoveryForbiddenError, DiscoveryService
from app.services.explanation import (
    ExplanationError,
    ExplanationForbiddenError,
    ExplanationService,
)
from app.services.invite_drafts import InviteDraftService

router = APIRouter(tags=["recommendations"])

Brand = Annotated[User, Depends(require_role(UserRole.BRAND))]
CreatorUser = Annotated[User, Depends(require_role(UserRole.CREATOR))]


def get_discovery_service(db: DbSession) -> DiscoveryService:
    return DiscoveryService(db)


DiscoveryDep = Annotated[DiscoveryService, Depends(get_discovery_service)]


def _translate(error: Exception) -> HTTPException:
    if isinstance(error, DiscoveryForbiddenError | ExplanationForbiddenError):
        return HTTPException(status.HTTP_403_FORBIDDEN, "This is not your campaign.")
    if isinstance(error, DiscoveryError | ExplanationError):
        text = str(error)
        code = (
            status.HTTP_404_NOT_FOUND if "not found" in text.lower() else status.HTTP_409_CONFLICT
        )
        return HTTPException(code, text)
    raise error


@router.post(
    "/campaigns/{campaign_id}/recommendations/generate",
    response_model=RecommendationsOut,
    summary="Run discovery for a campaign and store the ranking",
    responses={
        403: {"description": "Not a brand account, or not this brand's campaign"},
        404: {"description": "Campaign not found"},
        409: {"description": "No campaign vector yet, or the brief is not confirmed"},
    },
)
def generate_recommendations(
    campaign_id: UUID,
    user: Brand,
    service: DiscoveryDep,
    top_k: Annotated[int, Query(ge=1, le=75)] = 10,
) -> RecommendationsOut:
    try:
        return service.generate_for_campaign(campaign_id, top_k=top_k, user=user)
    except Exception as error:
        raise _translate(error) from error


@router.get(
    "/campaigns/{campaign_id}/recommendations",
    response_model=RecommendationsOut,
    summary="The stored ranking for a campaign",
    responses={
        403: {"description": "Not this brand's campaign"},
        404: {"description": "Campaign not found"},
    },
)
def read_recommendations(
    campaign_id: UUID,
    user: Brand,
    service: DiscoveryDep,
    top_k: Annotated[int, Query(ge=1, le=75)] = 10,
) -> RecommendationsOut:
    try:
        return service.recommendations(campaign_id, top_k=top_k, user=user)
    except Exception as error:
        raise _translate(error) from error


@router.get(
    "/campaigns/{campaign_id}/exclusions",
    response_model=ExclusionsOut,
    summary="Creators left out by the eligibility rules, with the reason",
    responses={
        403: {"description": "Not this brand's campaign"},
        404: {"description": "Campaign not found"},
    },
)
def read_exclusions(campaign_id: UUID, user: Brand, service: DiscoveryDep) -> ExclusionsOut:
    try:
        return service.exclusions(campaign_id, user=user)
    except Exception as error:
        raise _translate(error) from error


def _my_creator_id(db: DbSession, user: User) -> UUID:
    profile = CreatorRepository(db).get_by_user(user.id)
    if profile is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Create your creator profile first.")
    return profile.id


# Not "/creators/me/opportunities": the search module serves its own suggestions list on that
# path and is registered first, so this handler would never be reached.
@router.get(
    "/creators/me/opportunity-feed",
    response_model=OpportunitiesOut,
    summary="My opportunity feed (Direction B), computed on first open",
    responses={
        404: {"description": "No creator profile yet"},
        409: {"description": "No vector yet"},
    },
)
def read_opportunities(
    user: CreatorUser,
    db: DbSession,
    service: DiscoveryDep,
    top_k: Annotated[int, Query(ge=1, le=75)] = 10,
) -> OpportunitiesOut:
    creator_id = _my_creator_id(db, user)
    try:
        stored = service.opportunities(creator_id, top_k=top_k, user=user)
        if stored.items:
            return stored
        return service.refresh_for_creator(creator_id, top_k=top_k, user=user)
    except Exception as error:
        raise _translate(error) from error


@router.post(
    "/creators/me/opportunities/refresh",
    response_model=OpportunitiesOut,
    summary="Recompute my opportunity feed",
    responses={
        404: {"description": "No creator profile yet"},
        409: {"description": "No vector yet"},
    },
)
def refresh_opportunities(
    user: CreatorUser,
    db: DbSession,
    service: DiscoveryDep,
    top_k: Annotated[int, Query(ge=1, le=75)] = 10,
) -> OpportunitiesOut:
    creator_id = _my_creator_id(db, user)
    try:
        return service.refresh_for_creator(creator_id, top_k=top_k, user=user)
    except Exception as error:
        raise _translate(error) from error


@router.get(
    "/creators/me/opportunities/{campaign_id}",
    response_model=OpportunityItemOut,
    summary="One campaign from my feed, with its scores and reasons",
    responses={404: {"description": "Not in the feed"}},
)
def read_opportunity(
    campaign_id: UUID, user: CreatorUser, db: DbSession, service: DiscoveryDep
) -> OpportunityItemOut:
    creator_id = _my_creator_id(db, user)
    try:
        return service.opportunity(creator_id, campaign_id, user=user)
    except Exception as error:
        raise _translate(error) from error


def get_explanation_service(db: DbSession) -> ExplanationService:
    return ExplanationService(db)


ExplanationDep = Annotated[ExplanationService, Depends(get_explanation_service)]


@router.get(
    "/campaigns/{campaign_id}/recommendations/{creator_id}/explanation",
    response_model=ExplanationOut,
    summary="Why this creator, in two checked sentences (generated once, then read back)",
    responses={
        403: {"description": "Not this brand's campaign"},
        409: {"description": "No score yet"},
    },
)
def read_brand_explanation(
    campaign_id: UUID,
    creator_id: UUID,
    user: Brand,
    service: ExplanationDep,
    force: bool = False,
) -> ExplanationOut:
    try:
        return ExplanationOut(
            **service.for_brand(user, campaign_id, creator_id, force=force).as_dict(),
            match_score_id=_score_id(service, campaign_id, creator_id, "BRAND_TO_CREATOR"),
        )
    except Exception as error:
        raise _translate(error) from error


@router.get(
    "/creators/me/opportunities/{campaign_id}/explanation",
    response_model=ExplanationOut,
    summary="Why this campaign is in my feed, in two checked sentences",
    responses={404: {"description": "No creator profile"}, 409: {"description": "No score yet"}},
)
def read_creator_explanation(
    campaign_id: UUID,
    user: CreatorUser,
    db: DbSession,
    service: ExplanationDep,
    force: bool = False,
) -> ExplanationOut:
    creator_id = _my_creator_id(db, user)
    try:
        return ExplanationOut(
            **service.for_creator(user, campaign_id, force=force).as_dict(),
            match_score_id=_score_id(service, campaign_id, creator_id, "CREATOR_TO_BRAND"),
        )
    except Exception as error:
        raise _translate(error) from error


def _score_id(
    service: ExplanationService, campaign_id: UUID, creator_id: UUID, direction: str
) -> UUID:
    return service._row(campaign_id, creator_id, direction).id  # noqa: SLF001 - same module family


@router.get(
    "/campaigns/{campaign_id}/invite-drafts",
    response_model=InviteDraftsOut,
    summary="The invite screen (E05): card totals and a draft message per chosen creator",
)
def invite_drafts(
    campaign_id: UUID,
    user: Brand,
    db: DbSession,
    creators: Annotated[str, Query(min_length=1, max_length=2000)],
) -> InviteDraftsOut:
    ids = [UUID(part.strip()) for part in creators.split(",") if part.strip()]
    try:
        return InviteDraftService(db).drafts(user, campaign_id, ids)
    except Exception as error:
        raise _translate(error) from error


@router.get(
    "/creators/me/opportunities/{campaign_id}/apply",
    response_model=ApplyContextOut,
    summary="What applying would send: the ask at my card, and the checks before sending",
    responses={404: {"description": "Not open for applications"}},
)
def apply_context(campaign_id: UUID, user: CreatorUser, db: DbSession) -> ApplyContextOut:
    try:
        return ApplyService(db).context(user, campaign_id)
    except ApplyError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error


@router.get(
    "/creators/me/opportunities/{campaign_id}/brand",
    response_model=BrandViewOut,
    summary="The brand behind a campaign, as I see it (B16), and its documents (B15)",
    responses={404: {"description": "The brand isn't taking creators"}},
)
def brand_view(campaign_id: UUID, user: CreatorUser, db: DbSession) -> BrandViewOut:
    try:
        return BrandViewService(db).for_creator(user, campaign_id)
    except BrandViewError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error


@router.get(
    "/creators/me/opportunities-left-out",
    response_model=LeftOutOut,
    summary="Why published campaigns didn't reach me, counted by rule",
)
def left_out(user: CreatorUser, db: DbSession, service: DiscoveryDep) -> LeftOutOut:
    creator_id = _my_creator_id(db, user)
    try:
        return service.left_out(creator_id, user=user)
    except Exception as error:
        raise _translate(error) from error
