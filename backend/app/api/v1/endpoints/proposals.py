"""Proposal routes.

E05 Invite the shortlist (the campaign's brand only; another brand's campaign is 404):

- GET  /campaigns/{campaign_id}/invitations/new?creator_id=..   the page: each chosen creator's
  rank, match, card total, a template message and any open proposal or saved draft
- POST /campaigns/{campaign_id}/invitations    one invitation: a proposal (BRAND, SUBMITTED, v1)
  or, with status DRAFT, a saved draft

Both read the stored matches, so they follow MATCHING_V2_ENABLED (404 when off) like E01-E04.
The AI-assisted message is POST /ai/proposals/draft (LangChain, app/api/v1/endpoints/ai.py).

Layer rule: route handlers call one service method and map domain errors to HTTP.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.deps import DbSession, require_role
from app.api.v1.endpoints._placeholder import planned_module
from app.api.v1.endpoints.matching import matching_v2_enabled
from app.models.enums import UserRole
from app.models.user import User
from app.schemas.placeholder import PlaceholderResponse
from app.schemas.proposal import InvitationIn, InvitationOut, InvitePageOut
from app.services.invitation import (
    MAX_CREATORS,
    InvitationConflict,
    InvitationNotFound,
    InvitationService,
)

router = APIRouter(tags=["proposals"])

Brand = Annotated[User, Depends(require_role(UserRole.BRAND))]


def get_invitation_service(db: DbSession) -> InvitationService:
    return InvitationService(db)


Invitations = Annotated[InvitationService, Depends(get_invitation_service)]


def _call(fn, *args):
    try:
        return fn(*args)
    except InvitationNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except InvitationConflict as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc


@router.get("/proposals", response_model=PlaceholderResponse)
def proposals_placeholder() -> PlaceholderResponse:
    return planned_module("proposals")


@router.get("/campaigns/{campaign_id}/invitations/new", response_model=InvitePageOut,
            dependencies=[Depends(matching_v2_enabled)],
            summary="E05: the shortlist to invite, with card totals and a template message")
def invite_page(campaign_id: UUID, user: Brand, service: Invitations,
                creator_id: Annotated[list[UUID], Query(max_length=MAX_CREATORS)]
                ) -> InvitePageOut:
    return _call(service.page, user, campaign_id, creator_id)


@router.post("/campaigns/{campaign_id}/invitations", response_model=InvitationOut,
             status_code=status.HTTP_201_CREATED, dependencies=[Depends(matching_v2_enabled)],
             summary="E05: invite one creator (a proposal from the brand), or save it as a draft")
def invite(campaign_id: UUID, body: InvitationIn, user: Brand,
           service: Invitations) -> InvitationOut:
    return _call(service.send, user, campaign_id, body)
