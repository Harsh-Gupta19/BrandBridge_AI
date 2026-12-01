"""Creator profile endpoints (creator setup A03 -> B09).

GET  /api/v1/creators/me                    the signed-in creator's profile (404 if none)
POST /api/v1/creators                       first save; creates the profile if needed
PUT  /api/v1/creators/{creator_id}          every later "Save and continue"
GET  /api/v1/creators/{creator_id}/content  posts read from connected platforms
GET  /api/v1/creators/{creator_id}/content-analysis      the model summary of those posts
POST /api/v1/creators/{creator_id}/content-analysis/run  ask the worker to analyse them
PUT  /api/v1/creators/{creator_id}/content-analysis/edits  the creator's own category / topic edits
GET  /api/v1/creators/me/content-insights          B17 header stats and content area cards
GET  /api/v1/creators/me/content-insights/posts    B17 posts with their labels (filter, paging)
POST /api/v1/creators/me/content-items/{item_id}/topic   B17 the creator fixes one post's topic

All routes need the CREATOR role, and a creator can only read or write their own profile.
"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Response, status

from app.api.deps import DbSession, require_role
from app.models.enums import UserRole
from app.models.user import User
from app.schemas.content_analysis import (
    ContentAnalysisRunRequestOut,
    ContentEditsIn,
    CreatorContentAnalysisOut,
)
from app.schemas.content_insights import (
    ContentInsightsOut,
    InsightPostOut,
    InsightPostsPage,
    InsightsFilter,
    TopicFixIn,
)
from app.schemas.creator import (
    ApiPlatform,
    ContentItemPage,
    CreatorProfileOut,
    CreatorProfileWrite,
)
from app.services import search_refresh
from app.services.content_insights import (
    ContentInsightsDisabled,
    ContentInsightsService,
    ContentItemNotFound,
    InvalidTopic,
)
from app.services.content_storage import TaxonomyError
from app.services.creator import (
    AccountRequiredError,
    CreatorForbiddenError,
    CreatorNotFoundError,
    CreatorService,
    InvalidRateCardError,
    ProfileIncompleteError,
)
from app.services.creator_content_analysis import (
    CreatorContentAnalysisService,
    InvalidContentEdit,
)
from app.services.social_connection import ConnectionNotFoundError, ConnectionRejectedError

router = APIRouter(prefix="/creators", tags=["creators"])

Creator = Annotated[User, Depends(require_role(UserRole.CREATOR))]


def get_creator_service(db: DbSession) -> CreatorService:
    return CreatorService(db)


CreatorServiceDep = Annotated[CreatorService, Depends(get_creator_service)]


def _translate(error: Exception) -> HTTPException:
    if isinstance(error, CreatorNotFoundError):
        return HTTPException(status.HTTP_404_NOT_FOUND, "Creator profile not found.")
    if isinstance(error, CreatorForbiddenError):
        return HTTPException(status.HTTP_403_FORBIDDEN, "This is not your creator profile.")
    if isinstance(error, ProfileIncompleteError):
        return HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Your profile isn't complete enough to publish yet.",
        )
    if isinstance(error, AccountRequiredError):
        return HTTPException(
            status.HTTP_409_CONFLICT,
            "Connect at least one social account before moving on.",
        )
    if isinstance(error, ConnectionNotFoundError):
        return HTTPException(status.HTTP_404_NOT_FOUND, "That connection was not found.")
    if isinstance(error, (ConnectionRejectedError, InvalidRateCardError)):
        return HTTPException(status.HTTP_409_CONFLICT, str(error))
    if isinstance(error, (ContentInsightsDisabled,)):
        return HTTPException(status.HTTP_404_NOT_FOUND, "Not Found")
    if isinstance(error, ContentItemNotFound):
        return HTTPException(status.HTTP_404_NOT_FOUND, "Post not found.")
    if isinstance(error, (InvalidTopic, TaxonomyError, InvalidContentEdit)):
        return HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(error))
    raise error


@router.get("/me", response_model=CreatorProfileOut, summary="The signed-in creator's profile")
def read_my_profile(user: Creator, service: CreatorServiceDep) -> CreatorProfileOut:
    profile = service.get_mine(user)
    if profile is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Creator profile not found.")
    return profile


def get_content_insights_service(db: DbSession) -> ContentInsightsService:
    return ContentInsightsService(db)


ContentInsightsDep = Annotated[ContentInsightsService, Depends(get_content_insights_service)]


@router.get(
    "/me/content-insights",
    response_model=ContentInsightsOut,
    summary="B17: how the content models read the signed-in creator's posts (owner only)",
)
def read_content_insights(user: Creator, service: ContentInsightsDep) -> ContentInsightsOut:
    try:
        return service.overview(user)
    except Exception as error:
        raise _translate(error) from error


@router.get(
    "/me/content-insights/posts",
    response_model=InsightPostsPage,
    summary="B17: the signed-in creator's posts with their topic, language and paid labels",
)
def read_content_insight_posts(
    user: Creator,
    service: ContentInsightsDep,
    filter: InsightsFilter = InsightsFilter.ALL,  # noqa: A002 - the documented query name
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> InsightPostsPage:
    try:
        return service.posts(user, filter, limit, offset)
    except Exception as error:
        raise _translate(error) from error


@router.post(
    "/me/content-items/{item_id}/topic",
    response_model=InsightPostOut,
    summary="B17: fix one post's topic (used from the next analysis refresh)",
)
def fix_content_item_topic(
    item_id: UUID, body: TopicFixIn, user: Creator, service: ContentInsightsDep
) -> InsightPostOut:
    try:
        return service.fix_topic(user, item_id, body)
    except Exception as error:
        raise _translate(error) from error


@router.post(
    "",
    response_model=CreatorProfileOut,
    status_code=status.HTTP_201_CREATED,
    summary="First save of the creator profile",
)
def create_profile(
    body: CreatorProfileWrite, user: Creator, service: CreatorServiceDep, response: Response,
    background_tasks: BackgroundTasks, db: DbSession,
) -> CreatorProfileOut:
    try:
        profile, created = service.create(user, body)
    except Exception as error:
        raise _translate(error) from error
    if not created:
        response.status_code = status.HTTP_200_OK
    background_tasks.add_task(search_refresh.refresh_creator, db.get_bind(), profile.id)
    return profile


@router.put(
    "/{creator_id}",
    response_model=CreatorProfileOut,
    summary="Save one setup step of the creator profile",
)
def update_profile(
    creator_id: UUID, body: CreatorProfileWrite, user: Creator, service: CreatorServiceDep,
    background_tasks: BackgroundTasks, db: DbSession,
) -> CreatorProfileOut:
    try:
        out = service.update(user, creator_id, body)
    except Exception as error:
        raise _translate(error) from error
    # The profile text and the newest captions feed the creator's search vector.
    background_tasks.add_task(search_refresh.refresh_creator, db.get_bind(), creator_id)
    return out


@router.get(
    "/{creator_id}/content",
    response_model=ContentItemPage,
    summary="Posts read from the creator's connected platforms",
)
def list_content(
    creator_id: UUID,
    user: Creator,
    service: CreatorServiceDep,
    platform: ApiPlatform | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ContentItemPage:
    try:
        return service.content_page(user, creator_id, platform=platform, limit=limit, offset=offset)
    except Exception as error:
        raise _translate(error) from error


def get_content_analysis_service(db: DbSession) -> CreatorContentAnalysisService:
    return CreatorContentAnalysisService(db)


@router.get(
    "/{creator_id}/content-analysis",
    response_model=CreatorContentAnalysisOut,
    summary="The creator's own model summary of their posts (owner only)",
)
def read_content_analysis(
    creator_id: UUID,
    user: Creator,
    service: Annotated[CreatorContentAnalysisService, Depends(get_content_analysis_service)],
) -> CreatorContentAnalysisOut:
    try:
        return service.read(user, creator_id)
    except Exception as error:
        raise _translate(error) from error


@router.post(
    "/{creator_id}/content-analysis/run",
    response_model=ContentAnalysisRunRequestOut,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Ask for the creator's posts to be analysed (owner only; idempotent)",
)
def request_content_analysis(
    creator_id: UUID,
    user: Creator,
    service: Annotated[CreatorContentAnalysisService, Depends(get_content_analysis_service)],
    response: Response,
) -> ContentAnalysisRunRequestOut:
    try:
        result = service.request_run(user, creator_id)
    except Exception as error:
        raise _translate(error) from error
    if result.status != "queued":
        response.status_code = status.HTTP_200_OK
    return result


@router.put(
    "/{creator_id}/content-analysis/edits",
    response_model=CreatorContentAnalysisOut,
    summary="Save the creator's own added / removed categories on the graph (owner only)",
)
def save_content_analysis_edits(
    creator_id: UUID,
    body: ContentEditsIn,
    user: Creator,
    service: Annotated[CreatorContentAnalysisService, Depends(get_content_analysis_service)],
    background_tasks: BackgroundTasks,
    db: DbSession,
) -> CreatorContentAnalysisOut:
    try:
        out = service.save_edits(user, creator_id, body)
    except Exception as error:
        raise _translate(error) from error
    if service.profile_filled:  # "What you create about" changed: re-encode the search vector
        background_tasks.add_task(search_refresh.refresh_creator, db.get_bind(), creator_id)
    return out
