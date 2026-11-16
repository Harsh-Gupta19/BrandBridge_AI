"""AI workflow routes (F12): the campaign-match graph with a human-approval interrupt.

POST /api/v1/campaigns/{campaign_id}/workflow/start    run to the approval point
POST /api/v1/ai/runs/{run_id}/decide                    approve (with the chosen creators) or reject
GET  /api/v1/ai/runs/{run_id}                           the run as it stands

All routes need the BRAND role and the brand's own campaign. Route handlers call one service
function. Nothing here sends an invitation: drafts are text the brand reviews.
"""

from __future__ import annotations

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.api.deps import DbSession, require_role
from app.models.enums import UserRole
from app.models.user import User
from app.services.match_workflow import (
    MatchWorkflowService,
    WorkflowError,
    WorkflowForbiddenError,
)

router = APIRouter(tags=["ai"])

Brand = Annotated[User, Depends(require_role(UserRole.BRAND))]


class RunOutModel(BaseModel):
    run_id: str
    status: str
    campaign_id: UUID
    shortlist: list[dict[str, Any]]
    explanations: dict[str, str]
    guidelines: list[dict[str, Any]]
    drafts: dict[str, str]
    errors: list[str]
    state_version: str
    feature_version: str
    model_version: str


class Decision(BaseModel):
    approved: bool
    creator_ids: list[UUID] = Field(default_factory=list)
    note: str | None = Field(default=None, max_length=500)


def get_workflow_service(db: DbSession) -> MatchWorkflowService:
    return MatchWorkflowService(db)


WorkflowDep = Annotated[MatchWorkflowService, Depends(get_workflow_service)]


def _translate(error: Exception) -> HTTPException:
    if isinstance(error, WorkflowForbiddenError):
        return HTTPException(status.HTTP_403_FORBIDDEN, str(error))
    if isinstance(error, WorkflowError):
        return HTTPException(status.HTTP_404_NOT_FOUND, str(error))
    if isinstance(error, ImportError | ModuleNotFoundError):
        return HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "The workflow engine is not available on this server; use the ML container.",
        )
    raise error


@router.post(
    "/campaigns/{campaign_id}/workflow/start",
    response_model=RunOutModel,
    summary="Run the match workflow up to the human-approval point",
)
def start_workflow(campaign_id: UUID, user: Brand, service: WorkflowDep) -> RunOutModel:
    try:
        return RunOutModel(**service.start(user, campaign_id).__dict__)
    except Exception as error:
        raise _translate(error) from error


@router.post(
    "/ai/runs/{run_id}/decide",
    response_model=RunOutModel,
    summary="Approve or reject the shortlist",
)
def decide_workflow(run_id: str, body: Decision, user: Brand, service: WorkflowDep) -> RunOutModel:
    try:
        return RunOutModel(
            **service.decide(
                user, run_id, approved=body.approved, creator_ids=body.creator_ids, note=body.note
            ).__dict__
        )
    except Exception as error:
        raise _translate(error) from error


@router.get("/ai/runs/{run_id}", response_model=RunOutModel, summary="One workflow run")
def read_workflow(run_id: str, user: Brand, service: WorkflowDep) -> RunOutModel:
    try:
        return RunOutModel(**service.get(user, run_id).__dict__)
    except Exception as error:
        raise _translate(error) from error
