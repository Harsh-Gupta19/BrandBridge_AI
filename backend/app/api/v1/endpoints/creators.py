"""Creator profile endpoints (creator setup A03 -> B09).

GET  /api/v1/creators/me                    the signed-in creator's profile (404 if none)
POST /api/v1/creators                       first save; creates the profile if needed
PUT  /api/v1/creators/{creator_id}          every later "Save and continue"
GET  /api/v1/creators/{creator_id}/content  posts read from connected platforms
GET  /api/v1/creators/{creator_id}/content-analysis      the model summary of those posts
POST /api/v1/creators/{creator_id}/content-analysis/run  ask the worker to analyse them

All routes need the CREATOR role, and a creator can only read or write their own profile.
"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status

from app.api.deps import DbSession, require_role
from app.models.enums import UserRole
from app.models.user import User
from app.schemas.content_analysis import ContentAnalysisRunRequestOut, CreatorContentAnalysisOut
from app.schemas.creator import (
    ApiPlatform,
    ContentItemPage,
    CreatorProfileOut,
    CreatorProfileWrite,
)
from app.services.creator import (
    AccountRequiredError,
    CreatorForbiddenError,
    CreatorNotFoundError,
    CreatorService,
    InvalidRateCardError,
    ProfileIncompleteError,
)
from app.services.creator_content_analysis import CreatorContentAnalysisService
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
    raise error


@router.get("/me", response_model=CreatorProfileOut, summary="The signed-in creator's profile")
def read_my_profile(user: Creator, service: CreatorServiceDep) -> CreatorProfileOut:
    profile = service.get_mine(user)
    if profile is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Creator profile not found.")
    return profile


@router.post(
    "",
    response_model=CreatorProfileOut,
    status_code=status.HTTP_201_CREATED,
    summary="First save of the creator profile",
)
def create_profile(
    body: CreatorProfileWrite, user: Creator, service: CreatorServiceDep, response: Response
) -> CreatorProfileOut:
    try:
        profile, created = service.create(user, body)
    except Exception as error:
        raise _translate(error) from error
    if not created:
        response.status_code = status.HTTP_200_OK
    return profile


@router.put(
    "/{creator_id}",
    response_model=CreatorProfileOut,
    summary="Save one setup step of the creator profile",
)
def update_profile(
    creator_id: UUID, body: CreatorProfileWrite, user: Creator, service: CreatorServiceDep
) -> CreatorProfileOut:
    try:
        return service.update(user, creator_id, body)
    except Exception as error:
        raise _translate(error) from error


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
