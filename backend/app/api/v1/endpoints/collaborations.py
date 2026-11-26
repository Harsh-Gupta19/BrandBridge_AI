"""Collaboration routes (Build Manual Part 4 / 6; C06 agreement; the board and workspace are Flow 08).

GET   /api/v1/collaborations/{id}                    detail: messages, latest agreement (C06)
POST  /api/v1/collaborations/{id}/messages
POST  /api/v1/collaborations/{id}/agreement/draft    draft terms from the accepted proposal
POST  /api/v1/collaborations/{id}/agreement/approve  one side approves; both are needed

Route handlers call one service method; the service decides who may do what.
"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status

from app.api.deps import CurrentUser, DbSession
from app.schemas.proposal import CollaborationDetailOut, MessageIn
from app.services.collaboration import (
    CollaborationConflictError,
    CollaborationError,
    CollaborationForbiddenError,
    CollaborationService,
)

router = APIRouter(tags=["collaborations"])


def get_service(db: DbSession) -> CollaborationService:
    return CollaborationService(db)


ServiceDep = Annotated[CollaborationService, Depends(get_service)]


def translate(error: Exception) -> HTTPException:
    if isinstance(error, CollaborationForbiddenError):
        return HTTPException(status.HTTP_403_FORBIDDEN, str(error))
    if isinstance(error, CollaborationConflictError):
        return HTTPException(status.HTTP_409_CONFLICT, str(error))
    if isinstance(error, CollaborationError):
        return HTTPException(status.HTTP_404_NOT_FOUND, str(error))
    raise error



@router.get(
    "/collaborations/{collaboration_id}",
    response_model=CollaborationDetailOut,
    summary="One collaboration",
)
def read(collaboration_id: UUID, user: CurrentUser, service: ServiceDep) -> CollaborationDetailOut:
    try:
        return service.get(user, collaboration_id)
    except Exception as error:
        raise translate(error) from error



@router.post(
    "/collaborations/{collaboration_id}/messages",
    response_model=CollaborationDetailOut,
    summary="Add a note to the collaboration thread",
)
def add_message(
    collaboration_id: UUID, body: MessageIn, user: CurrentUser, service: ServiceDep
) -> CollaborationDetailOut:
    try:
        return service.add_message(user, collaboration_id, body.body)
    except Exception as error:
        raise translate(error) from error


@router.post(
    "/collaborations/{collaboration_id}/agreement/draft",
    response_model=CollaborationDetailOut,
    summary="Draft the agreement from the accepted proposal and the brand's guidelines",
)
def draft_agreement(
    collaboration_id: UUID, user: CurrentUser, service: ServiceDep
) -> CollaborationDetailOut:
    try:
        return service.draft_agreement(user, collaboration_id)
    except Exception as error:
        raise translate(error) from error


@router.post(
    "/collaborations/{collaboration_id}/agreement/approve",
    response_model=CollaborationDetailOut,
    summary="Approve the latest agreement draft from my side",
)
def approve_agreement(
    collaboration_id: UUID, user: CurrentUser, service: ServiceDep
) -> CollaborationDetailOut:
    try:
        return service.approve_agreement(user, collaboration_id)
    except Exception as error:
        raise translate(error) from error
