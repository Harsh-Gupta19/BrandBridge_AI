"""Matching v3.1 endpoints (Build Manual §6.4 names), all behind MATCHING_V2_ENABLED.

POST /campaigns/{id}/recommendations/generate   score every creator, store the set (E01)
GET  /campaigns/{id}/recommendations            the stored ranking, filtered then paged (E01)
GET  /campaigns/{id}/exclusions                 who was left out, by rule x outcome (E03)
GET  /matches/{campaign_id}/{creator_id}        one pair, shaped for the brand or the creator (E02)
POST /campaigns/{id}/shortlist/check            the shortlist's total against the budget (E05)
POST /creators/me/opportunities/refresh         score the creator against live campaigns (B11)
GET  /brands/{brand_id}/public                  public brand fields only

With the flag off every route answers 404, as before it existed. A campaign that is not the
caller's is 404, never 403, so nothing leaks.
"""

from __future__ import annotations

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.deps import CurrentUser, DbSession, require_role
from app.core.config import settings
from app.models.enums import UserRole
from app.models.user import User
from app.schemas.discovery import (
    BrandPublic,
    CreatorBrandView,
    ExclusionPage,
    GenerateResult,
    MatchDetail,
    RecommendationPage,
    RefreshResult,
    ShortlistCheckIn,
    ShortlistCheckOut,
    SuggestionsOut,
)
from app.services.discovery import (
    DiscoveryNotFound,
    DiscoveryRejected,
    DiscoveryService,
)


def matching_v2_enabled() -> None:
    if not settings.matching_v2_enabled:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")


router = APIRouter(tags=["matching"], dependencies=[Depends(matching_v2_enabled)])

Brand = Annotated[User, Depends(require_role(UserRole.BRAND))]
Creator = Annotated[User, Depends(require_role(UserRole.CREATOR))]


def get_discovery(db: DbSession) -> DiscoveryService:
    return DiscoveryService(db)


Discovery = Annotated[DiscoveryService, Depends(get_discovery)]


def _call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except DiscoveryNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except DiscoveryRejected as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc


@router.post("/campaigns/{campaign_id}/recommendations/generate", response_model=GenerateResult,
             summary="Score every creator for the campaign and store the set (E01)")
def generate(campaign_id: UUID, user: Brand, service: Discovery) -> GenerateResult:
    return _call(service.generate_for_campaign, campaign_id, user)


@router.get("/campaigns/{campaign_id}/recommendations", response_model=RecommendationPage,
            summary="The stored ranking: filter, then page; totals over the full set (E01)")
def recommendations(
    campaign_id: UUID, user: Brand, service: Discovery,
    status_: Annotated[Literal["eligible", "review", "all"], Query(alias="status")] = "all",
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0, le=5000)] = 0,
    price_band: Annotated[
        Literal["WITHIN_BUDGET", "ABOVE_BUDGET", "PRICE_UNKNOWN"] | None, Query()] = None,
    platform: Annotated[Literal["INSTAGRAM", "YOUTUBE", "BLUESKY"] | None, Query()] = None,
) -> RecommendationPage:
    return _call(service.recommendations, campaign_id, user, status=status_, limit=limit,
                 offset=offset, price_band=price_band, platform=platform)


@router.get("/campaigns/{campaign_id}/exclusions", response_model=ExclusionPage,
            summary="Who was left out or flagged, by rule x outcome, with a suggestion (E03)")
def exclusions(
    campaign_id: UUID, user: Brand, service: Discovery,
    rule: Annotated[str | None, Query(max_length=48)] = None,
    outcome: Annotated[Literal["FAIL", "REVIEW"] | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=100000)] = 0,
    suggest: Annotated[bool, Query()] = True,
) -> ExclusionPage:
    # suggest=false: counts and list only; the page then loads /exclusions/suggestions (A3).
    return _call(service.exclusions, campaign_id, user, rule=rule, outcome=outcome, limit=limit,
                 offset=offset, suggest=suggest)


@router.get("/campaigns/{campaign_id}/exclusions/suggestions", response_model=SuggestionsOut,
            summary="What one relaxed rule would recover, computed once per run (E03)")
def exclusion_suggestions(campaign_id: UUID, user: Brand, service: Discovery) -> SuggestionsOut:
    return _call(service.suggestions, campaign_id, user)


@router.get("/matches/{campaign_id}/{creator_id}", response_model=MatchDetail,
            summary="One pair: the brand's view for the campaign owner, hers for the creator (E02)")
def match(campaign_id: UUID, creator_id: UUID, user: CurrentUser,
          service: Discovery) -> MatchDetail:
    return _call(service.match_detail, campaign_id, creator_id, user)


@router.get("/campaigns/{campaign_id}/creators/{creator_id}", response_model=CreatorBrandView,
            summary="A creator in the campaign's list, as its brand sees them (E04)")
def creator_brand_view(campaign_id: UUID, creator_id: UUID, user: Brand,
                       service: Discovery) -> CreatorBrandView:
    return _call(service.creator_brand_view, campaign_id, creator_id, user)


@router.post("/campaigns/{campaign_id}/shortlist/check", response_model=ShortlistCheckOut,
             summary="The shortlist's total ask against the campaign budget (E05)")
def shortlist_check(campaign_id: UUID, body: ShortlistCheckIn, user: Brand,
                    service: Discovery) -> ShortlistCheckOut:
    return _call(service.shortlist_check, campaign_id, user, body.creator_ids)


@router.post("/creators/me/opportunities/refresh", response_model=RefreshResult,
             tags=["opportunities"], summary="Score the signed-in creator against every live campaign (B11)")
def refresh_opportunities(user: Creator, service: Discovery) -> RefreshResult:
    return _call(service.refresh_for_user, user)


@router.get("/brands/{brand_id}/public", response_model=BrandPublic,
            summary="Public brand fields only")
def brand_public(brand_id: UUID, user: CurrentUser, service: Discovery) -> BrandPublic:
    return _call(service.brand_public, brand_id, user)
