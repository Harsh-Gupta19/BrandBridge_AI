"""Campaign endpoints (D06 campaigns, D07 describe, D08 check the brief, D09 shortlist).

GET  /api/v1/campaigns?brand=me&status=   the signed-in brand's campaigns (D06)
POST /api/v1/campaigns                    first save of a new campaign (a DRAFT)
GET  /api/v1/campaigns/{campaign_id}      one campaign
GET  /api/v1/campaigns/{campaign_id}/representation   the text its vector was built from
PUT  /api/v1/campaigns/{campaign_id}      every later "Save and continue"
GET  /api/v1/competitors?q=               the shared competitor registry (D08)

All routes need the BRAND role, and a brand only reads or writes its own campaigns.
"""

from __future__ import annotations

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.deps import DbSession, require_role
from app.models.enums import UserRole
from app.models.user import User
from app.schemas.campaign import (
    CampaignOut,
    CampaignRepresentationOut,
    CampaignStatusApi,
    CampaignSummaryOut,
    CampaignWrite,
    CompetitorEntryOut,
)
from app.services.campaign import (
    BrandSetupNeededError,
    CampaignForbiddenError,
    CampaignNotFoundError,
    CampaignRejectedError,
    CampaignRepresentationMissingError,
    CampaignService,
    CampaignUnavailableError,
)

# Documented error responses (Swagger), each with the {"detail": "..."} body.
_FORBIDDEN = {403: {"description": "Not a brand account, or not this brand's campaign"}}
_NOT_FOUND = {404: {"description": "Campaign not found"}}
_CONFLICT = {
    409: {
        "description": "Refused by a campaign rule (profile incomplete, brief too short, brief "
        "not read or not confirmed, campaign live or ended, unknown product or competitor). "
        "`detail` says why in plain words."
    }
}

router = APIRouter(tags=["campaigns"], responses={403: {"description": "Not a brand account"}})

Brand = Annotated[User, Depends(require_role(UserRole.BRAND))]


def get_campaign_service(db: DbSession) -> CampaignService:
    return CampaignService(db)


CampaignServiceDep = Annotated[CampaignService, Depends(get_campaign_service)]


def _translate(error: Exception) -> HTTPException:
    if isinstance(error, CampaignNotFoundError):
        return HTTPException(status.HTTP_404_NOT_FOUND, "Campaign not found.")
    if isinstance(error, CampaignForbiddenError):
        return HTTPException(status.HTTP_403_FORBIDDEN, "This is not your campaign.")
    if isinstance(error, BrandSetupNeededError):
        return HTTPException(
            status.HTTP_409_CONFLICT,
            "Finish your brand profile (company details and a product) before creating a campaign.",
        )
    if isinstance(error, CampaignRejectedError):
        return HTTPException(status.HTTP_409_CONFLICT, str(error))
    if isinstance(error, CampaignRepresentationMissingError):
        return HTTPException(
            status.HTTP_404_NOT_FOUND, "This campaign has no vector yet. Publish it first."
        )
    if isinstance(error, CampaignUnavailableError):
        return HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Publishing is temporarily unavailable. Nothing was changed; please try again "
            "in a minute.",
        )
    raise error


@router.get(
    "/campaigns",
    response_model=list[CampaignSummaryOut],
    summary="The signed-in brand's campaigns (D06)",
)
def list_campaigns(
    user: Brand,
    service: CampaignServiceDep,
    brand: Literal["me"] = "me",
    campaign_status: Annotated[CampaignStatusApi | None, Query(alias="status")] = None,
) -> list[CampaignSummaryOut]:
    return service.list_mine(user, campaign_status)


@router.post(
    "/campaigns",
    response_model=CampaignOut,
    status_code=status.HTTP_201_CREATED,
    summary="First save of a new campaign (D07)",
    responses=_CONFLICT,
)
def create_campaign(body: CampaignWrite, user: Brand, service: CampaignServiceDep) -> CampaignOut:
    try:
        return service.create(user, body)
    except Exception as error:
        raise _translate(error) from error


@router.get(
    "/campaigns/{campaign_id}",
    response_model=CampaignOut,
    summary="One campaign",
    responses=_FORBIDDEN | _NOT_FOUND,
)
def read_campaign(campaign_id: UUID, user: Brand, service: CampaignServiceDep) -> CampaignOut:
    try:
        return service.get(user, campaign_id)
    except Exception as error:
        raise _translate(error) from error


@router.get(
    "/campaigns/{campaign_id}/representation",
    response_model=CampaignRepresentationOut,
    summary="What the system understood: the text the campaign vector was built from",
    responses=_FORBIDDEN | {404: {"description": "Campaign not found, or no vector yet"}},
)
def read_campaign_representation(
    campaign_id: UUID, user: Brand, service: CampaignServiceDep
) -> CampaignRepresentationOut:
    try:
        return service.representation(user, campaign_id)
    except Exception as error:
        raise _translate(error) from error


@router.put(
    "/campaigns/{campaign_id}",
    response_model=CampaignOut,
    summary="Save one step of a campaign (D07 -> D09)",
    responses=_FORBIDDEN | _NOT_FOUND | _CONFLICT,
)
def update_campaign(
    campaign_id: UUID, body: CampaignWrite, user: Brand, service: CampaignServiceDep
) -> CampaignOut:
    try:
        return service.update(user, campaign_id, body)
    except Exception as error:
        raise _translate(error) from error


@router.get(
    "/competitors",
    response_model=list[CompetitorEntryOut],
    summary="Search the shared competitor registry (D08)",
)
def search_competitors(
    user: Brand,
    service: CampaignServiceDep,
    q: Annotated[str, Query(max_length=80)] = "",
) -> list[CompetitorEntryOut]:
    return service.search_competitors(q)
