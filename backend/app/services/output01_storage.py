"""Explicit Output01 storage transactions; no routes, workers, fitting or inference."""

import hashlib
import json
from collections import Counter
from contextlib import contextmanager
from pathlib import Path
from uuid import UUID

from app.core.output01_privacy import brand_hidden
from app.ml.inference.output01_ac_assets import selection_lock
from app.repositories.output01_storage_repo import Output01StorageRepository
from app.schemas.output01_storage import (
    CreatorAnalysisBrand,
    CreatorAnalysisInternal,
    EffectiveLabel,
    HumanLabelCreate,
    ModelRegistration,
    PersistBatchResult,
    PredictionStorageItem,
)


def preprocessed_input_hash(model_text: str) -> str:
    """Caller must provide exact pre-tokenization text, not raw caption; no DB text storage."""
    if not isinstance(model_text, str) or not model_text.startswith("query: "):
        raise ValueError("Exact preprocessed model_text required")
    return hashlib.sha256(model_text.encode("utf-8")).hexdigest()


def sampled_for_review(item_id, model_version, seed):
    # Exact deterministic5% probability via a uniform64bit hash bucket; no global RNG.
    key = json.dumps([str(seed), str(item_id), model_version], separators=(",", ":"))
    return int.from_bytes(hashlib.sha256(key.encode()).digest()[:8], "big") * 100 < 5 * (1 << 64)


def ac_candidate_registration(storage_uri: str) -> ModelRegistration:
    lock = selection_lock()
    version = (
        lock["release"]
        + "/"
        + lock["workflow"]
        + "/"
        + lock["bundle_id"]
        + "@sha256:"
        + lock["bundle_manifest_sha256"]
    )
    return ModelRegistration(
        model_version=version,
        taxonomy_version="v1.0",
        preprocessing_version=lock["preprocessing_version"],
        output_schema_version="output01_ac_runtime_v1",
        encoder_id="intfloat/multilingual-e5-small",
        encoder_revision=lock["encoder_revision"],
        manifest_hash=lock["bundle_manifest_sha256"],
        storage_uri=storage_uri,
        unavailable_tag_ids=lock["suppressed_tags"],
        metrics_json={
            "population": "public_observable_reference",
            "reference": "proxy; not independently reviewed gold",
            "category_macro_f1": 0.7520594130531816,
            "subcategory_macro_f1": 0.4188129664460922,
            "subject_tags_micro_f1": 0.550439367311072,
            "editorial_format_macro_f1": 0.3775048245888503,
            "intent_macro_f1": 0.6079052435341191,
            "mean_primary_f1": 0.5413443629866631,
            "test_evaluated": False,
            "selection_optimism": True,
        },
    )


class Output01StorageService:
    def __init__(self, db):
        self.db = db
        self.repo = Output01StorageRepository(db)

    @contextmanager
    def transaction(self):
        try:
            yield
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise

    def register_model(self, request: ModelRegistration):
        with self.transaction():
            existing = self.repo.model(request.model_version)
            if existing is not None:
                if any(getattr(existing, k) != v for k, v in request.model_dump().items()):
                    raise ValueError(
                        "Model identity already registered with different immutable metadata"
                    )
                return False
            return self.repo.add_model(request.model_dump()) is not None

    def activate_model(self, model_version):
        with self.transaction():
            row = self.repo.model(model_version)
            if row is None:
                raise ValueError("Unknown model version")
            self.repo.lock_task(row.task)
            if row.status == "active":
                return
            self.repo.retire_active(row.task)
            self.repo.activate(model_version)

    def persist_batch(
        self, model_version: str, items: list[PredictionStorageItem]
    ) -> PersistBatchResult:
        # Validate all rows before any insert. FK failures also roll back the entire batch.
        items = [PredictionStorageItem.model_validate(i) for i in items]
        inserted = []
        skipped = []
        embeddings = 0
        with self.transaction():
            model = self.repo.model(model_version)
            if model is None:
                raise ValueError("Register model explicitly before persistence")
            for item in items:
                row = item.prediction
                if (
                    row.model_version,
                    row.taxonomy_version,
                    row.preprocessing_version,
                    row.output_schema_version,
                ) != (
                    model.model_version,
                    model.taxonomy_version,
                    model.preprocessing_version,
                    model.output_schema_version,
                ):
                    raise ValueError("Prediction/model version contract mismatch")
                if set(row.unavailable_tags) != set(model.unavailable_tag_ids):
                    raise ValueError("Suppressed-tag metadata mismatch")
                values = {
                    "content_item_id": UUID(row.content_item_id),
                    "model_version": model_version,
                    "input_index": row.input_index,
                    "status": row.status,
                    "error_code": row.error_code,
                    "gate_reason": row.gate_reason,
                    "head_execution_status": row.head_execution_status,
                    "category_id": row.category.id if row.category else None,
                    "category_score": row.category.score if row.category else None,
                    "category_top3": [{"id": v.id, "score": v.score} for v in row.category_top3],
                    "subcategory_id": row.subcategory.id if row.subcategory else None,
                    "subcategory_score": row.subcategory.score if row.subcategory else None,
                    "subject_tags": [{"id": v.id, "score": v.score} for v in row.subject_tags],
                    "editorial_format": [
                        {"id": v.id, "score": v.score} for v in row.editorial_format
                    ],
                    "intent_id": row.intent.id if row.intent else None,
                    "intent_score": row.intent.score if row.intent else None,
                    "truncated": row.truncated,
                    "original_token_count": row.original_token_count,
                    "review_flags": row.review_flags,
                    "input_hash": item.input_hash,
                }
                prediction_id = self.repo.insert_prediction(values)
                if prediction_id is None:
                    skipped.append(values["content_item_id"])
                    continue
                inserted.append(prediction_id)
                if item.embedding is not None:
                    embedding_id = self.repo.insert_embedding(
                        {
                            "content_item_id": values["content_item_id"],
                            "encoder_id": model.encoder_id,
                            "encoder_revision": model.encoder_revision,
                            "input_hash": item.input_hash,
                            "embedding": item.embedding,
                        }
                    )
                    embeddings += embedding_id is not None
        return PersistBatchResult(
            inserted=len(inserted),
            skipped=len(skipped),
            inserted_embedding_count=embeddings,
            prediction_ids=inserted,
            skipped_content_item_ids=skipped,
        )

    def append_human_label(self, request: HumanLabelCreate):
        catalog = json.loads(
            (Path(__file__).resolve().parents[1] / "core/output01_label_catalog.json").read_text()
        )
        labels = (
            request.label_value if isinstance(request.label_value, list) else [request.label_value]
        )
        if any(v not in catalog[request.head] for v in labels):
            raise ValueError("Human label must use the approved v1.0 vocabulary")
        with self.transaction():
            self.repo.lock_task("human:" + str(request.content_item_id) + ":" + request.head)
            previous = self.repo.latest_human(request.content_item_id, request.head)
            values = request.model_dump()
            if request.supersedes_id is None and previous is not None:
                values["supersedes_id"] = previous.id
            row = self.repo.append_human(values)
            self.repo.resolve_queue(request.content_item_id, request.model_version, row.id)
            identifier = row.id
        return identifier

    def effective_label(self, item_id, head) -> EffectiveLabel:
        human = self.repo.latest_human(item_id, head)
        if human is not None:
            return EffectiveLabel(
                head=head,
                value=human.label_value,
                source="human",
                model_version=human.model_version,
                human_label_id=human.id,
            )
        prediction = self.repo.effective_prediction(item_id)
        if prediction is None or prediction.status == "failed":
            return EffectiveLabel(head=head, value=None, source="unknown")
        if prediction.status == "gated":
            return EffectiveLabel(
                head=head,
                value="unclear" if head == "category" else None,
                source="rule" if head == "category" else "unknown",
                model_version=prediction.model_version,
            )
        value = self._value(prediction, head)
        return EffectiveLabel(
            head=head, value=value, source="model", model_version=prediction.model_version
        )

    @staticmethod
    def _value(row, head):
        return (
            [v["id"] for v in getattr(row, head)]
            if head in ("subject_tags", "editorial_format")
            else getattr(row, head + "_id")
        )

    def recompute_analysis(self, creator_id, model_version) -> CreatorAnalysisInternal:
        with self.transaction():
            self.repo.lock_task("analysis:" + str(creator_id) + ":" + model_version)
            rows = self.repo.prediction_rows(creator_id, model_version)
            counts = Counter(r.status for r in rows)
            cats = Counter()
            subs = Counter()
            tags = Counter()
            for row in rows:
                if row.status != "completed":
                    continue
                values = {}
                for head in ("category", "subcategory", "subject_tags"):
                    human = self.repo.latest_human(row.content_item_id, head)
                    values[head] = (
                        human.label_value if human is not None else self._value(row, head)
                    )
                cats[values["category"]] += 1
                if values["subcategory"].startswith(values["category"] + "__"):
                    subs[values["subcategory"]] += 1
                tags.update(set(values["subject_tags"]))
            denominator = counts["completed"]

            def share(tally):
                return (
                    {
                        k: {"share": n / denominator, "brand_hidden": brand_hidden(k)}
                        for k, n in sorted(tally.items())
                    }
                    if denominator
                    else {}
                )

            tag_values = (
                [
                    {"id": k, "share": n / denominator, "brand_hidden": brand_hidden(k)}
                    for k, n in sorted(tags.items(), key=lambda x: (-x[1], x[0]))
                ]
                if denominator
                else []
            )
            row = self.repo.save_analysis(
                {
                    "creator_profile_id": creator_id,
                    "model_version": model_version,
                    "completed_count": denominator,
                    "gated_count": counts["gated"],
                    "failed_count": counts["failed"],
                    "category_shares": share(cats),
                    "subcategory_shares": share(subs),
                    "top_tags": tag_values,
                    "eligible_for_matching": denominator >= 10,
                }
            )
            result = CreatorAnalysisInternal.model_validate(
                {k: getattr(row, k) for k in CreatorAnalysisInternal.model_fields}
            )
        return result

    def brand_analysis(self, creator_id, model_version) -> CreatorAnalysisBrand | None:
        row = self.repo.analysis(creator_id, model_version)
        if row is None:
            return None
        # Filter both the stored flag and authoritative privacy policy before constructing DTO.
        return CreatorAnalysisBrand(
            creator_profile_id=creator_id,
            model_version=model_version,
            completed_count=row.completed_count,
            eligible_for_matching=row.eligible_for_matching,
            category_shares={
                k: v["share"]
                for k, v in row.category_shares.items()
                if not v["brand_hidden"] and not brand_hidden(k)
            },
            subcategory_shares={
                k: v["share"]
                for k, v in row.subcategory_shares.items()
                if not v["brand_hidden"] and not brand_hidden(k)
            },
            top_tags={
                v["id"]: v["share"]
                for v in row.top_tags
                if not v["brand_hidden"] and not brand_hidden(v["id"])
            },
        )

    def populate_review_queue(self, model_version, *, score_threshold: float, seed: str):
        if not 0 <= score_threshold <= 1 or not seed:
            raise ValueError("Explicit threshold0..1 and fixed seed required")
        inserted = 0
        with self.transaction():
            for row in self.repo.pending_candidates(model_version):
                reasons = []
                returned_scores = [row.category_score, row.subcategory_score, row.intent_score] + [
                    v["score"] for v in row.subject_tags + row.editorial_format
                ]
                if row.status == "completed" and any(
                    v is not None and v < score_threshold for v in returned_scores
                ):
                    reasons.append("low_score")
                if sampled_for_review(row.content_item_id, row.model_version, seed):
                    reasons.append("deterministic_5_percent")
                if reasons:
                    inserted += (
                        self.repo.queue(
                            {
                                "prediction_id": row.id,
                                "reasons": reasons,
                                "sample_seed": seed,
                                "score_threshold": score_threshold,
                            }
                        )
                        is not None
                    )
        return inserted
