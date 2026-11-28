"""The content taxonomy this server was built with, served from the JSON file (no table)."""

from app.core import taxonomy
from app.core.taxonomy import normalise
from app.schemas.taxonomy import LegacyCategoryOut, TaxonomyOut, TaxonomyTermOut


class TaxonomyService:
    def current(self) -> TaxonomyOut:
        return TaxonomyOut(
            taxonomy_version=taxonomy.version(),
            terms=[TaxonomyTermOut.model_validate(row) for row in taxonomy.term_rows()],
            legacy_categories=[LegacyCategoryOut(**row) for row in normalise.legacy_rows()],
        )
