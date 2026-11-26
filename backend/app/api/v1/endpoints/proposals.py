"""Proposal routes.

E05 Invite the shortlist (the campaign's brand only; another brand's campaign is 404):

- GET  /campaigns/{campaign_id}/invitations/new?creator_id=..   the page: each chosen creator's
  rank, match, card total, a template message and any open proposal or saved draft
- POST /campaigns/{campaign_id}/invitations    one invitation: a proposal (BRAND, SUBMITTED, v1)
  or, with status DRAFT, a saved draft

Both read the stored matches, so they follow MATCHING_V2_ENABLED (404 when off) like E01-E04.
The AI-assisted message is POST /ai/proposals/draft (LangChain, app/api/v1/endpoints/ai.py).

Flow 07 (both sides; the service decides who may do what, 403 / 404 / 409):

- GET  /creators/me/opportunities/{campaign_id}/apply   C01: the ask at my card, checks, a message
- POST /campaigns/{campaign_id}/proposals     C01: a creator's proposal (or DRAFT)
- GET  /proposals?box=incoming|outgoing|all&status=   C03 / E06: my proposals, both sides
- GET  /proposals/{id}                         C02 / C04: detail with versions and messages
- POST /proposals/{id}/counter | accept | reject | withdraw   C04 / C05 (accept drafts the
  agreement, C06)
- POST /proposals/{id}/messages

Layer rule: route handlers call one service method and map domain errors to HTTP.
"""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.deps import CurrentUser, DbSession, require_role
from app.api.v1.endpoints.matching import matching_v2_enabled
from app.models.enums import ProposalStatus, UserRole
from app.models.user import User
from app.schemas.proposal import (
    ApplyContextOut,
    CounterIn,
    InvitationIn,
    InvitationOut,
    InvitePageOut,
    MessageIn,
    ProposalCreate,
    ProposalDetailOut,
    ProposalListOut,
)
from app.services.apply import ApplyError, ApplyService
from app.services.invitation import (
    MAX_CREATORS,
    InvitationConflict,
    InvitationNotFound,
    InvitationService,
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


def get_invitation_service(db: DbSession) -> InvitationService:
    return InvitationService(db)


Invitations = Annotated[InvitationService, Depends(get_invitation_service)]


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


def _call(fn, *args):
    try:
        return fn(*args)
    except InvitationNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except InvitationConflict as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc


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


@router.get(
    "/creators/me/opportunities/{campaign_id}/apply",
    response_model=ApplyContextOut,
    summary="C01: the brief's ask at my card and the checks before applying",
)
def apply_context(campaign_id: UUID, user: Creator, db: DbSession) -> ApplyContextOut:
    try:
        return ApplyService(db).context(user, campaign_id)
    except ApplyError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error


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
