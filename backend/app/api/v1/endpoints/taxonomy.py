"""Taxonomy route: GET /taxonomy (signed-in users; read-only reference data)."""

from fastapi import APIRouter, HTTPException, status

from app.api.deps import CurrentUser, DbSession
from app.schemas.taxonomy import TaxonomyOut
from app.services.taxonomy import TaxonomyNotSeededError, TaxonomyService

router = APIRouter(prefix="/taxonomy", tags=["taxonomy"])


@router.get("", response_model=TaxonomyOut, summary="Content taxonomy terms (ids, names, parents)")
def read_taxonomy(_user: CurrentUser, db: DbSession) -> TaxonomyOut:
    try:
        return TaxonomyService(db).current()
    except TaxonomyNotSeededError as error:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "The content taxonomy is not available yet."
        ) from error
