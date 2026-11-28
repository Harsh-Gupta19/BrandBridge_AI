"""Ask your documents (docs/rag/README.md §16).

POST /api/v1/knowledge/ask   a brand asks about its own documents; a creator about the
                             products of campaigns they're linked to (``campaign_id``
                             narrows to one campaign). The scope comes from the signed-in
                             user and the active role (``X-Active-Role`` for dual-role
                             accounts), never from the request.
GET  /api/v1/knowledge/campaigns         B15a: the campaigns a creator can ask about (creator)
GET  /api/v1/knowledge/campaigns/{id}    one of them, or 404 if the creator isn't linked to it

404 when RAG_ENABLED is false, and for a profile, campaign or product the caller can't see.
429 when the per-user limits are reached. The handler is a plain ``def``, so FastAPI runs
it in a worker thread and the event loop never waits for the model.
"""

import logging
import time
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from app.api.deps import ActiveRole, CurrentUser, DbSession
from app.core.config import settings
from app.models.enums import UserRole
from app.schemas.knowledge import KnowledgeAnswerOut, KnowledgeAskIn
from app.schemas.knowledge_campaigns import KnowledgeCampaignOut, KnowledgeCampaignsPage
from app.services.knowledge_api import (
    KnowledgeApiService,
    KnowledgeNotFound,
    KnowledgeRateLimited,
)
from app.services.knowledge_campaigns import (
    KnowledgeCampaignNotFound,
    KnowledgeCampaignsService,
)

LIMIT_MESSAGES = {
    "minute": "You're asking quickly. Wait a minute and try again.",
    "day": "You've reached today's limit for questions. Try again tomorrow.",
}


logger = logging.getLogger(__name__)


def rag_enabled(request: Request) -> None:
    # Runs before the auth dependencies, so the handler can time auth + role resolution.
    request.state.rag_started = time.perf_counter()
    if not settings.rag_enabled:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not Found")


router = APIRouter(prefix="/knowledge", tags=["knowledge"],
                   dependencies=[Depends(rag_enabled)])


def get_knowledge_service(db: DbSession) -> KnowledgeApiService:
    return KnowledgeApiService(db)


def asking_role(active_role: ActiveRole) -> UserRole:
    # deps.get_active_role checks X-Active-Role against the user's roles; only brands and
    # creators ask.
    if active_role in (UserRole.BRAND, UserRole.CREATOR):
        return active_role
    if active_role is not None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "That role is not active on your account.")
    raise HTTPException(status.HTTP_403_FORBIDDEN, "Only brands and creators can ask questions.")


@router.post(
    "/ask",
    response_model=KnowledgeAnswerOut,
    summary="Ask a question about your documents",
    responses={
        403: {"description": "The account has no brand or creator role (or not the active one)"},
        404: {"description": "Feature off, or a profile / campaign / product you can't see"},
        429: {"description": "Too many questions; `detail` says when to try again"},
    },
)
def ask(
    request: Request,
    body: KnowledgeAskIn,
    user: CurrentUser,
    role: Annotated[UserRole, Depends(asking_role)],
    service: Annotated[KnowledgeApiService, Depends(get_knowledge_service)],
) -> KnowledgeAnswerOut:
    handler_started = time.perf_counter()
    try:
        answer = service.ask(user, role, body)
        started = getattr(request.state, "rag_started", handler_started)
        stages = {"auth": round((handler_started - started) * 1000, 1),
                  **getattr(service, "last_stages_ms", {}),
                  "handler": round((time.perf_counter() - handler_started) * 1000, 1)}
        logger.info("rag.timing %s", " ".join(f"{k}={v}" for k, v in stages.items()))
        return answer
    except KnowledgeNotFound as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found.") from error
    except KnowledgeRateLimited as limited:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS,
                            LIMIT_MESSAGES[limited.window]) from limited


# ---- B15a: the campaigns a creator can ask about (additive; the ask path above is unchanged) ----


def creator_role(active_role: ActiveRole) -> UserRole:
    if active_role != UserRole.CREATOR:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only creators can list campaigns to ask about.")
    return active_role


def get_knowledge_campaigns_service(db: DbSession) -> KnowledgeCampaignsService:
    return KnowledgeCampaignsService(db)


CreatorOnly = Annotated[UserRole, Depends(creator_role)]
KnowledgeCampaignsDep = Annotated[KnowledgeCampaignsService, Depends(get_knowledge_campaigns_service)]


@router.get(
    "/campaigns",
    response_model=KnowledgeCampaignsPage,
    summary="The campaigns the signed-in creator can ask about, with shared document counts",
)
def list_knowledge_campaigns(
    user: CurrentUser,
    _role: CreatorOnly,
    service: KnowledgeCampaignsDep,
    brand_id: UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> KnowledgeCampaignsPage:
    return service.list(user, brand_id=brand_id, limit=limit, offset=offset)


@router.get(
    "/campaigns/{campaign_id}",
    response_model=KnowledgeCampaignOut,
    summary="One campaign the signed-in creator can ask about (404 if not linked)",
)
def read_knowledge_campaign(
    campaign_id: UUID, user: CurrentUser, _role: CreatorOnly, service: KnowledgeCampaignsDep
) -> KnowledgeCampaignOut:
    try:
        return service.get(user, campaign_id)
    except KnowledgeCampaignNotFound as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found.") from error
