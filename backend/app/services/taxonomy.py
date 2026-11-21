"""The taxonomy the server was deployed with, read from the seeded table."""

from sqlalchemy.orm import Session

from app.core import taxonomy
from app.repositories.taxonomy_repo import TaxonomyRepository
from app.schemas.taxonomy import TaxonomyOut, TaxonomyTermOut


class TaxonomyNotSeededError(Exception):
    """The taxonomy table holds no rows for the version this code was built with."""


class TaxonomyService:
    def __init__(self, db: Session):
        self.repo = TaxonomyRepository(db)

    def current(self) -> TaxonomyOut:
        version = taxonomy.version()
        rows = self.repo.terms(version)
        if not rows:
            raise TaxonomyNotSeededError(version)
        return TaxonomyOut(
            taxonomy_version=version,
            terms=[TaxonomyTermOut.model_validate(row) for row in rows],
        )
