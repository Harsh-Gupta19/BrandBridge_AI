"""Taxonomy API contract (read-only reference data). No ORM imports."""

from typing import Literal

from pydantic import BaseModel, ConfigDict

Kind = Literal[
    "category",
    "subcategory",
    "subject_tag",
    "editorial_format",
    "intent",
    "commercial_intent",
    "language",
]


class TaxonomyTermOut(BaseModel):
    model_config = ConfigDict(extra="forbid", from_attributes=True)
    kind: Kind
    term_id: str
    parent_id: str | None
    name: str
    definition: str | None
    iso_codes: list[str]
    selectable: bool
    sort_order: int


class TaxonomyOut(BaseModel):
    model_config = ConfigDict(extra="forbid")
    taxonomy_version: str
    terms: list[TaxonomyTermOut]
