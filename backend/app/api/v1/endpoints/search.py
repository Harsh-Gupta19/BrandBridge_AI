"""Authenticated global search; caller identity always comes from the access token."""

import logging
from functools import lru_cache
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query

from app.ai.embeddings.search_encoder import E5SearchEncoder, EncoderUnavailable
from app.api.deps import ActiveRole, CurrentUser, DbSession, require_role
from app.core.config import settings
from app.models.enums import UserRole
from app.models.user import User
from app.schemas.discovery import OpportunitiesV2
from app.schemas.ranked_search import (
    CampaignSearchPage,
    CreatorSearchPage,
    DocumentSearchPage,
    SearchSort,
)
from app.schemas.search import OpportunityResponse, SearchKind, SearchRequest, SearchResponse
from app.services import search_refresh
from app.services.discovery import DiscoveryNotFound, DiscoveryRejected, DiscoveryService
from app.services.opportunity import (
    OpportunityCreatorNotFound,
    OpportunityError,
    OpportunityService,
)
from app.services.ranked_search import RankedSearchService, documents_for
from app.services.search import SearchIndexUnavailable, SearchService

router = APIRouter(tags=["search"])
logger = logging.getLogger(__name__)


@lru_cache
def get_search_encoder() -> E5SearchEncoder:
    return E5SearchEncoder(settings.search_model_path)


def search_service(db: DbSession) -> SearchService:
    try:
        return SearchService(db, get_search_encoder(), semantic_floor=settings.search_semantic_floor,
                             keyword_fallback=settings.search_keyword_fallback
                             or settings.matching_v2_enabled)
    except EncoderUnavailable as exc:
        logger.exception("Search encoder unavailable")
        raise HTTPException(503, "Search is being prepared. Please try again later.") from exc


def search_actor(role: ActiveRole) -> SearchKind | None:
    """Creators search as creators; every other role (or none) gets the brand view."""
    return SearchKind.CREATOR if role == UserRole.CREATOR else None


def opportunity_service(db: DbSession) -> OpportunityService | None:
    """Today's feed (run on read). None with MATCHING_V2_ENABLED: the stored rows are read
    instead, and no encoder is needed for that."""
    if settings.matching_v2_enabled:
        return None
    try:
        return OpportunityService(db, get_search_encoder())
    except EncoderUnavailable as exc:
        raise HTTPException(503, "Opportunities are being prepared. Please try again later.") from exc


@router.get("/search", response_model=SearchResponse)
def search(
    user: CurrentUser,
    db: DbSession,
    background_tasks: BackgroundTasks,
    service: Annotated[SearchService, Depends(search_service)],
    q: Annotated[str, Query(min_length=2, max_length=500, pattern=r".*\S.*")],
    kind: SearchKind | None = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 10,
    offset: Annotated[int, Query(ge=0, le=1000)] = 0,
    actor: Annotated[SearchKind | None, Depends(search_actor)] = None,
) -> SearchResponse:
    # No caller-provided creator_id can change visibility or impersonate another account.
    try:
        response = service.search(
            SearchRequest(q=q, kind=kind, limit=limit, offset=offset),
            actor_kind=actor,
        )
    except (EncoderUnavailable, SearchIndexUnavailable) as exc:
        logger.exception("Search encoding failed for authenticated user %s", user.id)
        raise HTTPException(503, "Search is temporarily unavailable. Please try again.") from exc
    if service.missing_entities:
        # Self-heal after the response: encode the entries that had no current vector.
        background_tasks.add_task(
            search_refresh.refresh_missing, db.get_bind(), set(service.missing_entities)
        )
    return response


def discovery_service(db: DbSession) -> DiscoveryService:
    return DiscoveryService(db)


@router.get("/creators/me/opportunities", response_model=OpportunitiesV2 | OpportunityResponse,
            tags=["opportunities"])
def opportunities(
    user: Annotated[User, Depends(require_role(UserRole.CREATOR))],
    service: Annotated[OpportunityService | None, Depends(opportunity_service)],
    discovery: Annotated[DiscoveryService, Depends(discovery_service)],
    limit: Annotated[int, Query(ge=1, le=100)] = 10,
    offset: Annotated[int, Query(ge=0, le=1000)] = 0,
) -> OpportunitiesV2 | OpportunityResponse:
    if settings.matching_v2_enabled or service is None:
        try:
            return discovery.opportunities_for_user(user, limit=limit, offset=offset)
        except DiscoveryNotFound as exc:
            raise HTTPException(404, str(exc)) from exc
    try:
        return service.suggest_for_user(
            user.id, limit=limit, offset=offset, min_creator_score=settings.creator_side_gate,
        )
    except OpportunityCreatorNotFound as exc:
        raise HTTPException(404, str(exc)) from exc
    except OpportunityError as exc:
        raise HTTPException(409, str(exc)) from exc
    except (EncoderUnavailable, SearchIndexUnavailable) as exc:
        logger.exception("Opportunities unavailable for authenticated user %s", user.id)
        raise HTTPException(503, "Opportunities are temporarily unavailable. Please try again.") from exc


# ---- Search ranked by the two-way match (v10 A04-A05c, behind MATCHING_V2_ENABLED) ------------


def ranked_search_service(db: DbSession) -> RankedSearchService:
    if not settings.matching_v2_enabled:
        raise HTTPException(404, "Not found")
    return RankedSearchService(db)


SearchQuery = Annotated[str, Query(min_length=2, max_length=500, pattern=r".*\S.*")]


@router.get("/creators/me/search/campaigns", response_model=CampaignSearchPage,
            tags=["opportunities"])
def search_campaigns_for_me(
    user: Annotated[User, Depends(require_role(UserRole.CREATOR))],
    ranked: Annotated[RankedSearchService, Depends(ranked_search_service)],
    service: Annotated[SearchService, Depends(search_service)],
    q: SearchQuery,
    sort: SearchSort = "match",
    platform: Annotated[str | None, Query(max_length=20)] = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    offset: Annotated[int, Query(ge=0, le=1000)] = 0,
) -> CampaignSearchPage:
    """A05 / A05c: the campaigns open to me that match the words, best for me first."""
    try:
        return ranked.campaigns_for_creator(user, search=service, q=q, sort=sort,
                                            platform=platform, limit=limit, offset=offset)
    except DiscoveryNotFound as exc:
        raise HTTPException(404, str(exc)) from exc
    except (EncoderUnavailable, SearchIndexUnavailable) as exc:
        logger.exception("Ranked search unavailable for creator user %s", user.id)
        raise HTTPException(503, "Search is temporarily unavailable. Please try again.") from exc


@router.get("/campaigns/{campaign_id}/search/creators", response_model=CreatorSearchPage,
            tags=["matching"])
def search_creators_for_campaign(
    campaign_id: UUID,
    user: CurrentUser,
    ranked: Annotated[RankedSearchService, Depends(ranked_search_service)],
    service: Annotated[SearchService, Depends(search_service)],
    q: SearchQuery,
    sort: SearchSort = "match",
    platform: Annotated[str | None, Query(max_length=20)] = None,
    verified_only: bool = False,
    hide_flagged: bool = False,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    offset: Annotated[int, Query(ge=0, le=1000)] = 0,
) -> CreatorSearchPage:
    """A04b / A05b: creators who match the words, ranked for my campaign like Discover."""
    try:
        return ranked.creators_for_campaign(
            campaign_id, user, search=service, q=q, sort=sort, platform=platform,
            verified_only=verified_only, hide_flagged=hide_flagged, limit=limit, offset=offset)
    except DiscoveryNotFound as exc:
        raise HTTPException(404, str(exc)) from exc
    except DiscoveryRejected as exc:
        raise HTTPException(409, str(exc)) from exc
    except (EncoderUnavailable, SearchIndexUnavailable) as exc:
        logger.exception("Ranked search unavailable for brand user %s", user.id)
        raise HTTPException(503, "Search is temporarily unavailable. Please try again.") from exc


@router.get("/search/documents", response_model=DocumentSearchPage, tags=["search"])
def search_documents(
    user: CurrentUser,
    db: DbSession,
    role: ActiveRole,
    _flag: Annotated[RankedSearchService, Depends(ranked_search_service)],
    q: SearchQuery,
    limit: Annotated[int, Query(ge=1, le=10)] = 3,
) -> DocumentSearchPage:
    """A04 / A04b "Documents": the documents the active role may read that match the words."""
    side = "CREATOR" if role == UserRole.CREATOR else "BRAND"
    return DocumentSearchPage(query=" ".join(q.split()),
                              items=documents_for(db, user, side, q, limit=limit))
