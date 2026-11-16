"""Global search route (step 13).

GET /api/v1/search?q=...&types=creators,campaigns,brands,products&limit=5

Any signed-in account. Name matches first, then meaning matches from the stored vectors when
the encoder is installed; ``semantic`` in the answer says which. Read-only.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.deps import CurrentUser, DbSession
from app.schemas.search import SearchOut
from app.services.search import SearchError, SearchService

router = APIRouter(tags=["search"])


def get_service(db: DbSession) -> SearchService:
    return SearchService(db)


ServiceDep = Annotated[SearchService, Depends(get_service)]


@router.get("/search", response_model=SearchOut, summary="Search creators, campaigns, brands")
def search(
    user: CurrentUser,
    service: ServiceDep,
    q: Annotated[str, Query(min_length=1, max_length=200)],
    types: Annotated[str | None, Query(max_length=60)] = None,
    limit: Annotated[int, Query(ge=1, le=20)] = 5,
) -> SearchOut:
    kinds = [t.strip() for t in types.split(",") if t.strip()] if types else None
    try:
        return service.search(user, q, kinds=kinds, limit=limit)
    except SearchError as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from error
