"""LangGraph campaign-match routes (Build Manual F12; docs/architecture/langgraph-workflow.md),
for the campaign's brand, behind AI_WORKFLOW_ENABLED (and AI_CHAINS_ENABLED, MATCHING_V2_ENABLED):

- POST /ai/campaign-match                    start: the top N matches with their explanations,
  stopped for approval (or ``needs_confirmation`` when D08 is not confirmed)
- GET  /ai/campaign-match/{run_id}           where the run stands
- POST /ai/campaign-match/{run_id}/approve   the picked creators: one DRAFT proposal each
- POST /ai/campaign-match/{run_id}/reject    end without proposals

Layer rule: route handlers call one service method and map domain errors to HTTP.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.api.deps import DbSession, require_role
from app.core.config import settings
from app.core.errors import correlation_id_of
from app.models.enums import UserRole
from app.models.user import User
from app.schemas.ai_workflow import CampaignMatchApprove, CampaignMatchRunOut, CampaignMatchStart
from app.services.campaign_match_workflow import (
    CampaignMatchWorkflow,
    WorkflowConflict,
    WorkflowNotFound,
)


def workflow_enabled() -> None:
    if not (settings.ai_workflow_enabled and settings.ai_chains_enabled
            and settings.matching_v2_enabled):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")


router = APIRouter(prefix="/ai/campaign-match", tags=["ai-workflow"],
                   dependencies=[Depends(workflow_enabled)])

Brand = Annotated[User, Depends(require_role(UserRole.BRAND))]


def get_workflow(db: DbSession) -> CampaignMatchWorkflow:
    return CampaignMatchWorkflow(db)


Workflow = Annotated[CampaignMatchWorkflow, Depends(get_workflow)]


def _call(fn, *args, **kwargs) -> CampaignMatchRunOut:
    try:
        return fn(*args, **kwargs)
    except WorkflowNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except WorkflowConflict as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc


@router.post("", response_model=CampaignMatchRunOut,
             summary="Run the campaign-match graph up to the brand's approval (F12)")
def start(body: CampaignMatchStart, user: Brand, request: Request,
          service: Workflow) -> CampaignMatchRunOut:
    return _call(service.start, user, body.campaign_id, creator_ids=body.creator_ids,
                 correlation_id=correlation_id_of(request))


@router.get("/{run_id}", response_model=CampaignMatchRunOut, summary="Where a run stands")
def get(run_id: UUID, user: Brand, service: Workflow) -> CampaignMatchRunOut:
    return _call(service.get, user, run_id)


@router.post("/{run_id}/approve", response_model=CampaignMatchRunOut,
             summary="Approve picked creators: one DRAFT proposal each, nothing sent")
def approve(run_id: UUID, body: CampaignMatchApprove, user: Brand, request: Request,
            service: Workflow) -> CampaignMatchRunOut:
    return _call(service.approve, user, run_id, body.creator_ids,
                 correlation_id=correlation_id_of(request))


@router.post("/{run_id}/reject", response_model=CampaignMatchRunOut,
             summary="End the run without proposals")
def reject(run_id: UUID, user: Brand, request: Request,
           service: Workflow) -> CampaignMatchRunOut:
    return _call(service.reject, user, run_id, correlation_id=correlation_id_of(request))
