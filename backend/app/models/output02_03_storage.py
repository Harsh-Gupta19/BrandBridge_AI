"""Output02 (commercial intent) and Output03 (language) history; labels are taxonomy ids."""

from datetime import datetime
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base
from app.models.output01_storage import (
    ContentModelVersion,
    _Revision,
    created,
    item_fk,
    js,
    text_array,
    uid,
    version_fk,
)

COMMERCIAL_TABLE = "content_item_commercial_predictions"
LANGUAGE_TABLE = "content_item_language_predictions"


class PredictionColumns(_Revision):
    id: Mapped[UUID] = uid()
    content_item_id: Mapped[UUID] = item_fk()
    model_version_id: Mapped[UUID] = version_fk()
    input_sha256: Mapped[bytes] = mapped_column(sa.LargeBinary, nullable=False)
    input_index: Mapped[int] = mapped_column(sa.Integer, nullable=False)
    status: Mapped[str] = mapped_column(sa.String(10), nullable=False)
    error_code: Mapped[str | None] = mapped_column(sa.String(80))
    needs_review: Mapped[bool] = mapped_column(sa.Boolean, nullable=False)
    score: Mapped[float | None] = mapped_column(sa.Float)
    evidence: Mapped[dict] = js("{}")
    predicted_at: Mapped[datetime] = created()


def constraints(prefix):
    return (
        sa.UniqueConstraint(
            "content_item_id", "model_version_id", "input_sha256", name="uq_" + prefix + "_revision"
        ),
        sa.CheckConstraint("status IN ('completed','gated','failed')", name="ck_" + prefix + "_status"),
        sa.CheckConstraint("length(input_sha256) = 32", name="ck_" + prefix + "_hash"),
        sa.Index("ix_" + prefix + "_item", "content_item_id"),
        sa.Index("ix_" + prefix + "_model_status", "model_version_id", "status"),
    )


class CommercialIntentPrediction(PredictionColumns, Base):
    __tablename__ = COMMERCIAL_TABLE
    commercial_intent_id: Mapped[str | None] = mapped_column(sa.String(32))
    confidence_band: Mapped[str | None] = mapped_column(sa.String(8))
    decided_by: Mapped[str | None] = mapped_column(sa.String(16))
    rule_name: Mapped[str | None] = mapped_column(sa.String(80))
    sponsored_candidate: Mapped[str | None] = mapped_column(sa.String(12))
    dependency_prediction_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), sa.ForeignKey("content_item_predictions.id", ondelete="RESTRICT")
    )
    model: Mapped[ContentModelVersion] = relationship(lazy="joined", innerjoin=True)
    __table_args__ = constraints("ccp") + (
        sa.CheckConstraint(
            "commercial_intent_id IS NULL OR commercial_intent_id IN ('brand_sponsored','affiliate_marketplace','self_promotion','organic')",
            name="ck_ccp_class",
        ),
    )

    @property
    def commercial_intent(self):
        return self.commercial_intent_id


class LanguagePredictionRecord(PredictionColumns, Base):
    __tablename__ = LANGUAGE_TABLE
    language_group_id: Mapped[str | None] = mapped_column(sa.String(64))
    script: Mapped[str | None] = mapped_column(sa.String(16))
    iso_codes: Mapped[list[str]] = text_array()
    label_source: Mapped[str | None] = mapped_column(sa.String(8))
    rule_name: Mapped[str | None] = mapped_column(sa.String(80))
    model: Mapped[ContentModelVersion] = relationship(lazy="joined", innerjoin=True)
    __table_args__ = constraints("clp") + (
        sa.CheckConstraint(
            "language_group_id IS NULL OR language_group_id IN ('english','hinglish','hindi','other_indian_languages_and_dialects','unclear')",
            name="ck_clp_group",
        ),
    )

    @property
    def language_group(self):
        return self.language_group_id

    @property
    def iso_languages(self):
        return list(self.iso_codes)
