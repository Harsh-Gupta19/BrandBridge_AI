"""Proposal routes (Build Manual Part 4; screens: Proposals inbox, proposal detail).

POST /api/v1/campaigns/{campaign_id}/invitations              brand invites one creator
POST /api/v1/campaigns/{campaign_id}/invitations/from-drafts  brand sends the approved E05 drafts
POST /api/v1/campaigns/{campaign_id}/proposals                creator pitches the campaign
GET  /api/v1/proposals?box=incoming|outgoing|all&status=      my proposals, both sides
GET  /api/v1/proposals/{id}                                   detail with versions and messages
POST /api/v1/proposals/{id}/counter | accept | reject | withdraw
POST /api/v1/proposals/{id}/messages

Route handlers call one service method; the service decides who may do what.
"""

from __future__ import annotations

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.deps import CurrentUser, DbSession, require_role
from app.models.enums import ProposalStatus, UserRole
from app.models.user import User
from app.schemas.proposal import (
    CounterIn,
    InvitationCreate,
    InvitationsFromDraftsOut,
    MessageIn,
    ProposalCreate,
    ProposalDetailOut,
    ProposalListOut,
)
from app.services.proposal import (
    ProposalConflictError,
    ProposalError,
    ProposalForbiddenError,
    ProposalService,
)

router = APIRouter(tags=["proposals"])

Brand = Annotated[User, Depends(require_role(UserRole.BRAND))]
Creator = Annotated[User, Depends(require_role(UserRole.CREATOR))]


def get_service(db: DbSession) -> ProposalService:
    return ProposalService(db)


ServiceDep = Annotated[ProposalService, Depends(get_service)]


def translate(error: Exception) -> HTTPException:
    if isinstance(error, ProposalForbiddenError):
        return HTTPException(status.HTTP_403_FORBIDDEN, str(error))
    if isinstance(error, ProposalConflictError):
        return HTTPException(status.HTTP_409_CONFLICT, str(error))
    if isinstance(error, ProposalError):
        return HTTPException(status.HTTP_404_NOT_FOUND, str(error))
    raise error


@router.post(
    "/campaigns/{campaign_id}/invitations",
    response_model=ProposalDetailOut,
    status_code=status.HTTP_201_CREATED,
    summary="Invite a creator to a published campaign",
)
def invite(
    campaign_id: UUID, body: InvitationCreate, user: Brand, service: ServiceDep
) -> ProposalDetailOut:
    try:
        return service.invite(user, campaign_id, body, body.creator_id)
    except Exception as error:
        raise translate(error) from error


@router.post(
    "/campaigns/{campaign_id}/invitations/from-drafts",
    response_model=InvitationsFromDraftsOut,
    summary="Send the approved workflow drafts as invitations",
)
def invite_from_drafts(
    campaign_id: UUID, user: Brand, service: ServiceDep
) -> InvitationsFromDraftsOut:
    try:
        return service.invitations_from_drafts(user, campaign_id)
    except Exception as error:
        raise translate(error) from error


@router.post(
    "/campaigns/{campaign_id}/proposals",
    response_model=ProposalDetailOut,
    status_code=status.HTTP_201_CREATED,
    summary="Pitch a published campaign as a creator",
)
def pitch(
    campaign_id: UUID, body: ProposalCreate, user: Creator, service: ServiceDep
) -> ProposalDetailOut:
    try:
        return service.pitch(user, campaign_id, body)
    except Exception as error:
        raise translate(error) from error


@router.get("/proposals", response_model=ProposalListOut, summary="My proposals")
def list_proposals(
    user: CurrentUser,
    service: ServiceDep,
    box: Annotated[Literal["incoming", "outgoing", "all"], Query()] = "all",
    status_filter: Annotated[ProposalStatus | None, Query(alias="status")] = None,
) -> ProposalListOut:
    return service.list(user, box=box, status=status_filter)


@router.get("/proposals/{proposal_id}", response_model=ProposalDetailOut, summary="One proposal")
def read_proposal(proposal_id: UUID, user: CurrentUser, service: ServiceDep) -> ProposalDetailOut:
    try:
        return service.get(user, proposal_id)
    except Exception as error:
        raise translate(error) from error


@router.post(
    "/proposals/{proposal_id}/counter",
    response_model=ProposalDetailOut,
    summary="Counter with new terms (appends a version)",
)
def counter(
    proposal_id: UUID, body: CounterIn, user: CurrentUser, service: ServiceDep
) -> ProposalDetailOut:
    try:
        return service.counter(user, proposal_id, body)
    except Exception as error:
        raise translate(error) from error


@router.post(
    "/proposals/{proposal_id}/accept",
    response_model=ProposalDetailOut,
    summary="Accept the current offer; creates the collaboration",
)
def accept(proposal_id: UUID, user: CurrentUser, service: ServiceDep) -> ProposalDetailOut:
    try:
        return service.accept(user, proposal_id)
    except Exception as error:
        raise translate(error) from error


@router.post("/proposals/{proposal_id}/reject", response_model=ProposalDetailOut, summary="Reject")
def reject(proposal_id: UUID, user: CurrentUser, service: ServiceDep) -> ProposalDetailOut:
    try:
        return service.reject(user, proposal_id)
    except Exception as error:
        raise translate(error) from error


@router.post(
    "/proposals/{proposal_id}/withdraw", response_model=ProposalDetailOut, summary="Withdraw"
)
def withdraw(proposal_id: UUID, user: CurrentUser, service: ServiceDep) -> ProposalDetailOut:
    try:
        return service.withdraw(user, proposal_id)
    except Exception as error:
        raise translate(error) from error


@router.post(
    "/proposals/{proposal_id}/messages",
    response_model=ProposalDetailOut,
    summary="Add a note to the proposal thread",
)
def add_message(
    proposal_id: UUID, body: MessageIn, user: CurrentUser, service: ServiceDep
) -> ProposalDetailOut:
    try:
        return service.add_message(user, proposal_id, body.body)
    except Exception as error:
        raise translate(error) from error
