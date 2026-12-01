"""Authenticated global search; caller identity always comes from the access token."""

import logging
from functools import lru_cache
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query

from app.ai.embeddings.search_encoder import E5SearchEncoder, EncoderUnavailable, process_encoder
from app.api.deps import ActiveRole, CurrentUser, DbSession, require_role
from app.core.config import settings
from app.models.enums import UserRole
from app.models.user import User
from app.schemas.discovery import OpportunitiesV2
from app.schemas.search import OpportunityResponse, SearchKind, SearchRequest, SearchResponse
from app.services import search_cache
from app.services.discovery import DiscoveryNotFound, DiscoveryService
from app.services.opportunity import (
    OpportunityCreatorNotFound,
    OpportunityError,
    OpportunityService,
)
from app.services.search import SearchIndexUnavailable, SearchService

router = APIRouter(tags=["search"])
logger = logging.getLogger(__name__)


@lru_cache
def get_search_encoder() -> E5SearchEncoder:
    return process_encoder(settings.search_model_path)


def search_service(db: DbSession) -> SearchService:
    try:
        return SearchService(db, get_search_encoder(), semantic_floor=settings.search_semantic_floor,
                             keyword_fallback=settings.matching_v2_enabled,
                             corpus_cache=search_cache.corpus_cache())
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
    service: Annotated[SearchService, Depends(search_service)],
    q: Annotated[str, Query(min_length=2, max_length=500, pattern=r".*\S.*")],
    kind: SearchKind | None = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 10,
    offset: Annotated[int, Query(ge=0, le=1000)] = 0,
    actor: Annotated[SearchKind | None, Depends(search_actor)] = None,
) -> SearchResponse:
    # No caller-provided creator_id can change visibility or impersonate another account.
    try:
        return service.search(
            SearchRequest(q=q, kind=kind, limit=limit, offset=offset),
            actor_kind=actor,
        )
    except (EncoderUnavailable, SearchIndexUnavailable) as exc:
        logger.exception("Search encoding failed for authenticated user %s", user.id)
        raise HTTPException(503, "Search is temporarily unavailable. Please try again.") from exc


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
