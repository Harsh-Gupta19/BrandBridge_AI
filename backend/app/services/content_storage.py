"""The one write path for model outputs and human corrections (used by Mohit's worker).

Each record_* call keeps exactly one current row per key and turns the previous one into
history (is_current = false) in the same transaction. A repeat with the same input_hash and
model is a no-op, so a crashed or repeated run can simply be run again (the work queue is the
query ContentIntelligenceRepository.items_without_prediction). Labels are checked against the
taxonomy before anything is written; nothing is ever written to creator_content_items.
The caller (worker / service) owns the commit.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any
from uuid import UUID

import numpy as np
from sqlalchemy.orm import Session

from app.models.content_intelligence import (
    ContentItemEmbedding,
    ContentItemHumanLabel,
    ContentItemPrediction,
)
from app.repositories.content_intelligence_repo import ContentIntelligenceRepository

# kind -> allowed ids; wire Mohit's taxonomy loader here: lambda kind: set(taxonomy.ids(kind)).
TaxonomyIds = Callable[[str], set[str]]

LABEL_KIND = {"OUTPUT01": "category", "COMMERCIAL_INTENT": "commercial_intent",
              "LANGUAGE": "language"}
FIELD_KIND = {"CATEGORY": "category", "SUBCATEGORY": "subcategory",
              "SUBJECT_TAGS": "subject_tag", "EDITORIAL_FORMAT": "editorial_format",
              "INTENT": "intent", "COMMERCIAL_INTENT": "commercial_intent",
              "LANGUAGE_GROUP": "language"}


class TaxonomyError(ValueError):
    pass


@dataclass(frozen=True)
class PredictionIn:
    content_item_id: UUID
    creator_id: UUID
    model_version_id: UUID
    output_type: str
    status: str
    input_hash: str | None
    label: str | None = None
    label_score: float | None = None
    sublabel: str | None = None
    result: dict[str, Any] = field(default_factory=dict)
    taxonomy_version: str | None = None
    decided_by: str = "MODEL"
    rule_name: str | None = None
    error_code: str | None = None
    dependency_prediction_id: UUID | None = None


class ContentStorageService:
    def __init__(self, db: Session, taxonomy_ids: TaxonomyIds | None = None) -> None:
        self.db = db
        self.repo = ContentIntelligenceRepository(db)
        self.taxonomy_ids = taxonomy_ids

    # ---- validation -------------------------------------------------------------------------

    def _check(self, kind: str, values: Iterable[str | None]) -> None:
        if self.taxonomy_ids is None:
            return
        allowed = self.taxonomy_ids(kind)
        bad = sorted({v for v in values if v and v not in allowed})
        if bad:
            raise TaxonomyError(f"Unknown {kind} id(s): {', '.join(bad)}")

    def _check_prediction(self, p: PredictionIn) -> None:
        if p.status != "COMPLETED" and not (p.output_type == "OUTPUT01" and p.status == "GATED"):
            return
        self._check(LABEL_KIND[p.output_type], [p.label])
        if p.output_type == "OUTPUT01" and p.status == "COMPLETED":
            self._check("subcategory", [p.sublabel])
            self._check("subject_tag", [t.get("id") for t in p.result.get("subject_tags", [])])
            self._check("editorial_format",
                        [t.get("id") for t in p.result.get("editorial_formats", [])])
            intent = p.result.get("intent")
            self._check("intent", [intent.get("id") if isinstance(intent, dict) else intent])

    # ---- writes -----------------------------------------------------------------------------

    def record_prediction(self, p: PredictionIn) -> tuple[ContentItemPrediction, bool]:
        """Returns (the current row, whether a new row was written)."""
        self._check_prediction(p)
        old = self.repo.current_prediction(p.content_item_id, p.output_type, p.model_version_id)
        if old is not None and old.input_hash == p.input_hash and old.status != "FAILED":
            return old, False
        if old is not None:
            self.repo.retire(old)
        row = self.repo.add(ContentItemPrediction(
            content_item_id=p.content_item_id, creator_id=p.creator_id,
            model_version_id=p.model_version_id, output_type=p.output_type,
            taxonomy_version=p.taxonomy_version, input_hash=p.input_hash, status=p.status,
            label=p.label,
            label_score=(Decimal(str(round(p.label_score, 4)))
                         if p.label_score is not None else None),
            sublabel=p.sublabel, result=p.result, decided_by=p.decided_by,
            rule_name=p.rule_name, error_code=p.error_code,
            dependency_prediction_id=p.dependency_prediction_id, is_current=True,
        ))
        return row, True

    def record_embedding(
        self, *, content_item_id: UUID, creator_id: UUID, model_version_id: UUID, role: str,
        input_hash: str, vector: np.ndarray,
    ) -> bool:
        if vector.shape != (384,) or not np.isfinite(vector).all():
            raise ValueError("Expected a finite 384-dimensional vector.")
        old = self.repo.current_embedding(content_item_id, model_version_id, role)
        if old is not None and old.input_hash == input_hash:
            return False
        if old is not None:
            self.repo.retire(old)
        self.repo.add(ContentItemEmbedding(
            content_item_id=content_item_id, creator_id=creator_id,
            model_version_id=model_version_id, embedding_role=role, input_hash=input_hash,
            embedding=vector.astype(np.float32).tolist(), is_current=True,
        ))
        return True

    def record_label(
        self, *, content_item_id: UUID, creator_id: UUID, field: str, value: Any,
        input_hash: str, source: str, labelled_by: UUID | None,
        prediction_id: UUID | None = None, taxonomy_version: str | None = None,
        note: str | None = None,
    ) -> ContentItemHumanLabel:
        kind = FIELD_KIND.get(field)
        if kind:
            self._check(kind, value if isinstance(value, list) else [value])
        old = self.repo.current_label(content_item_id, field, input_hash)
        if old is not None:
            self.repo.retire(old)
        return self.repo.add(ContentItemHumanLabel(
            content_item_id=content_item_id, creator_id=creator_id, field=field, value=value,
            input_hash=input_hash, source=source, labelled_by=labelled_by,
            prediction_id=prediction_id, taxonomy_version=taxonomy_version, note=note,
            is_current=True,
        ))
