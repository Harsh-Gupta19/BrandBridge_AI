"""Explicit Output01 storage transactions; no routes, workers, fitting or inference."""

import hashlib
import json
from collections import Counter
from contextlib import contextmanager
from pathlib import Path
from uuid import UUID

from app.core.output01_inputs import source_input_hash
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
            if (
                row.task == "output02_commercial_intent"
                and row.metrics_json.get("validation_status") == "not_human_reviewed"
            ):
                raise ValueError("Output02 activation refused: validation is not human reviewed")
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
            pending = []
            seen = set()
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
                key = (values["content_item_id"], item.input_hash)
                if key in seen:
                    skipped.append(values["content_item_id"])
                    continue
                seen.add(key)
                pending.append((key, values, item.embedding))
            stored = self.repo.insert_predictions_many([values for _, values, _ in pending])
            vector_rows = []
            for key, values, embedding in pending:
                if key not in stored:
                    skipped.append(values["content_item_id"])
                    continue
                inserted.append(stored[key])
                if embedding is not None:
                    vector_rows.append(
                        {
                            "content_item_id": values["content_item_id"],
                            "encoder_id": model.encoder_id,
                            "encoder_revision": model.encoder_revision,
                            "input_hash": values["input_hash"],
                            "embedding": embedding,
                        }
                    )
            embeddings = self.repo.insert_embeddings_many(vector_rows)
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
            reviewed = (
                self.repo.prediction(request.prediction_id) if request.prediction_id else None
            )
            if reviewed is None and request.prediction_id is not None:
                raise ValueError("Unknown reviewed prediction")
            if reviewed is None:
                current_hash = self.current_input_hash(request.content_item_id)
                if current_hash is None:
                    raise ValueError("No current input revision to review")
                reviewed = (
                    self.repo.current_prediction(
                        request.content_item_id, request.model_version, current_hash
                    )
                    if request.model_version
                    else self.repo.effective_prediction(request.content_item_id, current_hash)
                )
            if reviewed is None or reviewed.input_hash is None:
                raise ValueError("Human review requires a scoped prediction")
            if reviewed.content_item_id != request.content_item_id or (
                request.input_hash is not None and request.input_hash != reviewed.input_hash
            ):
                raise ValueError("Human review revision mismatch")
            self.repo.lock_task(
                "human:"
                + str(request.content_item_id)
                + ":"
                + request.head
                + ":"
                + reviewed.input_hash
            )
            previous = self.repo.latest_human(
                request.content_item_id, request.head, reviewed.input_hash
            )
            values = request.model_dump()
            values.update(prediction_id=reviewed.id, input_hash=reviewed.input_hash)
            if request.supersedes_id is None and previous is not None:
                values["supersedes_id"] = previous.id
            row = self.repo.append_human(values)
            self.repo.resolve_queue(reviewed.id, row.id)
            identifier = row.id
        from app.services.content_pipeline import after_human_review

        after_human_review(self.db, request.content_item_id)
        return identifier

    def current_input_hash(self, item_id):
        item = self.repo.content(item_id)
        if item is None:
            return None
        try:
            return source_input_hash(item.caption, item.metrics_json)
        except (ValueError, TypeError):
            return None

    def current_prediction(self, item_id, model_version):
        current_hash = self.current_input_hash(item_id)
        return (
            self.repo.current_prediction(item_id, model_version, current_hash)
            if current_hash is not None
            else None
        )

    def effective_label(self, item_id, head) -> EffectiveLabel:
        current_hash = self.current_input_hash(item_id)
        if current_hash is None:
            return EffectiveLabel(head=head, value=None, source="unknown")
        human = self.repo.latest_human(item_id, head, current_hash)
        if human is not None:
            return EffectiveLabel(
                head=head,
                value=human.label_value,
                source="human",
                model_version=human.model_version,
                human_label_id=human.id,
            )
        prediction = self.repo.effective_prediction(item_id, current_hash)
        if prediction is None or prediction.status == "failed":
            return EffectiveLabel(head=head, value=None, source="unknown")
        if prediction.status == "gated":
            return EffectiveLabel(
                head=head,
                value="unclear" if head == "category" else None,
                source="rule" if head == "category" else "unknown",
                model_version=prediction.model_version,
            )
        return EffectiveLabel(
            head=head,
            value=self._value(prediction, head),
            source="model",
            model_version=prediction.model_version,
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
            rows = [
                r
                for r in rows
                if r.input_hash is not None
                and r.input_hash == self.current_input_hash(r.content_item_id)
            ]
            counts = Counter(r.status for r in rows)
            cats = Counter()
            subs = Counter()
            tags = Counter()
            for row in rows:
                if row.status != "completed":
                    continue
                values = {}
                for head in ("category", "subcategory", "subject_tags"):
                    human = self.repo.latest_human(row.content_item_id, head, row.input_hash)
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

    def populate_review_queue(
        self, model_version, *, score_threshold: float, seed: str, content_item_ids=None
    ):
        if not 0 <= score_threshold <= 1 or not seed:
            raise ValueError("Explicit threshold0..1 and fixed seed required")
        inserted = 0
        with self.transaction():
            rows = self.repo.pending_candidates(model_version, content_item_ids)
            human_revisions = {}
            for item_id, input_hash in self.repo.human_revisions(
                [row.content_item_id for row in rows]
            ):
                human_revisions.setdefault(item_id, set()).add(input_hash)
            queue_rows = []
            for row in rows:
                if row.input_hash is None or row.input_hash != self.current_input_hash(
                    row.content_item_id
                ):
                    continue
                reasons = []
                if any(h != row.input_hash for h in human_revisions.get(row.content_item_id, ())):
                    reasons.append("input_changed_after_human_label")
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
                    queue_rows.append(
                        {
                            "prediction_id": row.id,
                            "reasons": reasons,
                            "sample_seed": seed,
                            "score_threshold": score_threshold,
                        }
                    )
            inserted = self.repo.queue_many(queue_rows)
        return inserted
