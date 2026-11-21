"""Content-intelligence worker: run Output01/02/03 over creators' posts and store the results.

Adapted from Mohit's worker (scripts/content_understanding.py, app/services/output01_shadow.py
and output02_03_shadow.py on feature/mohit-work-2026-11-12) to the 0015 storage:

* every write goes through ContentStorageService (taxonomy-checked, idempotent, history kept);
* the work queue is a query: ContentIntelligenceRepository.items_without_prediction plus a
  comparison of each post's caption revision (source_input_revision_v1) with the stored one;
* the models to run are the candidate/active rows in model_versions whose full model_version
  equals the staged runtime's identity;
* the run holds the shared worker advisory lock (prune refuses while it is held);
* after each creator, ContentSignalsService refreshes creator_profiles.content_analysis.

A rerun repeats nothing: a post whose current row has the same model and input_hash is not sent
to a model again (FAILED rows only with retry_failed). Commits happen per batch, so a crash loses
at most one batch. Nothing here imports torch, transformers or the frozen experiments packages;
the runtimes load lazily, only when a batch actually needs a model.
"""

from __future__ import annotations

import hashlib
import os
from collections import Counter, OrderedDict
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol
from uuid import UUID

from sqlalchemy.orm import Session

from app.core import taxonomy
from app.core.output01_inputs import prepare_input, source_input_hash
from app.repositories.content_intelligence_repo import CONTENT_TASKS, ContentIntelligenceRepository
from app.repositories.content_worker_repo import ContentWorkerRepository
from app.services import content_vectors
from app.services.content_signals import ContentSignalsService
from app.services.content_storage import ContentStorageService, PredictionIn

OUTPUT01, COMMERCIAL, LANGUAGE = "OUTPUT01", "COMMERCIAL_INTENT", "LANGUAGE"
AUXILIARY = {COMMERCIAL: "02", LANGUAGE: "03"}
OUTPUT01_PLATFORMS = {"instagram", "youtube"}
STATUS = {"completed": "COMPLETED", "gated": "GATED", "failed": "FAILED"}


# ---- runtimes ---------------------------------------------------------------------------------

class Runtimes(Protocol):
    def version(self, output_type: str) -> str: ...
    def output01(self) -> Any: ...
    def auxiliary(self, output: str) -> Any: ...


class CaptureEncoder:
    """Wraps the Output01 encoder and keeps each encoded vector by sha256(model_text), so the
    worker can hand the exact vector to Output02 and store it (Mohit's CaptureEncoder, without
    his research-cache reuse)."""

    def __init__(self, base: Any, limit: int = 4096) -> None:
        self.base = base
        self.vectors: OrderedDict[str, Any] = OrderedDict()
        self.limit = limit

    def lengths(self, texts):
        return self.base.lengths(texts)

    def encode(self, texts):
        vectors = self.base.encode(texts)
        for text, vector in zip(texts, vectors, strict=True):
            key = hashlib.sha256(text.encode()).hexdigest()
            self.vectors[key] = vector.copy()
            self.vectors.move_to_end(key)
        while len(self.vectors) > self.limit:
            self.vectors.popitem(last=False)
        return vectors


class EnvironmentRuntimes:
    """The staged runtimes, configured by OUTPUT01_BUNDLE_DIR / OUTPUT01_ENCODER_DIR and
    OUTPUT0{2,3}_BUNDLE_DIR / OUTPUT0{2,3}_PYTHON. Each loads on first use."""

    def __init__(self) -> None:
        self._output01: Any = None
        self._auxiliary: dict[str, Any] = {}

    def version(self, output_type: str) -> str:
        if output_type == OUTPUT01:
            from app.ml.inference.output01_ac_assets import model_version

            return model_version()
        from app.ml.inference.output02_03_assets import version

        return version(AUXILIARY[output_type])

    def output01(self) -> Any:
        if self._output01 is None:
            from app.ml.inference.output01 import Output01Adapter

            runtime = Output01Adapter.load_ac_from_env()._runtime
            runtime.encoder = CaptureEncoder(runtime.encoder)
            self._output01 = runtime
        return self._output01

    def auxiliary(self, output: str) -> Any:
        if output not in self._auxiliary:
            from app.ml.inference.output02_03 import AuxiliaryRuntime

            self._auxiliary[output] = AuxiliaryRuntime.from_env(output)
        return self._auxiliary[output]

    def close(self) -> None:
        for runtime in self._auxiliary.values():
            runtime.close()
        self._auxiliary.clear()


def environment_configured() -> dict[str, bool]:
    keys = {OUTPUT01: ("OUTPUT01_BUNDLE_DIR", "OUTPUT01_ENCODER_DIR"),
            COMMERCIAL: ("OUTPUT02_BUNDLE_DIR", "OUTPUT02_PYTHON"),
            LANGUAGE: ("OUTPUT03_BUNDLE_DIR", "OUTPUT03_PYTHON")}
    return {t: all(os.environ.get(k) and Path(os.environ[k]).exists() for k in ks)
            for t, ks in keys.items()}


# ---- mapping (runtime row -> stored row) -----------------------------------------------------

def _scored(label) -> dict[str, Any]:
    return {"id": label.id, "score": label.score}


def map_output01(row) -> dict[str, Any]:
    """CaptionPrediction -> PredictionIn fields. Labels are taxonomy ids."""
    status = STATUS[row.status]
    result = {
        "category_top3": [_scored(c) for c in row.category_top3],
        "subcategory_score": row.subcategory.score if row.subcategory else None,
        "subject_tags": [_scored(t) for t in row.subject_tags],
        "editorial_formats": [_scored(f) for f in row.editorial_format][:2],
        "intent": _scored(row.intent) if row.intent else None,
        "head_execution_status": dict(row.head_execution_status),
        "truncated": row.truncated,
        "original_token_count": row.original_token_count,
        "review_flags": list(row.review_flags),
    }
    if status == "COMPLETED":
        return {"status": status, "label": row.category.id, "label_score": row.category.score,
                "sublabel": row.subcategory.id, "result": result, "decided_by": "MODEL"}
    if status == "GATED":
        return {"status": status, "label": "unclear", "label_score": None, "sublabel": None,
                "result": result, "decided_by": "GATE_DEFAULT"}
    return {"status": status, "label": None, "label_score": None, "sublabel": None,
            "result": result, "error_code": row.error_code}


def map_commercial(row) -> dict[str, Any]:
    status = STATUS[row.status]
    if status == "FAILED":
        return {"status": status, "label": None, "label_score": None, "result": {},
                "error_code": row.error_code}
    return {
        "status": status, "label": row.commercial_intent, "label_score": row.score,
        "decided_by": row.decided_by, "rule_name": row.rule_name,
        "result": {"confidence_band": row.confidence_band,
                   "sponsored_candidate": row.organic_or_sponsored_candidate,
                   "needs_review": row.needs_review,
                   "probabilities": dict(row.probabilities)},
    }


def map_language(row) -> dict[str, Any]:
    status = STATUS[row.status]
    if status == "FAILED":
        return {"status": status, "label": None, "label_score": None, "result": {},
                "error_code": row.error_code}
    return {
        "status": status, "label": row.language_group, "label_score": row.score,
        "sublabel": row.script, "decided_by": row.label_source, "rule_name": row.rule_name,
        "result": {"iso_codes": list(row.iso_languages), "label_source": row.label_source,
                   "script_shares": row.evidence.get("script_shares", {}),
                   "review_reason": row.evidence.get("review_reason", "")},
    }


# ---- worker -----------------------------------------------------------------------------------

@dataclass
class _Post:
    item: Any
    platform: str | None
    input_hash: str


@dataclass
class WorkerReport:
    creators: int = 0
    counts: dict[str, Counter] = field(default_factory=lambda: {
        OUTPUT01: Counter(), COMMERCIAL: Counter(), LANGUAGE: Counter()})
    models: dict[str, str] = field(default_factory=dict)
    skipped_outputs: dict[str, str] = field(default_factory=dict)
    summaries: Counter = field(default_factory=Counter)

    def as_dict(self) -> dict[str, Any]:
        return {"creators": self.creators, "models": self.models,
                "skipped_outputs": self.skipped_outputs,
                "counts": {k: dict(v) for k, v in self.counts.items()},
                "summaries": dict(self.summaries)}


class ContentWorker:
    def __init__(
        self, db: Session, runtimes: Runtimes, *, store_vectors: bool,
        model_ids: Sequence[UUID] | None = None, summary_model_ids: Sequence[UUID] | None = None,
        batch_size: int = 64, retry_failed: bool = False,
        signals: Callable[[Session], ContentSignalsService] | None = None,
    ) -> None:
        if not 1 <= batch_size <= 256:
            raise ValueError("batch_size must be 1..256")
        self.db = db
        self.runtimes = runtimes
        self.store_vectors = store_vectors
        self.model_ids = list(model_ids) if model_ids else None
        self.batch_size = batch_size
        self.retry_failed = retry_failed
        self.repo = ContentIntelligenceRepository(db)
        self.work = ContentWorkerRepository(db)
        self.storage = ContentStorageService(db, taxonomy_ids=lambda kind: set(taxonomy.ids(kind)))
        ids = list(summary_model_ids) if summary_model_ids else None
        self.signals = signals or (lambda session: ContentSignalsService(session, model_ids=ids))

    # -- models ---------------------------------------------------------------------------------

    def select_models(self, report: WorkerReport) -> dict[str, Any]:
        """output_type -> the registered model whose model_version is the staged runtime's."""
        rows = self.work.runnable_models(self.model_ids)
        chosen: dict[str, Any] = {}
        for output_type, task in CONTENT_TASKS.items():
            expected = self.runtimes.version(output_type)
            match = [r for r in rows if r.task == task and r.model_version == expected]
            if match:
                chosen[output_type] = match[0]
                report.models[output_type] = str(match[0].id)
            else:
                report.skipped_outputs[output_type] = "model_not_registered"
        if COMMERCIAL in chosen and OUTPUT01 not in chosen:
            chosen.pop(COMMERCIAL)
            report.skipped_outputs[COMMERCIAL] = "needs_output01_model"
        return chosen

    # -- queue ----------------------------------------------------------------------------------

    def pending(self, model, output_type: str, creator_id: UUID,
                posts: dict[UUID, _Post]) -> list[_Post]:
        """Posts with no current row for this model (the queue query), plus posts whose caption
        revision changed; FAILED rows are retried only with retry_failed."""
        new = {i.id for i in self.repo.items_without_prediction(
            model.id, output_type, creator_id=creator_id, limit=1_000_000)}
        current = self.work.current_rows(model.id, output_type, list(posts))
        out = []
        for item_id, post in posts.items():
            row = current.get(item_id)
            if item_id in new or row is None or row.input_hash != post.input_hash or (
                    self.retry_failed and row.status == "FAILED"):
                out.append(post)
        return out

    # -- run ------------------------------------------------------------------------------------

    def run(self, creator_ids: Sequence[UUID] | None = None) -> dict[str, Any]:
        report = WorkerReport()
        self.repo.hold_worker_lock()
        self.db.commit()
        try:
            models = self.select_models(report)
            if not models:
                return report.as_dict()
            for creator_id in self.work.creators_with_content(creator_ids):
                self.run_creator(creator_id, models, report)
                report.creators += 1
            return report.as_dict()
        finally:
            content_vectors.clear()
            self.db.rollback()
            self.repo.release_worker_lock()
            self.db.commit()

    def run_creator(self, creator_id: UUID, models: dict[str, Any], report: WorkerReport) -> None:
        posts = {
            item.id: _Post(item, platform, source_input_hash(item.caption, item.metrics_json))
            for item, platform in self.work.items_with_platform(creator_id)
        }
        if OUTPUT01 in models:
            self._output01(models[OUTPUT01], creator_id, posts, report.counts[OUTPUT01])
        if COMMERCIAL in models:
            self._commercial(models[COMMERCIAL], models[OUTPUT01], creator_id, posts,
                             report.counts[COMMERCIAL])
        if LANGUAGE in models:
            self._language(models[LANGUAGE], creator_id, posts, report.counts[LANGUAGE])
        report.summaries[self.signals(self.db).refresh_creator(creator_id)["status"]] += 1

    # -- writes ---------------------------------------------------------------------------------

    def _record(self, model, output_type: str, post: _Post, fields: dict[str, Any],
                counts: Counter, dependency: UUID | None = None):
        row, written = self.storage.record_prediction(PredictionIn(
            content_item_id=post.item.id, creator_id=post.item.creator_id,
            model_version_id=model.id, output_type=output_type, input_hash=post.input_hash,
            taxonomy_version=taxonomy.version(), dependency_prediction_id=dependency, **fields))
        counts["written" if written else "unchanged"] += 1
        counts[fields["status"].lower()] += 1
        return row

    def _batches(self, posts: list[_Post]):
        for start in range(0, len(posts), self.batch_size):
            yield posts[start:start + self.batch_size]

    def _output01(self, model, creator_id: UUID, posts: dict[UUID, _Post],
                  counts: Counter) -> None:
        queue = []
        for post in self.pending(model, OUTPUT01, creator_id, posts):
            if (post.platform or "").lower() in OUTPUT01_PLATFORMS:
                queue.append(post)
            else:
                counts["skipped_platform"] += 1
        for batch in self._batches(queue):
            runtime = self.runtimes.output01()
            records = [{"content_item_id": str(p.item.id), "caption": p.item.caption,
                        "platform": p.platform.lower(),
                        "stored_hashtags": (p.item.metrics_json or {}).get("hashtags")}
                       for p in batch]
            rows = runtime.predict_batch(records)
            if len(rows) != len(batch):
                raise ValueError("Output01 runtime returned a different number of rows")
            try:
                for i, (post, row) in enumerate(zip(batch, rows, strict=True)):
                    if row.input_index != i or row.content_item_id != str(post.item.id):
                        raise ValueError("Output01 runtime identity mismatch")
                    self._record(model, OUTPUT01, post, map_output01(row), counts)
                    if row.status == "completed":
                        self._keep_vector(model, post, runtime, counts)
                self.db.commit()
            except Exception:
                self.db.rollback()
                raise

    def _keep_vector(self, model, post: _Post, runtime, counts: Counter) -> None:
        model_text_hash = prepare_input(post.item.caption, post.item.metrics_json)[
            "model_text_hash"]
        vector = runtime.encoder.vectors.get(model_text_hash)
        if vector is None:
            counts["vector_not_captured"] += 1
            return
        content_vectors.remember(post.item.id, post.input_hash, vector)
        if self.store_vectors:
            import numpy as np

            stored = self.storage.record_embedding(
                content_item_id=post.item.id, creator_id=post.item.creator_id,
                model_version_id=model.id, role="query", input_hash=post.input_hash,
                vector=np.asarray(vector, dtype=np.float32))
            counts["vectors_stored" if stored else "vectors_unchanged"] += 1

    def _vector_for(self, post: _Post, stored: dict, counts: Counter) -> list[float] | None:
        """1) same-run hand-off from Output01, 2) the stored query vector of this caption
        revision, 3) re-encode with the Output01 encoder."""
        vector = content_vectors.take(post.item.id, post.input_hash)
        if vector is not None:
            counts["vector_from_run"] += 1
            return [float(v) for v in vector]
        if post.item.id in stored and stored[post.item.id][0] == post.input_hash:
            counts["vector_from_store"] += 1
            return stored[post.item.id][1]
        pre = prepare_input(post.item.caption, post.item.metrics_json)
        if pre["gate_unclear"]:
            return None
        counts["vector_reencoded"] += 1
        encoded = self.runtimes.output01().encoder.encode([pre["model_text"]])[0]
        return [float(v) for v in encoded]

    def _commercial(self, model, output01_model, creator_id: UUID, posts: dict[UUID, _Post],
                    counts: Counter) -> None:
        queue = self.pending(model, COMMERCIAL, creator_id, posts)
        if not queue:
            return
        ids = [p.item.id for p in queue]
        dependencies = self.work.current_rows(output01_model.id, OUTPUT01, ids)
        stored = self.work.current_query_vectors(output01_model.id, ids)
        ready = []
        for post in queue:
            dep = dependencies.get(post.item.id)
            if dep is None or dep.input_hash != post.input_hash or dep.status == "FAILED":
                counts["missing_output01"] += 1
                continue
            record = {"content_item_id": str(post.item.id),
                      "caption": post.item.caption,
                      "stored_hashtags": (post.item.metrics_json or {}).get("hashtags")}
            if dep.status == "COMPLETED":
                vector = self._vector_for(post, stored, counts)
                if vector is None:
                    counts["missing_vector"] += 1
                    continue
                record.update(embedding=vector, embedding_model_text_hash=prepare_input(
                    post.item.caption, post.item.metrics_json)["model_text_hash"])
            ready.append((post, record, dep.id))
        self._auxiliary_batches(model, COMMERCIAL, ready, map_commercial, counts)

    def _language(self, model, creator_id: UUID, posts: dict[UUID, _Post],
                  counts: Counter) -> None:
        ready = [(p, {"content_item_id": str(p.item.id), "caption": p.item.caption,
                      "stored_hashtags": (p.item.metrics_json or {}).get("hashtags")}, None)
                 for p in self.pending(model, LANGUAGE, creator_id, posts)]
        self._auxiliary_batches(model, LANGUAGE, ready, map_language, counts)

    def _auxiliary_batches(self, model, output_type: str, ready: list, mapper, counts) -> None:
        for start in range(0, len(ready), self.batch_size):
            batch = ready[start:start + self.batch_size]
            records = [dict(record, input_index=i) for i, (_, record, _) in enumerate(batch)]
            rows = self.runtimes.auxiliary(AUXILIARY[output_type]).predict_batch(records)
            if len(rows) != len(batch):
                raise ValueError("Output" + AUXILIARY[output_type] + " row count mismatch")
            try:
                for i, ((post, _, dependency), row) in enumerate(zip(batch, rows, strict=True)):
                    if row.input_index != i or row.content_item_id != str(post.item.id):
                        raise ValueError("Output" + AUXILIARY[output_type] + " identity mismatch")
                    self._record(model, output_type, post, mapper(row), counts, dependency)
                self.db.commit()
            except Exception:
                self.db.rollback()
                raise
