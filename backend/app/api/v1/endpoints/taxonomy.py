"""Taxonomy route: GET /taxonomy (signed-in users; read-only reference data from the JSON file)."""

from fastapi import APIRouter

from app.api.deps import CurrentUser
from app.schemas.taxonomy import TaxonomyOut
from app.services.taxonomy import TaxonomyService

router = APIRouter(prefix="/taxonomy", tags=["taxonomy"])


@router.get("", response_model=TaxonomyOut, summary="Content taxonomy terms (ids, names, parents)")
def read_taxonomy(_user: CurrentUser) -> TaxonomyOut:
    return TaxonomyService().current()
