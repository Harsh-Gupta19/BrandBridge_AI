"""Documents and knowledge (RAG, F11).

POST /api/v1/documents/{document_id}/ingest          chunk and embed one uploaded PDF (owner)
GET  /api/v1/brands/me/documents                     my documents with their chunk counts
POST /api/v1/knowledge/query                         ask a question over one brand's documents
     body {owner_type: "BRAND", owner_id, question, campaign_id?}
     a brand asks about its own; a creator about a brand whose campaign is in their feed

Answers are ANSWER (provider text citing [n]), FALLBACK (the quoted passages) or REFUSED
(nothing close enough). Every question is logged in ai_execution_logs.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.api.deps import CurrentUser, DbSession, require_role
from app.models.enums import UserRole
from app.models.user import User
from app.repositories.brand_repo import BRAND_OWNER, BrandRepository
from app.services.knowledge import KnowledgeError, KnowledgeForbiddenError, KnowledgeService

router = APIRouter(tags=["knowledge"])

Brand = Annotated[User, Depends(require_role(UserRole.BRAND))]


class KnowledgeQuery(BaseModel):
    owner_type: str = Field(default="BRAND", max_length=12)
    owner_id: UUID
    question: str = Field(min_length=3, max_length=500)
    campaign_id: UUID | None = None


class KnowledgeAnswerOut(BaseModel):
    question: str
    status: str
    text: str
    sources: list[dict[str, Any]]
    best_similarity: float | None
    provider: str | None
    model: str | None
    prompt_version: str


class IngestOut(BaseModel):
    document_id: UUID
    status: str
    pages: int
    chunks: int
    error: str | None


class DocumentOut(BaseModel):
    id: UUID
    filename: str
    document_type: str
    page_count: int | None
    ingest_status: str
    sections: int
    created_at: datetime


def get_knowledge_service(db: DbSession) -> KnowledgeService:
    return KnowledgeService(db)


KnowledgeDep = Annotated[KnowledgeService, Depends(get_knowledge_service)]


def _translate(error: Exception) -> HTTPException:
    if isinstance(error, KnowledgeForbiddenError):
        return HTTPException(status.HTTP_403_FORBIDDEN, str(error))
    if isinstance(error, KnowledgeError):
        code = (
            status.HTTP_404_NOT_FOUND
            if "not found" in str(error).lower()
            else status.HTTP_409_CONFLICT
        )
        return HTTPException(code, str(error))
    raise error


@router.post(
    "/documents/{document_id}/ingest",
    response_model=IngestOut,
    summary="Chunk and embed an uploaded PDF (the owning brand)",
)
def ingest_document(
    document_id: UUID, user: Brand, db: DbSession, service: KnowledgeDep
) -> IngestOut:
    brand = BrandRepository(db).get_by_user(user.id)
    document = service._docs.get_document(document_id)  # noqa: SLF001 - ownership check
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found.")
    if brand is None or document.owner_type != BRAND_OWNER or document.owner_id != brand.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This is not your document.")
    try:
        report = service.ingest(document_id)
    except Exception as error:
        if "sentence-transformers" in str(error) or "encoder" in str(error).lower():
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "Ingestion needs the ML stack; run scripts/ingest_documents.py or use the ML container.",
            ) from error
        raise _translate(error) from error
    return IngestOut(**report.__dict__)


@router.get(
    "/brands/me/documents",
    response_model=list[DocumentOut],
    summary="My documents and their chunk counts",
)
def my_documents(user: Brand, db: DbSession, service: KnowledgeDep) -> list[DocumentOut]:
    brand = BrandRepository(db).get_by_user(user.id)
    if brand is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Create your brand profile first.")
    return [DocumentOut(**d) for d in service.documents(BRAND_OWNER, brand.id)]


@router.post(
    "/knowledge/query",
    response_model=KnowledgeAnswerOut,
    summary="Ask a question over one brand's documents",
    responses={
        403: {"description": "No access to these documents"},
        409: {"description": "Bad question"},
    },
)
def knowledge_query(
    body: KnowledgeQuery, user: CurrentUser, service: KnowledgeDep
) -> KnowledgeAnswerOut:
    try:
        answer = service.query(
            user,
            owner_type=body.owner_type,
            owner_id=body.owner_id,
            question=body.question,
            campaign_id=body.campaign_id,
        )
    except Exception as error:
        raise _translate(error) from error
    return KnowledgeAnswerOut(**answer.__dict__)
