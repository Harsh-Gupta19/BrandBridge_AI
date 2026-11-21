"""Taxonomy SQL only (reads the seeded taxonomy_terms copy)."""

import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.models.taxonomy import TaxonomyTerm


class TaxonomyRepository:
    def __init__(self, db: Session):
        self.db = db

    def versions(self) -> list[str]:
        return list(self.db.scalars(sa.select(TaxonomyTerm.taxonomy_version).distinct()))

    def terms(self, version: str) -> list[TaxonomyTerm]:
        return list(
            self.db.scalars(
                sa.select(TaxonomyTerm)
                .where(TaxonomyTerm.taxonomy_version == version)
                .order_by(TaxonomyTerm.kind, TaxonomyTerm.sort_order)
            )
        )
