"""Public project assistant (no sign-in): ask about the BrandBridge AI capstone project.

GET  /api/v1/project-assistant/meta   intro text and suggested questions for the chat bubble
POST /api/v1/project-assistant/ask    answer from the project documents only

404 when PROJECT_ASSISTANT_ENABLED is false (the bubble hides itself).
429 when one visitor (client IP) asks too fast or too often; the IP is used only as an
in-memory counter key (hashed) and is never stored or logged.

The scope is fixed on the server (PROJECT_DOC_IDS): a visitor can never reach brand or
creator documents. The handler is a plain ``def`` so FastAPI runs it in a worker thread.
"""

from __future__ import annotations

import hashlib
import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.api.deps import DbSession
from app.core.config import settings
from app.schemas.project_assistant import (
    ProjectAnswerOut,
    ProjectAskIn,
    ProjectCitationOut,
    ProjectMetaOut,
)
from app.services.knowledge_limits import LLMGate, RateLimited, UserRateLimiter
from app.services.project_assistant import ProjectAssistantService

logger = logging.getLogger(__name__)

SUGGESTIONS = [
    "What is BrandBridge AI and what problem does it solve?",
    "How does the two-sided matching model work?",
    "What were the final test results of the matching model?",
    "How did you prevent data leakage?",
    "How does the RAG assistant avoid hallucinations?",
    "How is BrandBridge AI deployed on Azure, and what does it cost?",
    "What problems did the team face and how were they solved?",
    "Which tools and technologies were used?",
]
INTRO = ("Ask me anything about the BrandBridge AI capstone project — the data, the models, "
         "the results, the deployment or the problems we solved. Answers come from our "
         "final project report, with page references.")
LIMIT_MESSAGES = {
    "minute": "You're asking quickly. Wait a minute and try again.",
    "day": "You've reached today's question limit for this assistant. Try again tomorrow.",
}

_limiter = UserRateLimiter(settings.project_ip_per_minute, settings.project_ip_per_day)
_gate = LLMGate(settings.project_llm_concurrency, settings.project_daily_llm_limit)


def project_assistant_enabled() -> None:
    if not settings.project_assistant_enabled or not settings.project_doc_id_list:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not Found")


router = APIRouter(prefix="/project-assistant", tags=["project-assistant"],
                   dependencies=[Depends(project_assistant_enabled)])


def _client_key(request: Request) -> str:
    """The visitor's IP (Azure App Service puts it first in X-Forwarded-For, sometimes with
    a port), hashed: only used as an in-memory rate-limit key."""
    forwarded = request.headers.get("x-forwarded-for", "")
    ip = forwarded.split(",")[0].strip() if forwarded else ""
    if ip and ip.count(":") == 1:  # "1.2.3.4:5678" -> "1.2.3.4" (IPv6 has more colons)
        ip = ip.split(":")[0]
    ip = ip or (request.client.host if request.client else "unknown")
    return hashlib.sha256(ip.encode()).hexdigest()[:24]


def get_service(db: DbSession) -> ProjectAssistantService:
    from app.services.knowledge import default_encoder  # None on Azure: keyword-only

    return ProjectAssistantService(db, default_encoder(), llm_gate=_gate)


@router.get("/meta", response_model=ProjectMetaOut, summary="Intro and suggested questions")
def meta() -> ProjectMetaOut:
    return ProjectMetaOut(enabled=True, title="Ask about BrandBridge AI", intro=INTRO,
                          suggestions=SUGGESTIONS,
                          report_url=settings.project_report_url or None)


@router.post(
    "/ask",
    response_model=ProjectAnswerOut,
    summary="Ask a question about the BrandBridge AI project",
    responses={404: {"description": "Feature off"},
               429: {"description": "Too many questions; `detail` says when to try again"}},
)
def ask(request: Request, body: ProjectAskIn,
        service: Annotated[ProjectAssistantService, Depends(get_service)]) -> ProjectAnswerOut:
    try:
        _limiter.check(_client_key(request))
    except RateLimited as limited:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS,
                            LIMIT_MESSAGES[limited.window]) from limited
    result = service.answer(body.question)
    faq_title = settings.project_faq_title.lower()
    citations = [ProjectCitationOut(
        title=c["title"], section_title=c["section_title"], page_from=c["page_from"],
        page_to=c["page_to"], snippet=c["snippet"],
        source="faq" if c["title"].lower() == faq_title else "report") for c in result.citations]
    logger.info("project.ask status=%s fallback=%s total_ms=%s", result.status,
                result.fallback, result.latency_ms.get("total"))
    return ProjectAnswerOut(status=result.status, answer=result.answer,
                            fallback=result.fallback, language=result.language,
                            citations=citations, cache_hit=result.cache_hit,
                            latency_ms=int(result.latency_ms.get("total", 0)))
