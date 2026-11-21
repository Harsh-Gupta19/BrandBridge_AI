"""Output01 review loop: export a review sample to CSV, import a reviewer's corrections.

Adapted from Mohit's scripts/output01_review.py (feature/mohit-work-2026-11-12) to 0015:

* the sample is the query ContentIntelligenceRepository.review_sample (low-confidence current
  Output01 rows that nobody has labelled), not a review-queue table;
* each CSV row carries the caption revision the reviewer saw (input_hash); a row whose post has
  been edited since then is refused, never applied to the new caption;
* corrections are written with ContentStorageService.record_label(source="REVIEWER"), checked
  against the taxonomy; model outputs are never copied into human labels.

Captions are private: exports go only under .local/review/ (git-ignored), never overwrite a file,
and cells that a spreadsheet would run as a formula are prefixed with an apostrophe.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.core import taxonomy
from app.core.output01_inputs import source_input_hash
from app.models.content_intelligence import ContentItemPrediction
from app.models.creator_content_item import CreatorContentItem
from app.models.user import User
from app.repositories.content_intelligence_repo import ContentIntelligenceRepository
from app.services.content_storage import ContentStorageService, TaxonomyError

REVIEW_ROOT = Path(__file__).resolve().parents[3] / ".local" / "review"
# CSV column -> human-label field; list fields take a JSON list or ';'-separated ids.
CORRECTIONS = {
    "correction_category": ("CATEGORY", False),
    "correction_subcategory": ("SUBCATEGORY", False),
    "correction_subject_tags": ("SUBJECT_TAGS", True),
    "correction_editorial_formats": ("EDITORIAL_FORMAT", True),
    "correction_intent": ("INTENT", False),
}
FIELDS = ["prediction_id", "content_item_id", "creator_id", "input_hash", "caption", "status",
          "category", "category_score", "subcategory", "subject_tags", "editorial_formats",
          "intent", *CORRECTIONS, "note"]


class ReviewError(ValueError):
    pass


def safe_cell(value: Any) -> str:
    text = "" if value is None else str(value)
    return "'" + text if text.lstrip().startswith(("=", "+", "-", "@")) else text


def _ids(value: Any) -> list[str]:
    return [v["id"] for v in value or [] if isinstance(v, dict) and v.get("id")]


def _parse(value: str, many: bool) -> Any:
    value = value.strip()
    if not many:
        return value
    if value.startswith("["):
        parsed = json.loads(value)
        if not isinstance(parsed, list) or not all(isinstance(v, str) for v in parsed):
            raise ReviewError("expected a JSON list of ids")
        return parsed
    return [v.strip() for v in value.split(";") if v.strip()]


class ContentReviewService:
    def __init__(self, db: Session, *, root: Path = REVIEW_ROOT) -> None:
        self.db = db
        self.root = root
        self.repo = ContentIntelligenceRepository(db)
        self.storage = ContentStorageService(db, taxonomy_ids=lambda kind: set(taxonomy.ids(kind)))

    def _target(self, path: Path) -> Path:
        path = Path(path).resolve()
        if not path.is_relative_to(self.root.resolve()):
            raise ReviewError(f"Review files must stay under {self.root} (private captions).")
        return path

    def export(self, model_version_id: UUID, path: Path, *, below: float = 0.6,
               limit: int = 100) -> dict[str, int]:
        target = self._target(path)
        if target.exists():
            raise ReviewError("Review exports never overwrite a file; choose a new name.")
        target.parent.mkdir(parents=True, exist_ok=True)
        written = skipped = 0
        with target.open("x", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=FIELDS)
            writer.writeheader()
            for p in self.repo.review_sample(model_version_id, "OUTPUT01", below=below,
                                             limit=limit):
                item = self.db.get(CreatorContentItem, p.content_item_id)
                if item is None or source_input_hash(item.caption, item.metrics_json) != (
                        p.input_hash):
                    skipped += 1  # caption edited since the prediction: rerun the worker first
                    continue
                result = p.result or {}
                intent = result.get("intent")
                writer.writerow({
                    "prediction_id": str(p.id), "content_item_id": str(p.content_item_id),
                    "creator_id": str(p.creator_id), "input_hash": p.input_hash,
                    "caption": safe_cell(item.caption), "status": p.status,
                    "category": p.label,
                    "category_score": float(p.label_score) if p.label_score is not None else "",
                    "subcategory": p.sublabel or "",
                    "subject_tags": json.dumps(_ids(result.get("subject_tags"))),
                    "editorial_formats": json.dumps(_ids(result.get("editorial_formats"))),
                    "intent": intent.get("id") if isinstance(intent, dict) else "",
                    **dict.fromkeys(CORRECTIONS, ""), "note": "",
                })
                written += 1
        return {"rows": written, "skipped_edited_captions": skipped}

    def import_corrections(self, path: Path, reviewer_id: UUID) -> dict[str, Any]:
        if self.db.get(User, reviewer_id) is None:
            raise ReviewError("Unknown reviewer user id.")
        with self._target(path).open(newline="", encoding="utf-8") as handle:
            rows = list(csv.DictReader(handle))
        labels, refused = 0, []
        for number, row in enumerate(rows, start=2):  # line 1 is the header
            try:
                labels += self._apply(row, reviewer_id)
            except (ReviewError, TaxonomyError, ValueError) as error:
                refused.append({"line": number, "prediction_id": row.get("prediction_id"),
                                "reason": str(error)})
        self.db.commit()
        return {"rows": len(rows), "labels_written": labels, "refused": refused}

    def _apply(self, row: dict[str, str], reviewer_id: UUID) -> int:
        prediction = self.db.get(ContentItemPrediction, UUID(row["prediction_id"]))
        if prediction is None or str(prediction.content_item_id) != row["content_item_id"] or (
                prediction.input_hash != row["input_hash"]):
            raise ReviewError("prediction does not match this row")
        item = self.db.get(CreatorContentItem, prediction.content_item_id)
        if item is None or source_input_hash(item.caption, item.metrics_json) != (
                row["input_hash"]):
            raise ReviewError("caption changed since export; export the current revision again")
        corrections = [(field, _parse(row[column], many))
                       for column, (field, many) in CORRECTIONS.items()
                       if (row.get(column) or "").strip()]
        note = (row.get("note") or "").strip()[:300] or None
        with self.db.begin_nested():  # a row is applied completely or not at all
            for field, value in corrections:
                self.storage.record_label(
                    content_item_id=prediction.content_item_id, creator_id=prediction.creator_id,
                    field=field, value=value, input_hash=row["input_hash"], source="REVIEWER",
                    labelled_by=reviewer_id, prediction_id=prediction.id,
                    taxonomy_version=taxonomy.version(), note=note)
        return len(corrections)
