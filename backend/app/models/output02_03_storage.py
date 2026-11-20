"""Additive immutable shadow prediction tables; source columns are never replaced."""

from datetime import datetime
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.models.output01_storage import created, item_fk, js, uid, version_fk

COMMERCIAL_TABLE = "content_item_commercial_intent_predictions"
LANGUAGE_TABLE = "content_item_language_predictions"


class PredictionColumns:
    id: Mapped[UUID] = uid()
    content_item_id: Mapped[UUID] = item_fk()
    model_version: Mapped[str] = version_fk()
    input_hash: Mapped[str] = mapped_column(sa.String(64), nullable=False)
    input_index: Mapped[int] = mapped_column(sa.Integer, nullable=False)
    status: Mapped[str] = mapped_column(sa.String(16), nullable=False)
    score: Mapped[float | None] = mapped_column(sa.Float)
    needs_review: Mapped[bool] = mapped_column(sa.Boolean, nullable=False)
    error_code: Mapped[str | None] = mapped_column(sa.String(80))
    taxonomy_version: Mapped[str] = mapped_column(sa.String(32), nullable=False)
    preprocessing_version: Mapped[str] = mapped_column(sa.String(80), nullable=False)
    output_schema_version: Mapped[str] = mapped_column(sa.String(80), nullable=False)
    payload: Mapped[dict[str, Any]] = js("{}")
    predicted_at: Mapped[datetime] = created()


def constraints(prefix):
    return (
        sa.UniqueConstraint(
            "content_item_id", "model_version", "input_hash", name="uq_" + prefix + "_revision"
        ),
        sa.CheckConstraint("input_hash ~ '^[0-9a-f]{64}$'", name="ck_" + prefix + "_hash"),
        sa.CheckConstraint(
            "input_index>=0 AND (score IS NULL OR score BETWEEN 0 AND 1)",
            name="ck_" + prefix + "_score",
        ),
        sa.CheckConstraint(
            "status IN ('completed','gated','failed')", name="ck_" + prefix + "_status"
        ),
        sa.Index("ix_" + prefix + "_version_status", "model_version", "status"),
        sa.Index("ix_" + prefix + "_item", "content_item_id"),
    )


class CommercialIntentPrediction(PredictionColumns, Base):
    __tablename__ = COMMERCIAL_TABLE
    commercial_intent: Mapped[str | None] = mapped_column(sa.String(32))
    confidence_band: Mapped[str | None] = mapped_column(sa.String(8))
    decided_by: Mapped[str | None] = mapped_column(sa.String(16))
    rule_name: Mapped[str | None] = mapped_column(sa.String(80))
    organic_or_sponsored_candidate: Mapped[str | None] = mapped_column(sa.String(12))
    dependency_prediction_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), sa.ForeignKey("content_item_predictions.id", ondelete="RESTRICT")
    )
    dependency_embedding_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), sa.ForeignKey("content_item_embeddings.id", ondelete="RESTRICT")
    )
    __table_args__ = constraints("ci_prediction") + (
        sa.CheckConstraint(
            "commercial_intent IS NULL OR commercial_intent IN ('Brand-sponsored','Affiliate-marketplace','Self-promotion','Organic')",
            name="ck_ci_class",
        ),
        sa.CheckConstraint(
            "confidence_band IS NULL OR confidence_band IN ('high','medium','low')",
            name="ck_ci_band",
        ),
        sa.CheckConstraint(
            "decided_by IS NULL OR decided_by IN ('RULE','MODEL','GATE_DEFAULT')",
            name="ck_ci_decider",
        ),
        sa.CheckConstraint(
            "(status='failed' AND error_code IS NOT NULL AND commercial_intent IS NULL AND score IS NULL AND confidence_band IS NULL AND decided_by IS NULL AND organic_or_sponsored_candidate IS NULL) OR (status IN ('completed','gated') AND error_code IS NULL AND commercial_intent IS NOT NULL AND confidence_band IS NOT NULL AND decided_by IS NOT NULL AND dependency_prediction_id IS NOT NULL AND organic_or_sponsored_candidate IS NOT NULL)",
            name="ck_ci_state",
        ),
        sa.CheckConstraint(
            "status='failed' OR organic_or_sponsored_candidate = CASE WHEN commercial_intent='Organic' THEN 'ORGANIC' WHEN commercial_intent IN ('Brand-sponsored','Affiliate-marketplace') AND confidence_band='high' THEN 'SPONSORED' ELSE 'UNKNOWN' END",
            name="ck_ci_mapping",
        ),
        sa.CheckConstraint(
            "decided_by IS DISTINCT FROM 'MODEL' OR (score IS NOT NULL AND dependency_embedding_id IS NOT NULL)",
            name="ck_ci_model_dependency",
        ),
        sa.CheckConstraint(
            "decided_by IS NULL OR decided_by='MODEL' OR score IS NULL", name="ck_ci_rule_score"
        ),
        sa.CheckConstraint(
            "(status='gated') = (decided_by IS NOT DISTINCT FROM 'GATE_DEFAULT')",
            name="ck_ci_gate_status",
        ),
        sa.CheckConstraint(
            "status<>'gated' OR (commercial_intent='Organic' AND confidence_band='low' AND needs_review)",
            name="ck_ci_gate_mapping",
        ),
    )


class LanguagePredictionRecord(PredictionColumns, Base):
    __tablename__ = LANGUAGE_TABLE
    language_group: Mapped[str | None] = mapped_column(sa.String(64))
    script: Mapped[str | None] = mapped_column(sa.String(16))
    iso_languages: Mapped[list[str]] = js("[]")
    label_source: Mapped[str | None] = mapped_column(sa.String(8))
    rule_name: Mapped[str | None] = mapped_column(sa.String(80))
    __table_args__ = constraints("language_prediction") + (
        sa.CheckConstraint(
            "language_group IS NULL OR language_group IN ('English','Hinglish','Hindi','Other Indian languages & dialects','Unclear')",
            name="ck_language_group",
        ),
        sa.CheckConstraint(
            "script IS NULL OR script IN ('Latin','Devanagari','Mixed','Other Indic','None')",
            name="ck_language_script",
        ),
        sa.CheckConstraint("jsonb_typeof(iso_languages)='array'", name="ck_language_iso_array"),
        sa.CheckConstraint(
            "label_source IS NULL OR label_source IN ('RULE','MODEL')", name="ck_language_source"
        ),
        sa.CheckConstraint(
            "(status='failed' AND error_code IS NOT NULL AND language_group IS NULL AND script IS NULL AND label_source IS NULL AND score IS NULL AND iso_languages='[]'::jsonb) OR (status IN ('completed','gated') AND error_code IS NULL AND language_group IS NOT NULL AND script IS NOT NULL AND label_source IS NOT NULL)",
            name="ck_language_state",
        ),
        sa.CheckConstraint(
            "label_source IS DISTINCT FROM 'RULE' OR score IS NULL", name="ck_language_rule_score"
        ),
        sa.CheckConstraint(
            "status<>'gated' OR (language_group='Unclear' AND label_source='RULE' AND score IS NULL)",
            name="ck_language_gate",
        ),
    )
