"""Deployed copy of the taxonomy JSON (seeded by migration); server-only reference data."""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


class TaxonomyTerm(Base):
    __tablename__ = "taxonomy_terms"
    taxonomy_version: Mapped[str] = mapped_column(sa.String(16), primary_key=True)
    kind: Mapped[str] = mapped_column(sa.String(24), primary_key=True)
    term_id: Mapped[str] = mapped_column(sa.String(80), primary_key=True)
    parent_kind: Mapped[str | None] = mapped_column(sa.String(24))
    parent_id: Mapped[str | None] = mapped_column(sa.String(80))
    name: Mapped[str] = mapped_column(sa.String(160), nullable=False)
    definition: Mapped[str | None] = mapped_column(sa.Text)
    iso_codes: Mapped[list[str]] = mapped_column(
        ARRAY(sa.Text), nullable=False, server_default=sa.text("'{}'")
    )
    selectable: Mapped[bool] = mapped_column(
        sa.Boolean, nullable=False, server_default=sa.text("true")
    )
    sort_order: Mapped[int] = mapped_column(sa.SmallInteger, nullable=False)
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["taxonomy_version", "parent_kind", "parent_id"],
            ["taxonomy_terms.taxonomy_version", "taxonomy_terms.kind", "taxonomy_terms.term_id"],
            name="fk_taxonomy_parent",
        ),
        sa.CheckConstraint(
            "kind IN ('category','subcategory','subject_tag','editorial_format','intent','commercial_intent','language')",
            name="ck_taxonomy_kind",
        ),
        sa.Index("ix_taxonomy_kind_term", "kind", "term_id"),
    )
