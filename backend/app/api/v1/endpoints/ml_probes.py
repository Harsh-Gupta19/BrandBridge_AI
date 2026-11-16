"""Dev-only ML probes. Off unless ENABLE_ML_PROBES=true (the ML container sets it)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status

from app.api.deps import CurrentUser, DbSession
from app.core.config import settings
from app.schemas.ml_probe import (
    CategoryProbeRequest,
    CategoryProbeResponse,
    CategoryScore,
    NeighbourCreator,
)
from app.services.category_probe import (
    CategoryProbeInputError,
    CategoryProbeService,
    CategoryProbeUnavailable,
)

router = APIRouter(prefix="/ml", tags=["ml-probes"])


def get_category_probe_service(db: DbSession) -> CategoryProbeService:
    return CategoryProbeService(db)


ProbeService = Annotated[CategoryProbeService, Depends(get_category_probe_service)]


@router.post("/category-probe", response_model=CategoryProbeResponse)
def category_probe(
    body: CategoryProbeRequest, _user: CurrentUser, service: ProbeService
) -> CategoryProbeResponse:
    if not settings.enable_ml_probes:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    try:
        result = service.probe(body.text, neighbours=body.neighbours)
    except CategoryProbeInputError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except CategoryProbeUnavailable as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)
        ) from exc
    return CategoryProbeResponse(
        embedded_text=result.embedded_text,
        index_size=result.index_size,
        by_centroid=[CategoryScore(category=c, score=s) for c, s in result.by_centroid],
        by_vote=[CategoryScore(category=c, score=s) for c, s in result.by_vote],
        neighbours=[
            NeighbourCreator(
                creator_id=n.creator_id,
                display_name=n.display_name,
                categories=n.categories,
                similarity=n.similarity,
            )
            for n in result.neighbours
        ],
    )
