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


class LegacyCategoryOut(BaseModel):
    """An older stored category word and the term it now means (pickers show it as that term).
    ``needs_confirmation``: the word is ambiguous; the user picks one of ``options``."""

    model_config = ConfigDict(extra="forbid")
    legacy_value: str
    category_id: str | None
    subcategory_id: str | None
    needs_confirmation: bool
    options: list[str]
    # A word that may no longer be written (pets, sports): the terms to offer instead.
    write_options: list[str] = []


class TaxonomyOut(BaseModel):
    model_config = ConfigDict(extra="forbid")
    taxonomy_version: str
    terms: list[TaxonomyTermOut]
    legacy_categories: list[LegacyCategoryOut] = []
